"""
Async organization onboarding orchestration.
"""

from __future__ import annotations

from pathlib import Path

from django.utils import timezone

from apps.documents.models import Document
from apps.ingestion.bulk_importer import run_bulk_import
from apps.ingestion.connectors.codebase_sync import CodebaseSyncPipeline
from apps.ingestion.connectors.confluence_connector import ConfluenceConnector
from apps.ingestion.connectors.github_connector import GitHubConnector
from apps.ingestion.import_utils import summarize_counts
from apps.ingestion.models import OnboardingJob, GitHubOrgSyncConfig


def start_onboarding(job_id: str) -> None:
    from apps.ingestion.tasks import run_onboarding_job_task

    job = OnboardingJob.objects.get(id=job_id)
    async_result = run_onboarding_job_task.delay(job_id)
    job.payload = {
        **(job.payload or {}),
        'task_id': async_result.id,
    }
    job.save(update_fields=['payload', 'updated_at'])


def estimate_completion(job: OnboardingJob) -> str:
    processed = job.indexed + job.failed + job.skipped
    if not job.started_at or processed == 0 or job.total_documents <= processed:
        return 'unknown'

    elapsed = max((timezone.now() - job.started_at).total_seconds(), 1)
    rate = processed / elapsed
    remaining = max(job.total_documents - processed, 0)
    seconds_left = int(remaining / rate) if rate else 0
    if seconds_left < 60:
        return f'{seconds_left} seconds'
    minutes = max(1, round(seconds_left / 60))
    return f'{minutes} minutes'


def _run_onboarding(job_id: str) -> None:
    job = OnboardingJob.objects.get(id=job_id)
    payload = job.payload or {}
    team = payload.get('team', '')
    branch = payload.get('branch', 'main')

    try:
        job.status = OnboardingJob.Status.IN_PROGRESS
        job.started_at = timezone.now()
        job.save(update_fields=['status', 'started_at', 'updated_at'])

        aggregate_results: list[dict] = []

        github_repos = payload.get('github_repos', []) or []
        for repo in github_repos:
            connector = GitHubConnector(
                repo_url=repo,
                token=payload.get('github_token', ''),
                branch=branch,
                team=team,
            )
            aggregate_results.extend(connector.sync())
            _update_job_counters(job, aggregate_results)

        github_app = payload.get('github_app') or {}
        if github_app.get('enabled') and github_app.get('org_name'):
            config, _ = GitHubOrgSyncConfig.objects.update_or_create(
                org_name=github_app['org_name'],
                defaults={
                    'app_id': str(github_app.get('app_id', '')),
                    'installation_id': str(github_app.get('installation_id', '')),
                    'private_key_path': github_app.get('private_key_path', ''),
                    'webhook_secret': github_app.get('webhook_secret', ''),
                    'status': GitHubOrgSyncConfig.Status.ACTIVE,
                },
            )
            summary = CodebaseSyncPipeline().sync_organisation(
                org_name=config.org_name,
                incremental=not bool(github_app.get('full_sync')),
            )
            for repo_summary in summary.get('repo_results', []):
                aggregate_results.append({
                    'status': 'imported' if not repo_summary['errors'] else 'failed',
                    'title': repo_summary['repo_name'],
                    'detail': (
                        f"{repo_summary['files_processed']} files, "
                        f"{repo_summary['chunks_created']} chunks, "
                        f"{len(repo_summary['errors'])} errors"
                    ),
                })
            _update_job_counters(job, aggregate_results)

        if payload.get('confluence_space') and payload.get('confluence_url'):
            connector = ConfluenceConnector(
                confluence_url=payload['confluence_url'],
                username=payload.get('confluence_username', ''),
                api_token=payload.get('confluence_token', ''),
                space_key=payload['confluence_space'],
                team=team,
            )
            aggregate_results.extend(connector.sync())
            _update_job_counters(job, aggregate_results)

        if payload.get('bulk_import_path'):
            bulk_result = run_bulk_import(
                source_dir=Path(payload['bulk_import_path']).expanduser(),
                team=team,
                category=payload.get('category', Document.DocCategory.WIKI),
                recursive=True,
                dry_run=False,
                skip_existing=True,
                concurrency=int(payload.get('concurrency', 4)),
            )
            aggregate_results.extend(bulk_result['results'])
            _update_job_counters(job, aggregate_results)

        _update_job_counters(job, aggregate_results)
        job.status = OnboardingJob.Status.COMPLETED if job.failed == 0 else OnboardingJob.Status.FAILED
        job.finished_at = timezone.now()
        job.save(update_fields=['status', 'finished_at', 'updated_at'])
    except Exception as exc:
        job.status = OnboardingJob.Status.FAILED
        job.error_message = str(exc)
        job.finished_at = timezone.now()
        job.save(update_fields=['status', 'error_message', 'finished_at', 'updated_at'])


def _update_job_counters(job: OnboardingJob, results: list[dict]) -> None:
    summary = summarize_counts(results)
    job.total_documents = len(results)
    job.indexed = summary['imported']
    job.failed = summary['failed']
    job.skipped = summary['skipped']
    job.save(update_fields=['total_documents', 'indexed', 'failed', 'skipped', 'updated_at'])
