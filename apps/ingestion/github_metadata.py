"""
Shared helpers for normalizing GitHub file metadata across ingestion,
retrieval, prompting, and citations.
"""

from __future__ import annotations

from pathlib import Path


README_NAMES = {"readme.md", "readme.markdown", "readme.mdown", "readme.rst"}
MARKDOWN_SUFFIXES = {".md", ".markdown", ".mdown", ".rst"}
CODE_SUFFIXES = {".py", ".js", ".jsx", ".ts", ".tsx"}
CONFIG_NAMES = {
    "requirements.txt",
    "package.json",
    "package-lock.json",
    "dockerfile",
    "docker-compose.yml",
    ".env.example",
}
CONFIG_SUFFIXES = {".yaml", ".yml"}


def infer_github_file_type(file_path: str = "", file_name: str = "") -> str:
    path = file_path or file_name or ""
    name = (file_name or Path(path).name).lower()
    suffix = Path(name).suffix.lower()

    if name in README_NAMES:
        return "readme"
    if name in CONFIG_NAMES or suffix in CONFIG_SUFFIXES:
        return "config"
    if suffix in MARKDOWN_SUFFIXES:
        return "markdown"
    if suffix in CODE_SUFFIXES:
        return "code"
    return "code" if suffix else "markdown"


def build_github_metadata(
    *,
    repo_name: str = "",
    branch: str = "main",
    file_path: str = "",
    file_type: str = "",
    github_url: str | None = None,
    start_line: int | None = None,
    end_line: int | None = None,
    extra: dict | None = None,
) -> dict:
    normalized = normalize_github_metadata(
        {
            "repo_name": repo_name,
            "branch": branch,
            "file_path": file_path,
            "file_type": file_type,
            "github_url": github_url,
            "start_line": start_line,
            "end_line": end_line,
            **(extra or {}),
        }
    )
    return normalized


def normalize_github_metadata(
    metadata: dict | None = None,
    *,
    document_title: str = "",
    source_url: str | None = None,
) -> dict:
    raw = dict(metadata or {})

    file_path = raw.get("file_path") or document_title or "Unknown file"
    file_name = raw.get("file_name") or Path(file_path).name or document_title or "Unknown file"
    file_extension = raw.get("file_extension")
    if file_extension is None:
        file_extension = Path(file_name).suffix.lower()

    file_type = raw.get("file_type") or infer_github_file_type(file_path, file_name)

    normalized = {
        **raw,
        "repo_name": raw.get("repo_name") or "Unknown repo",
        "branch": raw.get("branch") or "main",
        "file_path": file_path,
        "file_name": file_name,
        "file_extension": file_extension or "",
        "file_type": file_type,
        "github_url": raw.get("github_url") or source_url or None,
        "start_line": raw.get("start_line"),
        "end_line": raw.get("end_line"),
    }
    return normalized


def extract_github_result_fields(
    *,
    source_type: str,
    document_title: str = "",
    metadata: dict | None = None,
    source_url: str | None = None,
) -> dict:
    if source_type != "github":
        return {}

    normalized = normalize_github_metadata(
        metadata,
        document_title=document_title,
        source_url=source_url,
    )
    return {
        "source_type": "github",
        "repo_name": normalized["repo_name"],
        "branch": normalized["branch"],
        "file_path": normalized["file_path"],
        "file_name": normalized["file_name"],
        "file_extension": normalized["file_extension"],
        "file_type": normalized["file_type"],
        "github_url": normalized["github_url"],
        "start_line": normalized["start_line"],
        "end_line": normalized["end_line"],
    }
