"""
Shared helpers for non-UI ingestion flows such as bulk import, GitHub, and Confluence.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from django.utils import timezone

from apps.documents.models import Document

logger = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS = {
    '.pdf': 'pdf',
    '.md': 'markdown',
    '.markdown': 'markdown',
    '.mdown': 'markdown',
    '.txt': 'markdown',
    '.rst': 'markdown',
}


@dataclass
class ImportResult:
    status: str
    document_id: str | None = None
    title: str = ''
    detail: str = ''


def detect_source_type(file_path: Path) -> str | None:
    return SUPPORTED_EXTENSIONS.get(file_path.suffix.lower())


def compute_file_checksum(file_path: Path) -> str:
    digest = hashlib.sha256()
    with file_path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def compute_identifier_checksum(identifier: str) -> str:
    return hashlib.sha256(identifier.encode('utf-8')).hexdigest()


def infer_doc_category(file_path: Path, default_category: str) -> str:
    valid_categories = {choice for choice, _ in Document.DocCategory.choices}
    for part in file_path.parts:
        normalized = part.strip().lower()
        if normalized in valid_categories:
            return normalized
    return default_category if default_category in valid_categories else Document.DocCategory.WIKI


def persist_file_copy(source_path: Path) -> str:
    destination_dir = Path(settings.MEDIA_ROOT) / 'documents'
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination_name = f"{uuid.uuid4().hex[:8]}_{source_path.name}"
    destination_path = destination_dir / destination_name
    shutil.copy2(source_path, destination_path)
    return os.path.relpath(destination_path, settings.BASE_DIR)


def persist_text_content(text: str, filename: str, subdirectory: str = 'imports') -> str:
    destination_dir = Path(settings.MEDIA_ROOT) / subdirectory
    destination_dir.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r'[^A-Za-z0-9._-]+', '_', filename).strip('_') or 'import.txt'
    destination_path = destination_dir / f"{uuid.uuid4().hex[:8]}_{safe_name}"
    destination_path.write_text(text, encoding='utf-8')
    return os.path.relpath(destination_path, settings.BASE_DIR)


def should_skip_incremental(document: Document | None, source_last_modified_at) -> bool:
    if not document or not document.last_indexed_at or not source_last_modified_at:
        return False
    return source_last_modified_at <= document.last_indexed_at


def find_existing_document(
    *,
    source_type: str,
    external_id: str = '',
    checksum: str = '',
) -> Document | None:
    queryset = Document.objects.filter(source_type=source_type)
    if external_id:
        document = queryset.filter(external_id=external_id).first()
        if document:
            return document
    if checksum:
        return queryset.filter(checksum=checksum).first()
    return None


def upsert_document_and_ingest(
    *,
    title: str,
    source_type: str,
    stored_file_path: str,
    team_owner: str,
    doc_category: str,
    metadata: dict | None = None,
    source_url: str = '',
    external_id: str = '',
    checksum: str = '',
    source_last_modified_at=None,
    dry_run: bool = False,
) -> ImportResult:
    metadata = metadata or {}
    existing = find_existing_document(
        source_type=source_type,
        external_id=external_id,
        checksum=checksum,
    )

    if dry_run:
        detail = 'would update existing document' if existing else 'would create new document'
        return ImportResult(
            status='dry_run',
            document_id=str(existing.id) if existing else None,
            title=title,
            detail=detail,
        )

    document_defaults = {
        'title': title,
        'file_path': stored_file_path,
        'team_owner': team_owner,
        'doc_category': doc_category,
        'status': Document.ProcessingStatus.QUEUED,
        'error_message': '',
        'source_url': source_url,
        'external_id': external_id,
        'checksum': checksum,
        'metadata': metadata,
        'source_last_modified_at': source_last_modified_at,
    }

    if existing:
        for field_name, value in document_defaults.items():
            setattr(existing, field_name, value)
        existing.chunk_count = 0
        existing.save()
        document = existing
    else:
        document = Document.objects.create(source_type=source_type, **document_defaults)

    from apps.ingestion.pipeline import IngestionPipeline

    pipeline = IngestionPipeline()
    result = pipeline.process_document(str(document.id))

    if result['status'] == 'indexed':
        return ImportResult(
            status='imported',
            document_id=str(document.id),
            title=title,
            detail=f"indexed {result['chunk_count']} chunks",
        )

    return ImportResult(
        status='failed',
        document_id=str(document.id),
        title=title,
        detail=result.get('error', 'Unknown ingestion error'),
    )


def summarize_counts(results: list[dict]) -> dict:
    summary = {'imported': 0, 'failed': 0, 'skipped': 0, 'dry_run': 0}
    for item in results:
        status = item.get('status')
        if status in summary:
            summary[status] += 1
    return summary


def mark_document_indexed(document: Document, extraction_metadata: dict | None = None) -> None:
    merged_metadata = {**(document.metadata or {})}
    if extraction_metadata:
        merged_metadata['extraction'] = extraction_metadata
    document.metadata = merged_metadata
    document.last_indexed_at = timezone.now()
