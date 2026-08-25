"""
GitHub App organization connector for repository discovery and file access.
"""

from __future__ import annotations

import base64
import logging
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from django.conf import settings

logger = logging.getLogger(__name__)


class GitHubOrgConnector:
    """
    Installation IDs identify a specific GitHub App installation on an account.
    One app can be installed on many orgs/accounts, and the installation ID tells
    GitHub which installation should mint the access token and expose repo access.
    """

    SUPPORTED_EXTENSIONS = {'.py', '.js', '.ts', '.jsx', '.tsx', '.java', '.go', '.rb', '.md', '.rst', '.txt'}
    SKIP_SEGMENTS = {'node_modules', '.git', 'dist', 'build', '__pycache__', 'vendor', 'migrations'}
    MAX_FILE_SIZE_BYTES = 300 * 1024

    def __init__(self, app_id, private_key_path, installation_id, org_name):
        self.app_id = str(app_id or getattr(settings, 'GITHUB_APP_ID', ''))
        self.private_key_path = str(private_key_path or getattr(settings, 'GITHUB_APP_PRIVATE_KEY_PATH', ''))
        self.installation_id = str(installation_id or getattr(settings, 'GITHUB_INSTALLATION_ID', ''))
        self.org_name = org_name or getattr(settings, 'GITHUB_ORG_NAME', '')
        self.api_base = getattr(settings, 'GITHUB_API_BASE_URL', 'https://api.github.com').rstrip('/')
        self.session = requests.Session()
        self.session.headers.update({
            'Accept': 'application/vnd.github+json',
            'User-Agent': 'internal-knowledge-platform',
        })
        self._installation_token = ''
        self._token_expires_at = 0.0
        self._org_cache = None

    def discover_repos(self, exclude_archived=True, exclude_forks=True) -> list[dict]:
        repos = []
        for repo in self._paginate(f"/orgs/{self.org_name}/repos", params={'per_page': 100, 'type': 'all'}):
            if exclude_archived and repo.get('archived'):
                continue
            if exclude_forks and repo.get('fork'):
                continue
            repos.append({
                'name': repo['name'],
                'full_name': repo['full_name'],
                'default_branch': repo.get('default_branch') or 'main',
                'url': repo.get('html_url', ''),
                'last_pushed_at': repo.get('pushed_at'),
                'language': repo.get('language'),
                'topics': repo.get('topics', []),
            })
        return repos

    def get_file_tree(self, repo_name: str, branch: str = 'main') -> list[dict]:
        tree_sha = self._get_branch_tree_sha(repo_name, branch)
        payload = self._api_get(f"/repos/{self.org_name}/{repo_name}/git/trees/{tree_sha}", params={'recursive': 1})
        entries = []
        for item in payload.get('tree', []):
            if item.get('type') != 'blob':
                continue
            path = item.get('path', '')
            if not self._is_supported_path(path):
                continue
            size = item.get('size', 0) or 0
            if size > self.MAX_FILE_SIZE_BYTES:
                continue
            entries.append({'path': path, 'sha': item.get('sha', ''), 'size': size})
        return entries

    def get_file_content(self, repo_name: str, file_path: str, branch: str) -> dict:
        payload = self._api_get(
            f"/repos/{self.org_name}/{repo_name}/contents/{file_path}",
            params={'ref': branch},
        )
        encoded = payload.get('content', '').replace('\n', '')
        content = base64.b64decode(encoded).decode('utf-8', errors='replace')
        github_url = payload.get('html_url') or f"https://github.com/{self.org_name}/{repo_name}/blob/{branch}/{file_path}"
        raw_url = payload.get('download_url') or f"https://raw.githubusercontent.com/{self.org_name}/{repo_name}/{branch}/{file_path}"
        return {
            'content': content,
            'sha': payload.get('sha', ''),
            'github_url': github_url,
            'raw_url': raw_url,
        }

    def get_changed_files(self, repo_name: str, since: datetime) -> list[str]:
        params = {
            'since': since.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z'),
            'per_page': 100,
        }
        changed = set()
        for commit in self._paginate(f"/repos/{self.org_name}/{repo_name}/commits", params=params):
            details = self._api_get(f"/repos/{self.org_name}/{repo_name}/commits/{commit['sha']}")
            for file_item in details.get('files', []):
                filename = file_item.get('filename')
                if filename and self._is_supported_path(filename):
                    changed.add(filename)
        return sorted(changed)

    def get_deleted_files(self, repo_name: str, branch: str = 'main') -> list[str]:
        existing_paths = {entry['path'] for entry in self.get_file_tree(repo_name, branch)}
        return sorted(existing_paths)

    def get_repo(self, repo_name: str) -> dict:
        return self._api_get(f"/repos/{self.org_name}/{repo_name}")

    def get_org(self) -> dict:
        if self._org_cache is None:
            self._org_cache = self._api_get(f"/orgs/{self.org_name}")
        return self._org_cache

    def _paginate(self, path: str, params: dict | None = None):
        page = 1
        while True:
            batch = self._api_get(path, params={**(params or {}), 'page': page})
            if not isinstance(batch, list) or not batch:
                break
            for item in batch:
                yield item
            if len(batch) < int((params or {}).get('per_page', 100)):
                break
            page += 1

    def _get_branch_tree_sha(self, repo_name: str, branch: str) -> str:
        payload = self._api_get(f"/repos/{self.org_name}/{repo_name}/branches/{branch}")
        return payload['commit']['commit']['tree']['sha']

    def _is_supported_path(self, file_path: str) -> bool:
        path = Path(file_path)
        if path.suffix.lower() not in self.SUPPORTED_EXTENSIONS:
            return False
        if any(part in self.SKIP_SEGMENTS for part in path.parts):
            return False
        if file_path.endswith('.min.js') or file_path.endswith('.lock'):
            return False
        return True

    def _api_get(self, path: str, params: dict | None = None):
        response = self.session.get(
            f"{self.api_base}{path}",
            headers=self._github_headers(),
            params=params,
            timeout=30,
        )
        response.raise_for_status()
        return response.json()

    def _github_headers(self) -> dict:
        token = self._get_installation_token()
        return {'Authorization': f'Bearer {token}'} if token else {}

    def _get_installation_token(self) -> str:
        if self._installation_token and time.time() < self._token_expires_at - 60:
            return self._installation_token

        jwt_token = self._build_app_jwt()
        response = self.session.post(
            f"{self.api_base}/app/installations/{self.installation_id}/access_tokens",
            headers={
                'Authorization': f'Bearer {jwt_token}',
                'Accept': 'application/vnd.github+json',
                'User-Agent': 'internal-knowledge-platform',
            },
            timeout=30,
        )
        response.raise_for_status()
        payload = response.json()
        self._installation_token = payload['token']
        expires_at = payload.get('expires_at')
        if expires_at:
            dt = datetime.fromisoformat(expires_at.replace('Z', '+00:00'))
            self._token_expires_at = dt.timestamp()
        else:
            self._token_expires_at = time.time() + 3000
        return self._installation_token

    def _build_app_jwt(self) -> str:
        try:
            import jwt
        except ImportError as exc:
            raise RuntimeError("PyJWT is required for GitHub App authentication") from exc

        private_key = Path(self.private_key_path).read_text(encoding='utf-8')
        now = datetime.now(timezone.utc)
        payload = {
            'iat': int((now - timedelta(seconds=30)).timestamp()),
            'exp': int((now + timedelta(minutes=9)).timestamp()),
            'iss': self.app_id,
        }
        encoded = jwt.encode(payload, private_key, algorithm='RS256')
        if isinstance(encoded, bytes):
            return encoded.decode('utf-8')
        return encoded
