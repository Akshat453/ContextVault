from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.core.models import SecurityLog
from apps.documents.models import Document


@override_settings(
    SEARCH_RATE_LIMIT_PER_MINUTE='100/m',
    SEARCH_RATE_LIMIT_PER_HOUR='100/h',
    SEARCH_RATE_LIMIT_PER_DAY='500/d',
    UPLOAD_RATE_LIMIT_PER_HOUR='10/h',
    MAX_DAILY_LLM_TOKENS=500000,
)
class AuthAndRbacTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.User = get_user_model()
        self.admin = self.User.objects.create_user(
            username='admin-user',
            password='secret123',
            role='admin',
            team='Platform',
            is_staff=True,
        )
        self.editor = self.User.objects.create_user(
            username='editor-user',
            password='secret123',
            role='editor',
            team='Platform',
        )
        self.viewer = self.User.objects.create_user(
            username='viewer-user',
            password='secret123',
            role='viewer',
            team='Payments',
        )
        self.viewer_no_team = self.User.objects.create_user(
            username='viewer-no-team',
            password='secret123',
            role='viewer',
            team='',
        )
        self.viewer_api_key = self.viewer.api_key
        self.document = Document.objects.create(
            title='Runbook',
            source_type='markdown',
            file_path='media/documents/runbook.md',
            team_owner='Platform',
            doc_category='runbook',
            status='indexed',
        )

    def test_login_returns_access_refresh_and_user(self):
        response = self.client.post(
            '/api/auth/login/',
            {'username': 'admin-user', 'password': 'secret123'},
            format='json',
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn('access', response.data)
        self.assertIn('refresh', response.data)
        self.assertEqual(response.data['user']['role'], 'admin')

    def test_user_manager_defaults_are_applied(self):
        user = self.User.objects.create_user(username='default-user', password='secret123')
        superuser = self.User.objects.create_superuser(
            username='boss-user',
            email='boss@example.com',
            password='secret123',
        )

        self.assertEqual(user.role, 'viewer')
        self.assertEqual(superuser.role, 'admin')
        self.assertTrue(superuser.is_staff)

    def test_refresh_returns_access_token(self):
        login_response = self.client.post(
            '/api/auth/login/',
            {'username': 'admin-user', 'password': 'secret123'},
            format='json',
        )

        response = self.client.post(
            '/api/auth/refresh/',
            {'refresh': login_response.data['refresh']},
            format='json',
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn('access', response.data)

    def test_logout_blacklists_refresh_token(self):
        login_response = self.client.post(
            '/api/auth/login/',
            {'username': 'admin-user', 'password': 'secret123'},
            format='json',
        )
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {login_response.data['access']}")

        logout_response = self.client.post(
            '/api/auth/logout/',
            {'refresh': login_response.data['refresh']},
            format='json',
        )
        refresh_response = self.client.post(
            '/api/auth/refresh/',
            {'refresh': login_response.data['refresh']},
            format='json',
        )

        self.assertEqual(logout_response.status_code, 200)
        self.assertEqual(refresh_response.status_code, 401)

    def test_api_key_auth_returns_profile(self):
        self.client.credentials(HTTP_AUTHORIZATION=f'ApiKey {self.viewer_api_key}')

        response = self.client.get('/api/users/me/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['username'], 'viewer-user')
        self.assertNotIn('api_key', response.data)
        self.assertEqual(response.data['api_key_prefix'], self.viewer.api_key_prefix)

    @patch("apps.retrieval.views.AnswerGenerator")
    def test_viewer_search_forces_team_filter(self, generator_cls):
        captured = {}

        def answer(**kwargs):
            captured['filters'] = kwargs['filters']
            return {
                "answer": "Team scoped answer",
                "citations": {},
                "sources": [],
                "chunks": [],
                "confidence": 0.9,
                "confidence_level": "high",
                "retrieval_confidence": 0.9,
                "retrieval_level": "high",
                "faithfulness_score": 0.9,
                "faithfulness_level": "high",
                "faithfulness_flag": False,
                "warning_phrases": [],
                "overall_reliability": 0.9,
                "overall_level": "high",
                "is_fallback": False,
                "top_reranker_score": 1.0,
            }

        generator_cls.return_value.answer.side_effect = answer
        self.client.force_authenticate(user=self.viewer)

        response = self.client.post(
            '/api/search/',
            {'query': 'deploy', 'filters': {'team_owner': 'Platform'}},
            format='json',
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(captured['filters']['team_owner'], 'Payments')

    @patch("apps.retrieval.views.AnswerGenerator")
    def test_suspicious_search_query_is_logged_and_sanitized(self, generator_cls):
        captured = {}

        def answer(**kwargs):
            captured['query'] = kwargs['query']
            return {
                "answer": "Safe answer",
                "citations": {},
                "sources": [],
                "chunks": [],
                "confidence": 0.9,
                "confidence_level": "high",
                "retrieval_confidence": 0.9,
                "retrieval_level": "high",
                "faithfulness_score": 0.9,
                "faithfulness_level": "high",
                "faithfulness_flag": False,
                "warning_phrases": [],
                "overall_reliability": 0.9,
                "overall_level": "high",
                "is_fallback": False,
                "top_reranker_score": 1.0,
            }

        generator_cls.return_value.answer.side_effect = answer
        self.client.force_authenticate(user=self.editor)

        response = self.client.post(
            '/api/search/',
            {'query': "<script>alert(1)</script> union select deployments"},
            format='json',
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotIn('<script>', captured['query'])
        log = SecurityLog.objects.get(event_type='search_query')
        self.assertIn('union select', log.matched_patterns)
        self.assertIn('<script', log.matched_patterns)

    @patch("apps.retrieval.views.AnswerGenerator")
    def test_viewer_without_team_is_rejected_from_search(self, generator_cls):
        self.client.force_authenticate(user=self.viewer_no_team)

        response = self.client.post('/api/search/', {'query': 'deploy'}, format='json')

        self.assertEqual(response.status_code, 403)
        self.assertIn('assigned to a team', response.data['error'])
        generator_cls.return_value.answer.assert_not_called()

    @patch("apps.retrieval.views.AnswerGenerator")
    def test_editor_search_preserves_team_filter(self, generator_cls):
        captured = {}

        def answer(**kwargs):
            captured['filters'] = kwargs['filters']
            return {
                "answer": "Editor answer",
                "citations": {},
                "sources": [],
                "chunks": [],
                "confidence": 0.9,
                "confidence_level": "high",
                "retrieval_confidence": 0.9,
                "retrieval_level": "high",
                "faithfulness_score": 0.9,
                "faithfulness_level": "high",
                "faithfulness_flag": False,
                "warning_phrases": [],
                "overall_reliability": 0.9,
                "overall_level": "high",
                "is_fallback": False,
                "top_reranker_score": 1.0,
            }

        generator_cls.return_value.answer.side_effect = answer
        self.client.force_authenticate(user=self.editor)

        response = self.client.post(
            '/api/search/',
            {'query': 'deploy', 'filters': {'team_owner': 'Platform'}},
            format='json',
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(captured['filters']['team_owner'], 'Platform')

    def test_viewer_cannot_access_analytics(self):
        self.client.force_authenticate(user=self.viewer)

        response = self.client.get('/api/analytics/summary/')

        self.assertEqual(response.status_code, 403)

    def test_editor_can_access_analytics(self):
        self.client.force_authenticate(user=self.editor)

        response = self.client.get('/api/analytics/summary/')

        self.assertEqual(response.status_code, 200)

    def test_editor_cannot_delete_document(self):
        self.client.force_authenticate(user=self.editor)

        response = self.client.delete(f'/api/documents/{self.document.id}/')

        self.assertEqual(response.status_code, 403)

    def test_admin_can_rotate_api_key(self):
        self.client.force_authenticate(user=self.admin)
        old_hash = self.editor.api_key_hash

        response = self.client.post(f'/api/users/{self.editor.id}/rotate-api-key/', format='json')

        self.assertEqual(response.status_code, 200)
        self.editor.refresh_from_db()
        self.assertNotEqual(self.editor.api_key_hash, old_hash)
        self.assertTrue(self.editor.verify_api_key(response.data['api_key']))
        self.assertEqual(response.data['api_key_prefix'], self.editor.api_key_prefix)

    def test_admin_can_create_user(self):
        self.client.force_authenticate(user=self.admin)

        response = self.client.post(
            '/api/users/',
            {
                'username': 'new-user',
                'email': 'new@example.com',
                'password': 'secret123',
                'role': 'viewer',
                'team': 'SRE',
                'is_active': True,
            },
            format='json',
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.User.objects.get(username='new-user').team, 'SRE')
        self.assertIn('api_key', response.data)
