"""
Organization-scale GitHub codebase sync pipeline.
"""

from __future__ import annotations

import logging
from pathlib import Path

from django.utils import timezone

from apps.documents.models import Document
from apps.ingestion.connectors.github_org_connector import GitHubOrgConnector
from apps.ingestion.loaders.code_extractor import CodeExtractor
from apps.ingestion.models import Chunk, CodebaseSyncLog, GitHubOrgSyncConfig
from apps.ingestion.qdrant_service import QdrantService
from apps.ingestion.embedder import EmbeddingGenerator

logger = logging.getLogger(__name__)


class CodebaseSyncPipeline:
    def __init__(self, connector: GitHubOrgConnector | None = None):
        self.connector = connector
        self.extractor = CodeExtractor()
        self.embedder = EmbeddingGenerator()
        self.qdrant = QdrantService()
        self.qdrant.create_collection()

    def sync_organisation(self, org_name: str, incremental: bool = True, progress_callback=None) -> dict:
        connector = self._resolve_connector(org_name)
        repos = connector.discover_repos()
        summary = {
            'org_name': org_name,
            'total_repos': len(repos),
            'repos_synced': 0,
            'files_processed': 0,
            'chunks_created': 0,
            'chunks_deleted': 0,
            'errors': [],
            'repo_results': [],
        }
        if progress_callback:
            progress_callback(summary)
        for index, repo in enumerate(repos, start=1):
            try:
                repo_summary = self.sync_single_repo(
                    repo_name=repo['name'],
                    branch=repo.get('default_branch') or 'main',
                    connector=connector,
                    incremental=incremental,
                )
                summary['repos_synced'] += 1
                summary['files_processed'] += repo_summary['files_processed']
                summary['chunks_created'] += repo_summary['chunks_created']
                summary['chunks_deleted'] += repo_summary['chunks_deleted']
                summary['errors'].extend(repo_summary['errors'])
                summary['repo_results'].append(repo_summary)
            except Exception as exc:
                logger.exception("Repo sync failed for %s/%s", org_name, repo['name'])
                summary['errors'].append({'repo': repo['name'], 'error': str(exc)})
            if progress_callback:
                progress_callback(summary, repo_name=repo['name'], current=index, total=len(repos))
        return summary

    def sync_single_repo(
        self,
        repo_name: str,
        branch: str = 'main',
        connector: GitHubOrgConnector | None = None,
        incremental: bool = True,
    ) -> dict:
        connector = connector or self._resolve_connector()
        repo_info = connector.get_repo(repo_name)
        file_tree = connector.get_file_tree(repo_name, branch=branch)
        sync_log, _ = CodebaseSyncLog.objects.get_or_create(
            org_name=connector.org_name,
            repo_name=repo_name,
            branch=branch,
            defaults={'status': CodebaseSyncLog.Status.SUCCESS},
        )
        changed_files = {entry['path'] for entry in file_tree}
        if incremental and sync_log.last_sync_at:
            changed_files = set(connector.get_changed_files(repo_name, sync_log.last_sync_at))

        current_paths = {entry['path'] for entry in file_tree}
        indexed_docs = Document.objects.filter(
            source_type=Document.SourceType.GITHUB,
            external_id__startswith=f"{connector.org_name}/{repo_name}:",
        )
        indexed_paths = {doc.metadata.get('file_path') for doc in indexed_docs if doc.metadata.get('file_path')}
        deleted_paths = sorted(indexed_paths - current_paths)

        repo_summary = {
            'repo_name': repo_name,
            'files_processed': 0,
            'chunks_created': 0,
            'chunks_deleted': 0,
            'errors': [],
        }

        for file_entry in file_tree:
            file_path = file_entry['path']
            if incremental and sync_log.last_sync_at and file_path not in changed_files:
                continue
            try:
                file_summary = self._sync_file(connector, repo_info, repo_name, branch, file_path)
                repo_summary['files_processed'] += 1
                repo_summary['chunks_created'] += file_summary['chunks_created']
                repo_summary['chunks_deleted'] += file_summary['chunks_deleted']
            except Exception as exc:
                logger.exception("File sync failed for %s/%s:%s", connector.org_name, repo_name, file_path)
                repo_summary['errors'].append({'file_path': file_path, 'error': str(exc)})

        for deleted_path in deleted_paths:
            deleted = self._delete_indexed_file(connector.org_name, repo_name, deleted_path)
            repo_summary['chunks_deleted'] += deleted

        sync_log.last_sync_at = timezone.now()
        sync_log.total_files_indexed = repo_summary['files_processed']
        sync_log.total_chunks_indexed = repo_summary['chunks_created']
        sync_log.deleted_files = deleted_paths
        sync_log.error_log = repo_summary['errors']
        sync_log.summary = repo_summary
        sync_log.status = (
            CodebaseSyncLog.Status.SUCCESS if not repo_summary['errors']
            else CodebaseSyncLog.Status.PARTIAL if repo_summary['files_processed']
            else CodebaseSyncLog.Status.FAILED
        )
        sync_log.save()
        return repo_summary

    def sync_changed_files(self, org_name: str, repo_name: str, branch: str, changed_files: list[str], deleted_files: list[str]) -> dict:
        connector = self._resolve_connector(org_name)
        repo_info = connector.get_repo(repo_name)
        summary = {'repo_name': repo_name, 'files_processed': 0, 'chunks_created': 0, 'chunks_deleted': 0, 'errors': []}
        for file_path in changed_files:
            try:
                file_summary = self._sync_file(connector, repo_info, repo_name, branch, file_path)
                summary['files_processed'] += 1
                summary['chunks_created'] += file_summary['chunks_created']
                summary['chunks_deleted'] += file_summary['chunks_deleted']
            except Exception as exc:
                summary['errors'].append({'file_path': file_path, 'error': str(exc)})
        for file_path in deleted_files:
            summary['chunks_deleted'] += self._delete_indexed_file(org_name, repo_name, file_path)
        return summary

    def _sync_file(self, connector, repo_info, repo_name, branch, file_path) -> dict:
        file_content = connector.get_file_content(repo_name, file_path, branch)
        language = self.extractor.SUPPORTED_EXTENSIONS.get(Path(file_path).suffix.lower(), '')
        units = self.extractor.extract_by_language(
            content=file_content['content'],
            file_path=file_path,
            github_url=file_content['github_url'],
            language=language,
        )
        if not units:
            return {'chunks_created': 0, 'chunks_deleted': 0}

        chunk_payloads = []
        for index, unit in enumerate(units):
            unit['chunk_index'] = index
            chunk_payloads.append(self.extractor.build_chunk_dict(unit, repo_name=repo_name, org_name=connector.org_name))

        document = self._upsert_code_document(connector.org_name, repo_name, branch, repo_info, file_path, file_content, len(chunk_payloads))
        deleted_count = self._replace_document_chunks(document, chunk_payloads)
        return {'chunks_created': len(chunk_payloads), 'chunks_deleted': deleted_count}

    def _upsert_code_document(self, org_name, repo_name, branch, repo_info, file_path, file_content, chunk_count):
        external_id = f"{org_name}/{repo_name}:{file_path}"
        defaults = {
            'title': f"{repo_name}/{file_path}",
            'file_path': file_path,
            'team_owner': '',
            'doc_category': Document.DocCategory.WIKI,
            'status': Document.ProcessingStatus.INDEXED,
            'chunk_count': chunk_count,
            'error_message': '',
            'source_url': file_content['github_url'],
            'checksum': file_content['sha'],
            'metadata': {
                'org_name': org_name,
                'repo_name': repo_name,
                'file_path': file_path,
                'branch': branch,
                'github_url': file_content['github_url'],
                'raw_url': file_content['raw_url'],
                'repo_topics': repo_info.get('topics', []),
                'repo_language': repo_info.get('language'),
                'import_strategy': 'github_app_org_sync',
            },
            'source_last_modified_at': timezone.now(),
            'last_indexed_at': timezone.now(),
        }
        document, _ = Document.objects.update_or_create(
            source_type=Document.SourceType.GITHUB,
            external_id=external_id,
            defaults=defaults,
        )
        return document

    def _replace_document_chunks(self, document: Document, chunk_payloads: list[dict]) -> int:
        old_chunk_count = Chunk.objects.filter(document=document).count()
        self.qdrant.delete_document_chunks(str(document.id))
        Chunk.objects.filter(document=document).delete()

        vectors = []
        chunk_objects = []
        chunk_texts = [item['chunk_text'] for item in chunk_payloads]
        embeddings = self.embedder.generate_batch_embeddings(chunk_texts)
        for payload, embedding in zip(chunk_payloads, embeddings):
            point_id = self.qdrant.generate_point_id()
            metadata = payload['metadata']
            vectors.append({
                'qdrant_point_id': point_id,
                'embedding': embedding,
                'chunk_text': payload['chunk_text'],
                'chunk_index': payload['chunk_index'],
                'document_id': str(document.id),
                'document_title': document.title,
                'team_owner': document.team_owner,
                'doc_category': document.doc_category,
                'source_type': Document.SourceType.GITHUB,
                'metadata': metadata,
                'page_numbers': [],
                'page_primary': None,
                'section_heading': None,
                'char_start': None,
                'char_end': None,
            })
            chunk_objects.append(
                Chunk(
                    document=document,
                    chunk_text=payload['chunk_text'],
                    chunk_index=payload['chunk_index'],
                    token_count=payload['token_count'],
                    qdrant_point_id=point_id,
                    metadata=metadata,
                )
            )

        self.qdrant.upsert_chunks(vectors)
        Chunk.objects.bulk_create(chunk_objects)
        document.chunk_count = len(chunk_objects)
        document.status = Document.ProcessingStatus.INDEXED
        document.last_indexed_at = timezone.now()
        document.save(update_fields=['chunk_count', 'status', 'last_indexed_at', 'updated_at'])
        return old_chunk_count

    def _delete_indexed_file(self, org_name: str, repo_name: str, file_path: str) -> int:
        document = Document.objects.filter(
            source_type=Document.SourceType.GITHUB,
            external_id=f"{org_name}/{repo_name}:{file_path}",
        ).first()
        if not document:
            return 0
        deleted_count = Chunk.objects.filter(document=document).count()
        self.qdrant.delete_document_chunks(str(document.id))
        document.delete()
        return deleted_count

    def _resolve_connector(self, org_name: str | None = None) -> GitHubOrgConnector:
        if self.connector is not None:
            return self.connector
        target_org = org_name or ''
        config = None
        if target_org:
            config = GitHubOrgSyncConfig.objects.filter(
                org_name=target_org,
                status=GitHubOrgSyncConfig.Status.ACTIVE,
            ).first()
        if not config:
            config = GitHubOrgSyncConfig.objects.filter(status=GitHubOrgSyncConfig.Status.ACTIVE).first()
        if not config:
            raise ValueError("No active GitHub organization sync configuration found")
        self.connector = GitHubOrgConnector(
            app_id=config.app_id,
            private_key_path=config.private_key_path,
            installation_id=config.installation_id,
            org_name=config.org_name,
        )
        return self.connector
