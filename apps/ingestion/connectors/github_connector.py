"""
GitHub repository connector.

EXPLANATIONS:
- What API or library it uses and why: 
  Uses the native `git clone` and `git log` CLI commands via Python's `subprocess`.
  Why: The environment already has a git runtime and shell access. This avoids a heavier 
  SDK dependency like PyGitHub just for cloning and reading commits, making the process 
  faster and reducing dependency bloat.
  
- How authentication works: 
  The Personal Access Token (PAT) is injected directly into the HTTPS clone URL 
  (e.g., https://x-access-token:<token>@github.com/org/repo).
  
- How incremental updates are tracked: 
  It uses `git log -1` on each file to extract its last modified date. This date is 
  compared against the `source_last_modified_at` field in the database for existing 
  documents. If the git timestamp is not newer, the file is skipped.
  
- What metadata is extracted and why it matters for citations:
  Extracts `file_path`, `last_modified_by` (author), and `commit_sha`. 
  This matters for citations because it allows the LLM to say "According to README.md 
  (last updated by Alice)..." and provides users a direct `source_url` blob link to the exact 
  commit version that was indexed.

Implementation notes:
  - Indexes prose files directly, but only indexes comments/docstrings from
    source code so embeddings stay focused on intent rather than syntax noise.
"""

from __future__ import annotations

import ast
import io
import logging
import re
import subprocess
import tempfile
import tokenize
from pathlib import Path

from django.utils.dateparse import parse_datetime

from apps.documents.models import Document
from apps.ingestion.import_utils import (
    ImportResult,
    compute_identifier_checksum,
    find_existing_document,
    persist_text_content,
    should_skip_incremental,
    upsert_document_and_ingest,
)

logger = logging.getLogger(__name__)


