"""
Management Command: test_pipeline

Runs the full ingestion pipeline end-to-end on a test document.
This is your one-command verification that Steps 1-4 are working together:
  Document creation → Text extraction → Chunking → Embedding → Qdrant → PostgreSQL

Usage:
    python manage.py test_pipeline

What it does:
  1. Creates a test Markdown file with 3 paragraphs
  2. Creates a Document record in PostgreSQL
  3. Runs the full IngestionPipeline on it
  4. Prints every chunk that was created
  5. Verifies vectors exist in Qdrant
  6. Verifies Chunk records exist in PostgreSQL
  7. Cleans up the test data (optional)
"""

from django.core.management.base import BaseCommand
from pathlib import Path


class Command(BaseCommand):
    help = 'Run the full ingestion pipeline on a test document to verify everything works'

    def add_arguments(self, parser):
        parser.add_argument(
            '--keep',
            action='store_true',
            default=False,
            help='Keep the test document and chunks in the database after testing',
        )

    def handle(self, *args, **options):
        keep_data = options['keep']

        self.stdout.write(self.style.SUCCESS('\n' + '=' * 70))
        self.stdout.write(self.style.SUCCESS('INGESTION PIPELINE — END-TO-END TEST'))
        self.stdout.write(self.style.SUCCESS('=' * 70))

        # =====================================================================
        # STEP 1: Create a test Markdown file
        # =====================================================================
        self.stdout.write('\n📄 Step 1: Creating test document...')

        test_content = """# Incident Response Runbook

## Overview

This runbook describes the standard incident response procedure for our
production Kubernetes clusters. When a P1 or P2 alert fires, the on-call
engineer should follow these steps to diagnose and resolve the issue
within the target SLA of 30 minutes for P1 and 2 hours for P2 incidents.

## Step 1: Acknowledge the Alert

When PagerDuty fires an alert, acknowledge it within 5 minutes.
Open the incident channel in Slack (#incidents) and post the alert details.
Tag the relevant service owner using the service catalog in Backstage.
Start a Zoom bridge if the incident is P1 severity.

## Step 2: Diagnose the Root Cause

Check the following dashboards in order:
1. Grafana service dashboard — look for error rate spikes above 1%
2. Kubernetes pod status — run kubectl get pods to find CrashLoopBackOff
3. Database connections — check PostgreSQL active connections in pgAdmin
4. Network latency — review Istio service mesh metrics for timeouts

If the error rate is above 5%, consider rolling back the last deployment
using kubectl rollout undo deployment/service-name.

## Step 3: Apply the Fix

For deployment issues, rollback to the previous version:
kubectl rollout undo deployment/service-name
kubectl rollout status deployment/service-name

For database issues, check connection pool settings and restart the
connection pooler if needed. Monitor recovery for 15 minutes before
declaring the incident resolved.

## Step 4: Post-Incident Review

Within 48 hours of resolution, write a postmortem document covering:
- Timeline of events with timestamps
- Root cause analysis using the 5-Whys technique
- Action items to prevent recurrence
- Impact assessment including affected users and revenue impact

Share the postmortem in the #engineering-all Slack channel.
"""

        test_file_path = Path('media/test_docs/incident-response-runbook.md')
        test_file_path.parent.mkdir(parents=True, exist_ok=True)
        test_file_path.write_text(test_content)

        self.stdout.write(f'  ✅ Created: {test_file_path}')
        self.stdout.write(f'  📊 Content: {len(test_content)} chars, ~{len(test_content.split())} words')

        # =====================================================================
        # STEP 2: Create a Document record in PostgreSQL
        # =====================================================================
        self.stdout.write('\n💾 Step 2: Creating Document record in PostgreSQL...')

        from apps.documents.models import Document
        document = Document.objects.create(
            title='Incident Response Runbook (Test)',
            source_type='markdown',
            file_path=str(test_file_path),
            team_owner='SRE',
            doc_category='runbook',
            status='queued',
        )

        self.stdout.write(f'  ✅ Document created: {document.id}')
        self.stdout.write(f'  📋 Title: {document.title}')
        self.stdout.write(f'  📁 Source: {document.source_type}')
        self.stdout.write(f'  🔄 Status: {document.status}')

        # =====================================================================
        # STEP 3: Run the full pipeline
        # =====================================================================
        self.stdout.write('\n🚀 Step 3: Running IngestionPipeline...')
        self.stdout.write('  (This may take 10-30 seconds on first run — model loading)')

        from apps.ingestion.pipeline import IngestionPipeline
        pipeline = IngestionPipeline()
        result = pipeline.process_document(str(document.id))

        if result['status'] == 'indexed':
            self.stdout.write(self.style.SUCCESS(
                f'  ✅ Pipeline completed successfully!'
            ))
        else:
            self.stdout.write(self.style.ERROR(
                f'  ❌ Pipeline FAILED: {result["error"]}'
            ))
            return

        self.stdout.write(f'  📊 Chunks created: {result["chunk_count"]}')
        self.stdout.write(f'  ⏱️  Processing time: {result["processing_time_ms"]}ms')

        # =====================================================================
        # STEP 4: Print every chunk that was created
        # =====================================================================
        self.stdout.write('\n📦 Step 4: Chunks in PostgreSQL...')

        from apps.ingestion.models import Chunk
        chunks = Chunk.objects.filter(document=document).order_by('chunk_index')

        for chunk in chunks:
            preview = chunk.chunk_text[:80].replace('\n', ' ')
            self.stdout.write(
                f'  Chunk {chunk.chunk_index}: '
                f'[{chunk.token_count} tokens] '
                f'"{preview}..."'
            )
            self.stdout.write(
                f'         Qdrant ID: {chunk.qdrant_point_id}'
            )

        # =====================================================================
        # STEP 5: Verify vectors exist in Qdrant
        # =====================================================================
        self.stdout.write('\n🔍 Step 5: Verifying Qdrant vectors...')

        from apps.ingestion.qdrant_service import QdrantService
        qdrant = QdrantService()
        collection_info = qdrant.collection_info()

        self.stdout.write(f'  Collection: {collection_info["name"]}')
        self.stdout.write(f'  Total points: {collection_info.get("points_count", "unknown")}')
        self.stdout.write(f'  Status: {collection_info.get("status", "unknown")}')

        # Try a test search to verify vectors are searchable
        from apps.ingestion.embedder import EmbeddingGenerator
        embedder = EmbeddingGenerator()
        test_query = "How to rollback a Kubernetes deployment?"
        query_vector = embedder.generate_embedding(test_query)

        from qdrant_client import QdrantClient
        from django.conf import settings
        client = QdrantClient(
            host=settings.QDRANT_HOST,
            port=settings.QDRANT_PORT,
            api_key=getattr(settings, 'QDRANT_API_KEY', '') or None,
        )
        search_results = client.search(
            collection_name=settings.QDRANT_COLLECTION_NAME,
            query_vector=query_vector,
            limit=3,
        )

        self.stdout.write(f'\n  🔎 Test search: "{test_query}"')
        self.stdout.write(f'  Top {len(search_results)} results:')
        for i, hit in enumerate(search_results):
            text_preview = hit.payload.get('chunk_text', '')[:80].replace('\n', ' ')
            self.stdout.write(
                f'    {i+1}. Score: {hit.score:.4f} — "{text_preview}..."'
            )

        # =====================================================================
        # STEP 6: Verify Document status updated
        # =====================================================================
        self.stdout.write('\n✅ Step 6: Final verification...')

        document.refresh_from_db()
        self.stdout.write(f'  Document status: {document.status}')
        self.stdout.write(f'  Chunk count: {document.chunk_count}')
        self.stdout.write(f'  Chunks in DB: {chunks.count()}')
        self.stdout.write(f'  Vectors in Qdrant: {collection_info.get("points_count", "?")}')

        all_ok = (
            document.status == 'indexed'
            and document.chunk_count > 0
            and chunks.count() > 0
            and len(search_results) > 0
        )

        if all_ok:
            self.stdout.write(self.style.SUCCESS(
                '\n🎉 ALL CHECKS PASSED — Pipeline is working end-to-end!'
            ))
        else:
            self.stdout.write(self.style.ERROR(
                '\n⚠️  Some checks failed — review the output above.'
            ))

        # =====================================================================
        # STEP 7: Cleanup (optional)
        # =====================================================================
        if not keep_data:
            self.stdout.write('\n🧹 Cleaning up test data...')
            qdrant.delete_document_chunks(str(document.id))
            document.delete()  # CASCADE deletes chunks too
            test_file_path.unlink(missing_ok=True)
            self.stdout.write('  ✅ Test data cleaned up')
        else:
            self.stdout.write(
                f'\n📌 Test data kept (--keep flag). Document ID: {document.id}'
            )

        self.stdout.write(self.style.SUCCESS('\n' + '=' * 70))
        self.stdout.write(self.style.SUCCESS('PIPELINE TEST COMPLETE'))
        self.stdout.write(self.style.SUCCESS('=' * 70 + '\n'))
