from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.ingestion.models import OnboardingJob
from apps.ingestion.onboarding import estimate_completion, start_onboarding


class OrganizationSetupView(APIView):
    def post(self, request):
        payload = request.data or {}
        org_name = (payload.get('org_name') or '').strip()
        if not org_name:
            return Response({'error': 'org_name is required'}, status=status.HTTP_400_BAD_REQUEST)

        job = OnboardingJob.objects.create(org_name=org_name, payload=payload)
        start_onboarding(str(job.id))
        return Response({'job_id': str(job.id)}, status=status.HTTP_202_ACCEPTED)


class OrganizationSetupStatusView(APIView):
    def get(self, request, job_id):
        try:
            job = OnboardingJob.objects.get(id=job_id)
        except OnboardingJob.DoesNotExist:
            return Response({'error': 'Job not found'}, status=status.HTTP_404_NOT_FOUND)

        return Response({
            'status': job.status,
            'total_documents': job.total_documents,
            'indexed': job.indexed,
            'failed': job.failed,
            'skipped': job.skipped,
            'estimated_completion': estimate_completion(job),
            'error_message': job.error_message,
        })
