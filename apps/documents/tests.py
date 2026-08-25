from importlib import import_module
import shutil
import tempfile
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.apps import apps as global_apps
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.documents.models import Document
from apps.ingestion.models import Chunk


migration_module = import_module("apps.documents.migrations.0004_normalize_github_code_source_type")


class GitHubSourceNormalizationTests(TestCase):
    def test_old_github_code_rows_are_normalized_to_github(self):
        document = Document.objects.create(
            title="backend/auth/views.py",
            source_type="github_code",
            file_path="media/github/auth_views.py",
            metadata={},
        )
        chunk = Chunk.objects.create(
            document=document,
            chunk_text="auth code",
            chunk_index=0,
            token_count=2,
            metadata={},
        )

        migration_module.normalize_github_code_documents(global_apps, None)

        document.refresh_from_db()
        chunk.refresh_from_db()

        self.assertEqual(document.source_type, "github")
        self.assertEqual(document.metadata["file_type"], "code")
        self.assertEqual(chunk.metadata["file_type"], "code")
        self.assertEqual(chunk.metadata["source_type"], "github")


class DocumentUploadRateLimitTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.media_root = tempfile.mkdtemp()
        cache.clear()
        self.user = get_user_model().objects.create_user(
            username='editor-user',
            password='secret123',
            role='editor',
            team='Platform',
        )
        self.client.force_authenticate(user=self.user)

    def tearDown(self):
        cache.clear()
        shutil.rmtree(self.media_root, ignore_errors=True)

    def _upload_file(self, name="guide.md", content=b"# Guide\nhello"):
        return SimpleUploadedFile(name, content, content_type="text/markdown")

    @override_settings(
        MEDIA_ROOT=tempfile.gettempdir(),
        UPLOAD_RATE_LIMIT_PER_HOUR='1/h',
    )
    @patch("apps.documents.views.process_document_task.delay")
    def test_upload_rate_limit_returns_json_429(self, process_document_delay):
        process_document_delay.return_value.id = "task-1"
        with self.settings(MEDIA_ROOT=self.media_root):
            response_one = self.client.post(
                "/api/documents/upload/",
                {"file": self._upload_file("one.md"), "team_owner": "Platform"},
                format="multipart",
            )
            response_two = self.client.post(
                "/api/documents/upload/",
                {"file": self._upload_file("two.md"), "team_owner": "Platform"},
                format="multipart",
            )

        self.assertEqual(response_one.status_code, 202)
        self.assertEqual(response_two.status_code, 429)
        self.assertIn("Too many upload requests", response_two.data["error"])

    @override_settings(MEDIA_ROOT=tempfile.gettempdir(), UPLOAD_RATE_LIMIT_PER_HOUR='10/h')
    @patch("apps.documents.views.process_document_task.delay")
    def test_upload_returns_202_and_queues_background_task(self, process_document_delay):
        process_document_delay.return_value.id = "celery-task-123"
        with self.settings(MEDIA_ROOT=self.media_root):
            response = self.client.post(
                "/api/documents/upload/",
                {"file": self._upload_file(), "team_owner": "Platform"},
                format="multipart",
            )

        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.data["status"], "queued")
        self.assertEqual(response.data["task_id"], "celery-task-123")
        document = Document.objects.get(id=response.data["document_id"])
        self.assertEqual(document.status, Document.ProcessingStatus.QUEUED)
        process_document_delay.assert_called_once_with(str(document.id))

    @override_settings(MEDIA_ROOT=tempfile.gettempdir(), UPLOAD_RATE_LIMIT_PER_HOUR='10/h')
    @patch("apps.documents.views.process_document_task.delay", side_effect=RuntimeError("broker down"))
    def test_upload_marks_document_failed_when_task_queueing_fails(self, process_document_delay):
        with self.settings(MEDIA_ROOT=self.media_root):
            response = self.client.post(
                "/api/documents/upload/",
                {"file": self._upload_file(), "team_owner": "Platform"},
                format="multipart",
            )

        self.assertEqual(response.status_code, 500)
        document = Document.objects.get(id=response.data["document_id"])
        self.assertEqual(document.status, Document.ProcessingStatus.FAILED)
        self.assertIn("broker down", document.error_message)

    @override_settings(MEDIA_ROOT=tempfile.gettempdir(), UPLOAD_RATE_LIMIT_PER_HOUR='10/h')
    @patch("apps.documents.views.process_document_task.delay")
    def test_upload_rejects_spoofed_pdf_content(self, process_document_delay):
        with self.settings(MEDIA_ROOT=self.media_root):
            response = self.client.post(
                "/api/documents/upload/",
                {"file": self._upload_file(name="malware.pdf", content=b"MZ fake exe"), "team_owner": "Platform"},
                format="multipart",
            )

        self.assertEqual(response.status_code, 400)
        self.assertIn("does not match", response.data["error"])
        process_document_delay.assert_not_called()

    @override_settings(MEDIA_ROOT=tempfile.gettempdir(), UPLOAD_RATE_LIMIT_PER_HOUR='10/h')
    @patch("apps.documents.views.process_document_task.delay")
    def test_upload_sanitizes_markdown_before_saving(self, process_document_delay):
        process_document_delay.return_value.id = "celery-task-123"
        with self.settings(MEDIA_ROOT=self.media_root):
            response = self.client.post(
                "/api/documents/upload/",
                {
                    "file": self._upload_file(
                        content=b"# Guide\n<script>alert(1)</script>\n[click](javascript:alert(1))\nhello"
                    ),
                    "team_owner": "Platform",
                },
                format="multipart",
            )

        self.assertEqual(response.status_code, 202)
        document = Document.objects.get(id=response.data["document_id"])
        with open(document.file_path, "r", encoding="utf-8") as handle:
            saved_content = handle.read()
        self.assertNotIn("<script>", saved_content)
        self.assertNotIn("javascript:", saved_content)
