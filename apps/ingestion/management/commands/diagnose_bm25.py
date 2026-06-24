"""
diagnose_bm25 — Diagnose why BM25 full-text search returns 0 results.

Runs step-by-step checks:
  1. Does the Chunk model have a search_vector field?
  2. How many Chunk records exist, and how many have search_vector populated?
  3. Can PostgreSQL generate a tsvector from chunk text?
  4. Does a raw full-text search query return any results?
  5. Does the Django ORM BM25SearchEngine return results?
  6. Summary diagnosis with fix instructions.

Usage:
    python manage.py diagnose_bm25
"""

from django.core.management.base import BaseCommand
from django.db import connection


class Command(BaseCommand):
    help = "Diagnose why PostgreSQL BM25 full-text search returns 0 results."

    def handle(self, *args, **options):
        from apps.ingestion.models import Chunk

        self.stdout.write(self.style.SUCCESS(
            "\n" + "=" * 70 + "\n"
            "  BM25 FULL-TEXT SEARCH DIAGNOSTIC\n"
            + "=" * 70 + "\n"
        ))

        # ==================================================================
        # CHECK 1: Does the Chunk model have a search_vector field?
        # ==================================================================
        self.stdout.write("CHECK 1: Does Chunk model have a 'search_vector' field?")
        has_field = hasattr(Chunk, 'search_vector')
        model_fields = [f.name for f in Chunk._meta.get_fields()]
        self.stdout.write(f"  Model fields: {model_fields}")
        if has_field:
            self.stdout.write(self.style.SUCCESS("  ✓ search_vector field EXISTS on model"))
        else:
            self.stdout.write(self.style.ERROR(
                "  ✗ search_vector field MISSING from Chunk model!\n"
                "    FIX: Add SearchVectorField to the Chunk model and run migrations."
            ))
            return

        # ==================================================================
        # CHECK 2: How many Chunk records exist + search_vector status?
        # ==================================================================
        self.stdout.write("\nCHECK 2: Chunk record counts")
        total_chunks = Chunk.objects.count()
        null_count = Chunk.objects.filter(search_vector__isnull=True).count()
        populated = total_chunks - null_count
        self.stdout.write(f"  Total chunks: {total_chunks}")
        self.stdout.write(f"  With search_vector: {populated}")
        self.stdout.write(f"  Missing search_vector: {null_count}")
        if total_chunks == 0:
            self.stdout.write(self.style.ERROR("  ✗ NO chunks! BM25 has nothing to search."))
            return
        if null_count > 0:
            self.stdout.write(self.style.WARNING(
                f"  ⚠ {null_count} chunks missing search_vector.\n"
                "    FIX: python manage.py rebuild_search_vectors"
            ))

        # ==================================================================
        # CHECK 3: Does the DB table have the column?
        # ==================================================================
        self.stdout.write("\nCHECK 3: Does the 'chunks' DB table have search_vector column?")
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT column_name, data_type 
                FROM information_schema.columns 
                WHERE table_name = 'chunks' 
                AND column_name = 'search_vector';
            """)
            row = cursor.fetchone()
            if row:
                self.stdout.write(self.style.SUCCESS(
                    f"  ✓ Column exists: {row[0]} (type: {row[1]})"
                ))
            else:
                self.stdout.write(self.style.ERROR(
                    "  ✗ Column missing! Run: python manage.py migrate ingestion"
                ))
                return

        # ==================================================================
        # CHECK 4: Can PostgreSQL generate tsvector from chunk text?
        # ==================================================================
        self.stdout.write("\nCHECK 4: Can PostgreSQL generate tsvector from chunk text?")
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT id, LEFT(chunk_text, 80) as preview,
                       to_tsvector('english', chunk_text) as generated
                FROM chunks LIMIT 1;
            """)
            row = cursor.fetchone()
            if row:
                self.stdout.write(f"  Preview: \"{row[1]}...\"")
                tsvector_str = str(row[2]) if row[2] else "NULL"
                self.stdout.write(f"  tsvector: {tsvector_str[:150]}...")
                self.stdout.write(self.style.SUCCESS("  ✓ PostgreSQL CAN generate tsvectors"))

        # ==================================================================
        # CHECK 5: Raw SQL full-text search
        # ==================================================================
        test_queries = ["ACID", "transaction", "index", "normalization", "foreign key"]
        self.stdout.write("\nCHECK 5: Raw SQL full-text search (bypassing Django ORM)")
        for q in test_queries:
            with connection.cursor() as cursor:
                cursor.execute("""
                    SELECT COUNT(*) FROM chunks
                    WHERE to_tsvector('english', chunk_text) @@
                          plainto_tsquery('english', %s);
                """, [q])
                count = cursor.fetchone()[0]
                s = self.style.SUCCESS(f"✓ {count}") if count > 0 else self.style.ERROR(f"✗ {count}")
                self.stdout.write(f"  \"{q}\" → {s} results")

        # ==================================================================
        # CHECK 6: Django ORM BM25SearchEngine
        # ==================================================================
        self.stdout.write("\nCHECK 6: BM25SearchEngine through Django ORM")
        from apps.retrieval.bm25_search import BM25SearchEngine
        engine = BM25SearchEngine()
        for q in test_queries:
            results = engine.search(q, top_k=5)
            count = len(results)
            s = self.style.SUCCESS(f"✓ {count}") if count > 0 else self.style.ERROR(f"✗ {count}")
            self.stdout.write(f"  \"{q}\" → {s} results")
            if results:
                self.stdout.write(f"    Top: [{results[0]['document_title']}] score={results[0]['bm25_score']}")

        # ==================================================================
        # SUMMARY
        # ==================================================================
        self.stdout.write(f"\n{'=' * 70}")
        self.stdout.write(self.style.SUCCESS("  DIAGNOSIS COMPLETE"))
        self.stdout.write(f"{'=' * 70}")

        if null_count > 0:
            self.stdout.write(self.style.WARNING(
                f"\n  ACTION NEEDED: Run 'python manage.py rebuild_search_vectors'\n"
                f"  to populate search_vector for {null_count} existing chunks."
            ))
        else:
            self.stdout.write(self.style.SUCCESS(
                "\n  All checks passed. BM25 search should be fully operational."
            ))
        self.stdout.write("")
