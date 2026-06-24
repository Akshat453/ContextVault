"""
Management Command: test_search

Runs all three search engines on a query and compares results side by side.

Usage:
    python manage.py test_search "How to rollback a deployment?"
    python manage.py test_search "kubectl CrashLoopBackOff"
    python manage.py test_search "postmortem incident response"
"""

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Test semantic, BM25, and hybrid search engines with a query'

    def add_arguments(self, parser):
        parser.add_argument(
            'query',
            type=str,
            help='The search query to test',
        )
        parser.add_argument(
            '--top-k',
            type=int,
            default=5,
            help='Number of results to show per engine (default: 5)',
        )

    def handle(self, *args, **options):
        query = options['query']
        top_k = options['top_k']

        self.stdout.write(self.style.SUCCESS('\n' + '=' * 70))
        self.stdout.write(self.style.SUCCESS(f'SEARCH ENGINE COMPARISON TEST'))
        self.stdout.write(self.style.SUCCESS(f'Query: "{query}"'))
        self.stdout.write(self.style.SUCCESS('=' * 70))

        # =====================================================================
        # 1. SEMANTIC SEARCH
        # =====================================================================
        self.stdout.write(self.style.HTTP_INFO(
            '\n📐 SEMANTIC SEARCH (vector similarity via Qdrant)'
        ))
        self.stdout.write('-' * 50)

        from apps.retrieval.semantic_search import SemanticSearchEngine
        semantic = SemanticSearchEngine()
        semantic_results = semantic.search(query, top_k=top_k)

        if not semantic_results:
            self.stdout.write('  (no results)')
        for i, r in enumerate(semantic_results):
            preview = r['chunk_text'][:90].replace('\n', ' ')
            self.stdout.write(
                f"  {i+1}. Score: {r['semantic_score']:.4f} "
                f"| {r['document_title']}"
            )
            self.stdout.write(f"     \"{preview}...\"")

        # =====================================================================
        # 2. BM25 SEARCH
        # =====================================================================
        self.stdout.write(self.style.HTTP_INFO(
            '\n🔤 BM25 SEARCH (keyword matching via PostgreSQL)'
        ))
        self.stdout.write('-' * 50)

        from apps.retrieval.bm25_search import BM25SearchEngine
        bm25 = BM25SearchEngine()
        bm25_results = bm25.search(query, top_k=top_k)

        if not bm25_results:
            self.stdout.write('  (no results)')
        for i, r in enumerate(bm25_results):
            preview = r['chunk_text'][:90].replace('\n', ' ')
            self.stdout.write(
                f"  {i+1}. Score: {r['bm25_score']:.4f} "
                f"| {r['document_title']}"
            )
            self.stdout.write(f"     \"{preview}...\"")

        # =====================================================================
        # 3. HYBRID SEARCH
        # =====================================================================
        self.stdout.write(self.style.HTTP_INFO(
            '\n🔀 HYBRID SEARCH (0.6 semantic + 0.4 BM25, normalized)'
        ))
        self.stdout.write('-' * 50)

        from apps.retrieval.hybrid_search import HybridSearchEngine
        hybrid = HybridSearchEngine()
        hybrid_results = hybrid.search(query, top_k=top_k)

        if not hybrid_results:
            self.stdout.write('  (no results)')
        for i, r in enumerate(hybrid_results):
            preview = r['chunk_text'][:90].replace('\n', ' ')
            self.stdout.write(
                f"  {i+1}. Hybrid: {r['hybrid_score']:.4f} "
                f"(sem={r.get('semantic_score_norm', 0):.2f}, "
                f"bm25={r.get('bm25_score_norm', 0):.2f}) "
                f"| {r['document_title']}"
            )
            self.stdout.write(f"     \"{preview}...\"")

        # =====================================================================
        # 4. COMPARISON ANALYSIS
        # =====================================================================
        self.stdout.write(self.style.HTTP_INFO(
            '\n📊 COMPARISON ANALYSIS'
        ))
        self.stdout.write('-' * 50)

        sem_ids = [r['qdrant_point_id'] for r in semantic_results]
        bm25_ids = [r['qdrant_point_id'] for r in bm25_results]
        hybrid_ids = [r['qdrant_point_id'] for r in hybrid_results]

        sem_set = set(sem_ids)
        bm25_set = set(bm25_ids)

        overlap = sem_set & bm25_set
        sem_only = sem_set - bm25_set
        bm25_only = bm25_set - sem_set

        self.stdout.write(f"  Semantic results: {len(semantic_results)}")
        self.stdout.write(f"  BM25 results:     {len(bm25_results)}")
        self.stdout.write(f"  Hybrid results:   {len(hybrid_results)}")
        self.stdout.write(f"  Overlap:          {len(overlap)} chunks in both")
        self.stdout.write(f"  Semantic-only:    {len(sem_only)} unique to semantic")
        self.stdout.write(f"  BM25-only:        {len(bm25_only)} unique to BM25")

        if hybrid_results:
            top = hybrid_results[0]
            in_sem = top['qdrant_point_id'] in sem_set
            in_bm25 = top['qdrant_point_id'] in bm25_set
            self.stdout.write(
                f"\n  Top hybrid result was found by: "
                f"{'semantic ✅' if in_sem else 'semantic ❌'} | "
                f"{'BM25 ✅' if in_bm25 else 'BM25 ❌'}"
            )

        self.stdout.write(self.style.SUCCESS('\n' + '=' * 70))
        self.stdout.write(self.style.SUCCESS('SEARCH TEST COMPLETE'))
        self.stdout.write(self.style.SUCCESS('=' * 70 + '\n'))
