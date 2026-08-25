import logging

from celery import shared_task
from django.db import close_old_connections
from django.utils import timezone

from apps.ingestion.connectors.codebase_sync import CodebaseSyncPipeline
from apps.ingestion.models import CodebaseSyncRun, OnboardingJob
from apps.ingestion.onboarding import _run_onboarding
from apps.ingestion.pipeline import IngestionPipeline

logger = logging.getLogger(__name__)


@shared_task(bind=True)
def process_document_task(self, document_id: str) -> dict:
    close_old_connections()
    try:
        return IngestionPipeline().process_document(document_id)
    finally:
        close_old_connections()


@shared_task(bind=True)
def sync_codebase_task(self, sync_run_id: str) -> dict:
    close_old_connections()
    sync_run = CodebaseSyncRun.objects.get(id=sync_run_id)
    sync_run.status = CodebaseSyncRun.Status.IN_PROGRESS
    sync_run.started_at = timezone.now()
    sync_run.error_message = ''
    sync_run.save(update_fields=['status', 'started_at', 'error_message', 'updated_at'])

    def progress_callback(summary: dict, repo_name: str | None = None, current: int | None = None, total: int | None = None) -> None:
        sync_run.progress_current = current or 0
        sync_run.progress_total = total or summary.get('total_repos', 0)
        sync_run.repos_synced = summary.get('repos_synced', 0)
        sync_run.files_processed = summary.get('files_processed', 0)
        sync_run.chunks_created = summary.get('chunks_created', 0)
        sync_run.chunks_deleted = summary.get('chunks_deleted', 0)
        sync_run.summary = {
            **summary,
            'last_repo_name': repo_name or '',
        }
        sync_run.save(
            update_fields=[
                'progress_current',
                'progress_total',
                'repos_synced',
                'files_processed',
                'chunks_created',
                'chunks_deleted',
                'summary',
                'updated_at',
            ]
        )
        self.update_state(
            state='PROGRESS',
            meta={
                'progress_current': sync_run.progress_current,
                'progress_total': sync_run.progress_total,
                'repos_synced': sync_run.repos_synced,
                'files_processed': sync_run.files_processed,
                'chunks_created': sync_run.chunks_created,
                'chunks_deleted': sync_run.chunks_deleted,
                'last_repo_name': repo_name or '',
            },
        )

    try:
        summary = CodebaseSyncPipeline().sync_organisation(
            org_name=sync_run.org_name,
            incremental=sync_run.incremental,
            progress_callback=progress_callback,
        )
    except Exception as exc:
        logger.exception("Codebase sync failed for run_id=%s", sync_run.id)
        sync_run.status = CodebaseSyncRun.Status.FAILED
        sync_run.error_message = str(exc)
        sync_run.finished_at = timezone.now()
        sync_run.save(update_fields=['status', 'error_message', 'finished_at', 'updated_at'])
        raise

    sync_run.summary = summary
    sync_run.repos_synced = summary.get('repos_synced', 0)
    sync_run.files_processed = summary.get('files_processed', 0)
    sync_run.chunks_created = summary.get('chunks_created', 0)
    sync_run.chunks_deleted = summary.get('chunks_deleted', 0)
    sync_run.progress_current = sync_run.progress_total or summary.get('total_repos', 0)
    sync_run.progress_total = summary.get('total_repos', 0)
    sync_run.finished_at = timezone.now()
    sync_run.status = (
        CodebaseSyncRun.Status.SUCCESS if not summary.get('errors')
        else CodebaseSyncRun.Status.PARTIAL if summary.get('repos_synced')
        else CodebaseSyncRun.Status.FAILED
    )
    sync_run.save(
        update_fields=[
            'summary',
            'repos_synced',
            'files_processed',
            'chunks_created',
            'chunks_deleted',
            'progress_current',
            'progress_total',
            'finished_at',
            'status',
            'updated_at',
        ]
    )
    close_old_connections()
    return summary


@shared_task(bind=True)
def run_onboarding_job_task(self, job_id: str) -> None:
    close_old_connections()
    try:
        _run_onboarding(job_id)
    finally:
        close_old_connections()
