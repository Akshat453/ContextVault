"""
Confluence connector built on the Confluence Cloud REST API v2.

EXPLANATIONS:
- What API or library it uses and why:
  Uses the Confluence Cloud REST API v2 (via Python's `requests` library) and `BeautifulSoup`.
  Why: REST API v2 is Atlassian's recommended modern API for bulk fetching pages with 
  pagination. `BeautifulSoup` is used to reliably strip HTML tags into clean, embedding-friendly 
  plain text.
  
- How authentication works:
  Uses HTTP Basic Authentication with the provided username (usually an email address) 
  and an Atlassian API Token.
  
- How incremental updates are tracked:
  The API returns a `version.createdAt` or `createdAt` timestamp for each page. This is 
  compared to a provided `last_sync_time` or the existing Document's `source_last_modified_at`. 
  Pages older than the last sync are skipped.
  
- What metadata is extracted and why it matters for citations:
  Extracts `space_key`, `space_name`, `author`, `page_id`, and `direct_url`.
  This matters for citations so the user sees exactly which Confluence space the answer 
  originated from, who wrote it, and can click a direct link to the original Confluence page 
  for more context.
"""

from __future__ import annotations

import logging
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from django.utils.dateparse import parse_datetime

from apps.documents.models import Document
from apps.ingestion.import_utils import (
    compute_identifier_checksum,
    find_existing_document,
    persist_text_content,
    should_skip_incremental,
    upsert_document_and_ingest,
)

logger = logging.getLogger(__name__)


class ConfluenceConnector:
    PAGE_LIMIT = 25

    def __init__(
        self,
        confluence_url: str,
        username: str,
        api_token: str,
        space_key: str,
        team: str = '',
        category: str = Document.DocCategory.WIKI,
    ):
        self.confluence_url = confluence_url.rstrip('/')
        self.username = username
        self.api_token = api_token
        self.space_key = space_key
        self.team = team
        self.category = category
        self.session = requests.Session()
        self.session.auth = (self.username, self.api_token)
        self.session.headers.update({'Accept': 'application/json'})

    def sync(self, last_sync_time=None) -> list[dict]:
        space = self._fetch_space()
        results: list[dict] = []

        for page in self._iter_pages(space['id']):
            external_id = str(page['id'])
            checksum = compute_identifier_checksum(f"{self.space_key}:{external_id}")
            modified_at = parse_datetime(page.get('version', {}).get('createdAt', '') or page.get('createdAt', ''))
            existing = find_existing_document(
                source_type=Document.SourceType.CONFLUENCE,
                external_id=external_id,
                checksum=checksum,
            )

            effective_last_sync = last_sync_time
            if effective_last_sync and modified_at and modified_at <= effective_last_sync:
                results.append({
                    'status': 'skipped',
                    'title': page['title'],
                    'detail': 'older than last_sync_time',
                })
                continue
            if should_skip_incremental(existing, modified_at):
                results.append({
                    'status': 'skipped',
                    'title': page['title'],
                    'detail': 'already indexed and unchanged',
                })
                continue

            body_html = (((page.get('body') or {}).get('storage') or {}).get('value') or '')
            plain_text = self._html_to_text(body_html)
            direct_url = self._build_page_url(page)
            stored_file_path = persist_text_content(
                plain_text,
                filename=f"confluence_{page['id']}.txt",
                subdirectory='confluence',
            )

            result = upsert_document_and_ingest(
                title=page['title'],
                source_type=Document.SourceType.CONFLUENCE,
                stored_file_path=stored_file_path,
                team_owner=self.team,
                doc_category=self.category,
                metadata={
                    'space_key': self.space_key,
                    'space_name': space['name'],
                    'author': page.get('version', {}).get('authorId') or page.get('authorId', ''),
                    'direct_url': direct_url,
                    'page_id': external_id,
                },
                source_url=direct_url,
                external_id=external_id,
                checksum=checksum,
                source_last_modified_at=modified_at,
            )
            results.append(result.__dict__)

        return results

    def _fetch_space(self) -> dict:
        response = self.session.get(
            f"{self.confluence_url}/wiki/api/v2/spaces",
            params={'keys': self.space_key},
            timeout=30,
        )
        response.raise_for_status()
        payload = response.json()
        results = payload.get('results', [])
        if not results:
            raise ValueError(f"Confluence space not found for key '{self.space_key}'")
        return results[0]

    def _iter_pages(self, space_id: str):
        next_url = f"{self.confluence_url}/wiki/api/v2/spaces/{space_id}/pages"
        params = {'limit': self.PAGE_LIMIT, 'body-format': 'storage'}

        while next_url:
            response = self.session.get(next_url, params=params, timeout=30)
            response.raise_for_status()
            payload = response.json()
            for page in payload.get('results', []):
                yield page

            next_link = (payload.get('_links') or {}).get('next')
            next_url = urljoin(f"{self.confluence_url}/wiki/api/v2/", next_link) if next_link else None
            params = None

    def _html_to_text(self, html: str) -> str:
        soup = BeautifulSoup(html or '', 'html.parser')
        return soup.get_text(separator='\n', strip=True)

    def _build_page_url(self, page: dict) -> str:
        webui = ((page.get('_links') or {}).get('webui') or '').strip()
        if webui:
            return urljoin(self.confluence_url, webui)
        return f"{self.confluence_url}/wiki/spaces/{self.space_key}/pages/{page['id']}"
