"""
rebuild_search_vectors — Populate search_vector for ALL existing Chunk records.

This is needed because:
  1. The search_vector field was added AFTER documents were ingested
  2. Existing chunks have search_vector = NULL
  3. BM25 search can't find chunks with NULL search_vectors

After running this, all existing chunks become BM25-searchable
without re-ingesting the documents.

Usage:
    python manage.py rebuild_search_vectors
"""

from django.core.management.base import BaseCommand
from django.db import connection


class Command(BaseCommand):
    help = "Rebuild PostgreSQL search_vector for all existing Chunk records."

    def handle(self, *args, **options):
        from apps.ingestion.models import Chunk

        total = Chunk.objects.count()
        null_count = Chunk.objects.filter(search_vector__isnull=True).count()

        self.stdout.write(f"\nTotal chunks: {total}")
        self.stdout.write(f"Chunks missing search_vector: {null_count}")

        if null_count == 0:
            self.stdout.write(self.style.SUCCESS(
                "All chunks already have search_vector populated. Nothing to do."
            ))
            return

        self.stdout.write(f"\nPopulating search_vector for {null_count} chunks...")

        # Use raw SQL for performance — a single UPDATE computes
        # to_tsvector('english', chunk_text) for all rows at once.
        # This is O(n) but only runs once, and PostgreSQL is fast
        # at batch tsvector generation (~10K chunks/second).
        with connection.cursor() as cursor:
            cursor.execute("""
                UPDATE chunks
                SET search_vector = to_tsvector('english', chunk_text)
                WHERE search_vector IS NULL
            """)
            updated = cursor.rowcount

        self.stdout.write(self.style.SUCCESS(
            f"\n✓ Updated {updated} chunks with search_vector."
        ))

        # Verify
        still_null = Chunk.objects.filter(search_vector__isnull=True).count()
        populated = Chunk.objects.filter(search_vector__isnull=False).count()
        self.stdout.write(f"  Populated: {populated}/{total}")
        self.stdout.write(f"  Still null: {still_null}")

        if still_null == 0:
            self.stdout.write(self.style.SUCCESS(
                "\n✓ All chunks now have search_vector. BM25 search is fully operational."
            ))
