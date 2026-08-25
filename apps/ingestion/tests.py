from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.ingestion.models import CodebaseSyncRun, OnboardingJob


@override_settings(CELERY_TASK_ALWAYS_EAGER=True, CELERY_TASK_EAGER_PROPAGATES=True)
class AsyncIngestionApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = get_user_model().objects.create_user(
            username='admin-sync',
            password='secret123',
            role='admin',
            team='Platform',
        )
        self.client.force_authenticate(user=self.admin)

    @patch('apps.ingestion.views.sync_codebase_task.delay')
    def test_codebase_sync_returns_task_id_and_creates_sync_run(self, sync_delay):
        sync_delay.return_value.id = 'sync-task-1'

        response = self.client.post(
            '/api/org/sync/',
            {'org_name': 'acme', 'incremental': True},
            format='json',
        )

        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.data['task_id'], 'sync-task-1')
        sync_run = CodebaseSyncRun.objects.get(task_id='sync-task-1')
        self.assertEqual(sync_run.org_name, 'acme')
        self.assertEqual(sync_run.status, CodebaseSyncRun.Status.QUEUED)

    def test_codebase_sync_status_returns_404_for_unknown_task(self):
        response = self.client.get('/api/org/sync/status/missing-task/')

        self.assertEqual(response.status_code, 404)

    @patch('apps.ingestion.tasks.run_onboarding_job_task.delay')
    def test_start_onboarding_enqueues_celery_task(self, onboarding_delay):
        onboarding_delay.return_value.id = 'onboarding-task-1'

        response = self.client.post(
            '/api/org/setup/',
            {'org_name': 'acme'},
            format='json',
        )

        self.assertEqual(response.status_code, 202)
        job = OnboardingJob.objects.get(id=response.data['job_id'])
        self.assertEqual(job.payload['task_id'], 'onboarding-task-1')
