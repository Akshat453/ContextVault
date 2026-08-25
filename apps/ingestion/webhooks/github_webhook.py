"""
GitHub webhook view for near-real-time code reindexing.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import threading

from django.conf import settings
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.ingestion.connectors.codebase_sync import CodebaseSyncPipeline

logger = logging.getLogger(__name__)


class GitHubWebhookView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        signature = request.headers.get('X-Hub-Signature-256', '')
        payload = request.body or b''
        if not self._is_valid_signature(payload, signature):
            return Response({'error': 'Invalid webhook signature'}, status=status.HTTP_401_UNAUTHORIZED)

        event = request.headers.get('X-GitHub-Event', '')
        if event != 'push':
            return Response({'message': 'Ignored non-push event'}, status=status.HTTP_200_OK)

        try:
            parsed = json.loads(payload.decode('utf-8'))
        except json.JSONDecodeError:
            return Response({'error': 'Invalid JSON payload'}, status=status.HTTP_400_BAD_REQUEST)

        threading.Thread(target=self._process_push_event, args=(parsed,), daemon=True).start()
        return Response({'message': 'Webhook accepted'}, status=status.HTTP_200_OK)

    @staticmethod
    def _is_valid_signature(payload: bytes, signature: str) -> bool:
        secret = getattr(settings, 'GITHUB_WEBHOOK_SECRET', '')
        if not secret:
            logger.warning("GitHub webhook secret is not configured")
            return False
        expected = 'sha256=' + hmac.new(secret.encode('utf-8'), payload, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature or '')

    @staticmethod
    def _process_push_event(payload: dict) -> None:
        repository = payload.get('repository', {}) or {}
        full_name = repository.get('full_name', '')
        if '/' not in full_name:
            logger.warning("Webhook missing repository full_name")
            return
        org_name, repo_name = full_name.split('/', 1)
        branch_ref = payload.get('ref', '')
        branch = branch_ref.split('/')[-1] if branch_ref else repository.get('default_branch', 'main')
        changed_files = set()
        deleted_files = set()
        for commit in payload.get('commits', []):
            changed_files.update(commit.get('added', []))
            changed_files.update(commit.get('modified', []))
            deleted_files.update(commit.get('removed', []))
        pipeline = CodebaseSyncPipeline()
        result = pipeline.sync_changed_files(
            org_name=org_name,
            repo_name=repo_name,
            branch=branch,
            changed_files=sorted(changed_files),
            deleted_files=sorted(deleted_files),
        )
        logger.info("GitHub webhook sync result for %s: %s", full_name, result)
