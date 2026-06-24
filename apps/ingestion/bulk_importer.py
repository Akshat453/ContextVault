"""
Filesystem bulk import service shared by the management command and org onboarding.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from tqdm import tqdm

from apps.documents.models import Document
from apps.ingestion.import_utils import (
    compute_file_checksum,
    detect_source_type,
    find_existing_document,
    infer_doc_category,
    persist_file_copy,
    summarize_counts,
    upsert_document_and_ingest,
)


def discover_files(source_dir: Path, recursive: bool = False) -> list[Path]:
    pattern = '**/*' if recursive else '*'
    candidates = []
    for path in source_dir.glob(pattern):
        if path.is_file() and detect_source_type(path):
            candidates.append(path)
    return sorted(candidates)


def process_bulk_file(
    file_path: Path,
    *,
    team: str,
    default_category: str,
    source_root: Path,
    dry_run: bool = False,
    skip_existing: bool = False,
) -> dict:
    source_type = detect_source_type(file_path)
    if not source_type:
        return {'status': 'skipped', 'title': file_path.name, 'detail': 'unsupported file type'}

    checksum = compute_file_checksum(file_path)
    existing = find_existing_document(source_type=source_type, checksum=checksum)
    if skip_existing and existing:
        return {
            'status': 'skipped',
            'title': file_path.name,
            'detail': 'checksum already indexed',
            'document_id': str(existing.id),
        }

    relative_path = file_path.relative_to(source_root)
    doc_category = infer_doc_category(relative_path, default_category)
    stored_file_path = str(file_path) if dry_run else persist_file_copy(file_path)

    result = upsert_document_and_ingest(
        title=file_path.name,
        source_type=source_type,
        stored_file_path=stored_file_path,
        team_owner=team,
        doc_category=doc_category,
        metadata={
            'original_path': str(file_path),
            'relative_path': str(relative_path),
            'import_strategy': 'bulk_import',
        },
        checksum=checksum,
        dry_run=dry_run,
    )
    return result.__dict__


def run_bulk_import(
    *,
    source_dir: Path,
    team: str,
    category: str,
    recursive: bool = False,
    dry_run: bool = False,
    skip_existing: bool = False,
    concurrency: int = 4,
    log_path: Path | None = None,
) -> dict:
    files = discover_files(source_dir, recursive=recursive)
    if not files:
        return {'results': [], 'summary': {'imported': 0, 'failed': 0, 'skipped': 0, 'dry_run': 0}}

    results: list[dict] = []

    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as executor:
        futures = [
            executor.submit(
                process_bulk_file,
                file_path,
                team=team,
                default_category=category,
                source_root=source_dir,
                dry_run=dry_run,
                skip_existing=skip_existing,
            )
            for file_path in files
        ]
        for future in tqdm(as_completed(futures), total=len(futures), desc='Importing documents'):
            results.append(future.result())

    summary = summarize_counts(results)
    if log_path:
        payload = {'source_dir': str(source_dir), 'results': results, 'summary': summary}
        log_path.write_text(json.dumps(payload, indent=2, default=str), encoding='utf-8')

    return {'results': results, 'summary': summary}
