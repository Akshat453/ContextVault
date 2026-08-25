from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsAdminOrgConfigAccess
from apps.ingestion.models import CodebaseSyncRun, OnboardingJob
from apps.ingestion.onboarding import estimate_completion, start_onboarding
from apps.ingestion.tasks import sync_codebase_task


def _parse_incremental_flag(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() not in {'false', '0', 'no', 'off'}
    return bool(value) if value is not None else True


class OrganizationSetupView(APIView):
    permission_classes = [IsAdminOrgConfigAccess]

    def post(self, request):
        payload = request.data or {}
        org_name = (payload.get('org_name') or '').strip()
        if not org_name:
            return Response({'error': 'org_name is required'}, status=status.HTTP_400_BAD_REQUEST)

        job = OnboardingJob.objects.create(org_name=org_name, payload=payload)
        start_onboarding(str(job.id))
        return Response({'job_id': str(job.id)}, status=status.HTTP_202_ACCEPTED)


class OrganizationSetupStatusView(APIView):
    permission_classes = [IsAdminOrgConfigAccess]

    def get(self, request, job_id):
        try:
            job = OnboardingJob.objects.get(id=job_id)
        except OnboardingJob.DoesNotExist:
            return Response({'error': 'Job not found'}, status=status.HTTP_404_NOT_FOUND)

        return Response({
            'status': job.status,
            'task_id': (job.payload or {}).get('task_id', ''),
            'total_documents': job.total_documents,
            'indexed': job.indexed,
            'failed': job.failed,
            'skipped': job.skipped,
            'estimated_completion': estimate_completion(job),
            'error_message': job.error_message,
        })


class CodebaseSyncView(APIView):
    permission_classes = [IsAdminOrgConfigAccess]

    def post(self, request):
        payload = request.data or {}
        org_name = (payload.get('org_name') or '').strip()
        if not org_name:
            return Response({'error': 'org_name is required'}, status=status.HTTP_400_BAD_REQUEST)

        incremental = _parse_incremental_flag(payload.get('incremental', True))
        sync_run = CodebaseSyncRun.objects.create(
            org_name=org_name,
            incremental=incremental,
            summary={'requested_payload': payload},
        )
        async_result = sync_codebase_task.delay(str(sync_run.id))
        sync_run.task_id = async_result.id
        sync_run.save(update_fields=['task_id', 'updated_at'])

        return Response(
            {
                'sync_run_id': str(sync_run.id),
                'task_id': async_result.id,
                'org_name': sync_run.org_name,
                'status': sync_run.status,
                'incremental': sync_run.incremental,
            },
            status=status.HTTP_202_ACCEPTED,
        )


class CodebaseSyncStatusView(APIView):
    permission_classes = [IsAdminOrgConfigAccess]

    def get(self, request, task_id):
        sync_run = CodebaseSyncRun.objects.filter(task_id=task_id).first()
        if not sync_run:
            return Response({'error': 'Task not found'}, status=status.HTTP_404_NOT_FOUND)

        return Response({
            'sync_run_id': str(sync_run.id),
            'task_id': sync_run.task_id,
            'org_name': sync_run.org_name,
            'status': sync_run.status,
            'incremental': sync_run.incremental,
            'progress_current': sync_run.progress_current,
            'progress_total': sync_run.progress_total,
            'repos_synced': sync_run.repos_synced,
            'files_processed': sync_run.files_processed,
            'chunks_created': sync_run.chunks_created,
            'chunks_deleted': sync_run.chunks_deleted,
            'error_message': sync_run.error_message,
            'summary': sync_run.summary,
            'started_at': sync_run.started_at.isoformat() if sync_run.started_at else None,
            'finished_at': sync_run.finished_at.isoformat() if sync_run.finished_at else None,
            'created_at': sync_run.created_at.isoformat(),
            'updated_at': sync_run.updated_at.isoformat(),
        })