class GitHubConnector:
    MARKDOWN_SUFFIXES = {'.md', '.markdown', '.mdown', '.rst'}
    CODE_SUFFIXES = {'.py', '.js', '.ts', '.java'}

    def __init__(
        self,
        repo_url: str,
        token: str,
        branch: str = 'main',
        team: str = '',
        category: str = Document.DocCategory.README,
    ):
        self.repo_url = repo_url
        self.token = token
        self.branch = branch
        self.team = team
        self.category = category

    def sync(self) -> list[dict]:
        results: list[dict] = []
        with tempfile.TemporaryDirectory(prefix='github-import-') as temp_dir:
            repo_path = self._clone_repo(Path(temp_dir))

            for file_path in self._iter_repo_files(repo_path):
                relative_path = str(file_path.relative_to(repo_path))
                metadata = self._git_metadata(repo_path, relative_path)
                external_id = f"{self.repo_url}@{self.branch}:{relative_path}"
                checksum = compute_identifier_checksum(external_id)
                existing = find_existing_document(
                    source_type=Document.SourceType.GITHUB,
                    external_id=external_id,
                    checksum=checksum,
                )

                if should_skip_incremental(existing, metadata['last_modified']):
                    results.append({
                        'status': 'skipped',
                        'title': relative_path,
                        'detail': 'already indexed and unchanged',
                    })
                    continue

                prepared = self._prepare_file(file_path, relative_path, metadata)
                import_result = upsert_document_and_ingest(
                    title=prepared['title'],
                    source_type=Document.SourceType.GITHUB,
                    stored_file_path=prepared['stored_file_path'],
                    team_owner=self.team,
                    doc_category=prepared['doc_category'],
                    metadata=prepared['metadata'],
                    source_url=prepared['source_url'],
                    external_id=external_id,
                    checksum=checksum,
                    source_last_modified_at=metadata['last_modified'],
                )
                results.append(import_result.__dict__)

        return results

    def _clone_repo(self, temp_dir: Path) -> Path:
        repo_path = temp_dir / 'repo'
        authenticated_url = self.repo_url
        if self.token and self.repo_url.startswith('https://github.com/'):
            authenticated_url = self.repo_url.replace(
                'https://github.com/',
                f'https://x-access-token:{self.token}@github.com/',
                1,
            )

        subprocess.run(
            ['git', 'clone', '--depth', '1', '--branch', self.branch, authenticated_url, str(repo_path)],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        return repo_path

    def _iter_repo_files(self, repo_path: Path):
        for file_path in repo_path.rglob('*'):
            if not file_path.is_file():
                continue
            if '.git' in file_path.parts:
                continue
            suffix = file_path.suffix.lower()
            relative = file_path.relative_to(repo_path)
            if suffix in self.MARKDOWN_SUFFIXES:
                yield file_path
                continue
            if suffix in self.CODE_SUFFIXES:
                yield file_path
                continue
            if relative.name.lower() == 'readme.md':
                yield file_path

    def _git_metadata(self, repo_path: Path, relative_path: str) -> dict:
        command = [
            'git', '-C', str(repo_path), 'log', '-1',
            '--format=%cI%x1f%an%x1f%H',
            '--', relative_path,
        ]
        completed = subprocess.run(
            command,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        modified_raw, author, commit_sha = completed.stdout.strip().split('\x1f')
        return {
            'last_modified': parse_datetime(modified_raw),
            'last_modified_by': author,
            'commit_sha': commit_sha,
        }

    def _prepare_file(self, file_path: Path, relative_path: str, metadata: dict) -> dict:
        suffix = file_path.suffix.lower()
        source_url = self._build_blob_url(relative_path)

        if suffix in self.CODE_SUFFIXES:
            extracted_text = self._extract_code_comments(file_path, relative_path)
            stored_file_path = persist_text_content(
                extracted_text,
                filename=f"{relative_path.replace('/', '_')}.md",
                subdirectory='github',
            )
            doc_category = Document.DocCategory.WIKI
            content_note = (
                "Only comments and docstrings were indexed because raw source code "
                "embeddings are dominated by syntax, imports, and boilerplate, which "
                "hurts semantic retrieval for knowledge-base questions."
            )
            metadata_payload = {
                'repo_url': self.repo_url,
                'branch': self.branch,
                'file_path': relative_path,
                'last_modified_by': metadata['last_modified_by'],
                'commit_sha': metadata['commit_sha'],
                'content_strategy': 'comments_only',
                'content_strategy_reason': content_note,
            }
            return {
                'title': relative_path,
                'stored_file_path': stored_file_path,
                'doc_category': doc_category,
                'metadata': metadata_payload,
                'source_url': source_url,
            }

        stored_file_path = persist_text_content(
            file_path.read_text(encoding='utf-8', errors='replace'),
            filename=relative_path.replace('/', '_'),
            subdirectory='github',
        )
        return {
            'title': relative_path,
            'stored_file_path': stored_file_path,
            'doc_category': self._infer_github_category(relative_path),
            'metadata': {
                'repo_url': self.repo_url,
                'branch': self.branch,
                'file_path': relative_path,
                'last_modified_by': metadata['last_modified_by'],
                'commit_sha': metadata['commit_sha'],
                'content_strategy': 'full_document',
            },
            'source_url': source_url,
        }

    def _infer_github_category(self, relative_path: str) -> str:
        name = Path(relative_path).name.lower()
        if name == 'readme.md':
            return Document.DocCategory.README
        return self.category

    def _build_blob_url(self, relative_path: str) -> str:
        clean_url = self.repo_url.removesuffix('.git')
        return f"{clean_url}/blob/{self.branch}/{relative_path}"

    def _extract_code_comments(self, file_path: Path, relative_path: str) -> str:
        raw_text = file_path.read_text(encoding='utf-8', errors='replace')
        if file_path.suffix.lower() == '.py':
            extracted = self._extract_python_comments(raw_text, relative_path)
        else:
            extracted = self._extract_generic_comments(raw_text)

        header = (
            f"# {file_path.name}\n\n"
            f"Path: {relative_path}\n\n"
            "This record intentionally excludes raw code and indexes only "
            "comments/docstrings for higher-signal retrieval.\n\n"
        )
        return header + (extracted or 'No comments or docstrings found.')

    def _extract_python_comments(self, raw_text: str, relative_path: str) -> str:
        sections: list[str] = []
        try:
            tree = ast.parse(raw_text)
            module_docstring = ast.get_docstring(tree)
            if module_docstring:
                sections.append(f"Module docstring:\n{module_docstring}")

            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    docstring = ast.get_docstring(node)
                    if docstring:
                        sections.append(f"{node.__class__.__name__} {node.name}:\n{docstring}")
        except SyntaxError:
            logger.warning("Could not parse Python AST for %s", relative_path)

        for token in tokenize.generate_tokens(io.StringIO(raw_text).readline):
            if token.type == tokenize.COMMENT:
                sections.append(token.string.lstrip('# ').strip())

        return '\n\n'.join(section for section in sections if section.strip())

    def _extract_generic_comments(self, raw_text: str) -> str:
        comments = re.findall(r'/\*([\s\S]*?)\*/|//(.*)', raw_text)
        extracted = []
        for block, line in comments:
            content = block or line
            cleaned = re.sub(r'^\s*\* ?', '', content, flags=re.MULTILINE).strip()
            if cleaned:
                extracted.append(cleaned)
        return '\n\n'.join(extracted)
