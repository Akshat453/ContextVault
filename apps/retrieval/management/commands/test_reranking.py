"""
Management Command: test_reranking

Visualizes the effect of cross-encoder reranking on hybrid search results.
Shows which chunks moved UP and which moved DOWN after reranking.

Usage:
    python manage.py test_reranking "How to rollback a deployment?"
    python manage.py test_reranking "kubectl CrashLoopBackOff"
"""

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Test the full retrieval pipeline with reranking and show rank changes'

    def add_arguments(self, parser):
        parser.add_argument('query', type=str, help='The search query to test')
        parser.add_argument(
            '--top-k', type=int, default=5,
            help='Number of final results (default: 5)',
        )

    def handle(self, *args, **options):
        query = options['query']
        top_k = options['top_k']

        self.stdout.write(self.style.SUCCESS('\n' + '=' * 70))
        self.stdout.write(self.style.SUCCESS('RERANKING PIPELINE TEST'))
        self.stdout.write(self.style.SUCCESS(f'Query: "{query}"'))
        self.stdout.write(self.style.SUCCESS('=' * 70))

        # =====================================================================
        # STAGE 1: Hybrid Search (recall)
        # =====================================================================
        self.stdout.write(self.style.HTTP_INFO(
            '\n🔍 STAGE 1: Hybrid Search (recall — top 20 candidates)'
        ))
        self.stdout.write('-' * 60)

        from apps.retrieval.hybrid_search import HybridSearchEngine
        hybrid = HybridSearchEngine()
        hybrid_results = hybrid.search(query, top_k=20)

        if not hybrid_results:
            self.stdout.write(self.style.ERROR('  No results found!'))
            return

        # Show all hybrid results (before reranking)
        for i, r in enumerate(hybrid_results):
            preview = r['chunk_text'][:70].replace('\n', ' ')
            self.stdout.write(
                f"  #{i+1:2d}  Hybrid: {r.get('hybrid_score', 0):.4f}  "
                f"| \"{preview}...\""
            )

        # =====================================================================
        # STAGE 2: Cross-Encoder Reranking (precision)
        # =====================================================================
        self.stdout.write(self.style.HTTP_INFO(
            f'\n🎯 STAGE 2: Cross-Encoder Reranking (precision — top {top_k})'
        ))
        self.stdout.write('-' * 60)

        from apps.retrieval.reranker import CrossEncoderReranker
        reranker = CrossEncoderReranker()
        reranked = reranker.rerank(query, hybrid_results, top_k=top_k)

        for r in reranked:
            preview = r['chunk_text'][:70].replace('\n', ' ')
            change = r.get('rank_change', 0)

            if change > 0:
                change_str = self.style.SUCCESS(f'↑{change}')
            elif change < 0:
                change_str = self.style.ERROR(f'↓{abs(change)}')
            else:
                change_str = ' ='

            self.stdout.write(
                f"  #{r['rank']}  Reranker: {r['reranker_score']:+.4f}  "
                f"(was #{r['original_rank']} {change_str})  "
                f"| \"{preview}...\""
            )

        # =====================================================================
        # STAGE 3: Confidence
        # =====================================================================
        confidence = reranker.compute_confidence(reranked)
        level = reranker.get_confidence_level(confidence)

        self.stdout.write(self.style.HTTP_INFO(
            f'\n📊 CONFIDENCE: {confidence:.2f} ({level.upper()})'
        ))
        top_score = reranked[0]['reranker_score'] if reranked else 0
        self.stdout.write(
            f"  Top reranker score: {top_score:.4f}"
        )
        if level == 'high':
            self.stdout.write('  → The top chunk strongly answers the query')
        elif level == 'medium':
            self.stdout.write('  → The top chunk is related but may not fully answer')
        else:
            self.stdout.write('  → The top chunk is a weak match — answer may be unreliable')

        # =====================================================================
        # COMPARISON: Before vs After
        # =====================================================================
        self.stdout.write(self.style.HTTP_INFO(
            '\n📋 BEFORE vs AFTER RERANKING'
        ))
        self.stdout.write('-' * 60)

        self.stdout.write(f'  {"Before (Hybrid)":30s} → {"After (Reranked)":30s}')
        self.stdout.write(f'  {"─" * 30}   {"─" * 30}')

        for r in reranked:
            before_preview = r['chunk_text'][:25].replace('\n', ' ')
            change = r.get('rank_change', 0)
            if change > 0:
                arrow = f'↑ moved UP {change} spots'
            elif change < 0:
                arrow = f'↓ moved DOWN {abs(change)} spots'
            else:
                arrow = '= stayed same'

            self.stdout.write(
                f'  #{r["original_rank"]:2d} "{before_preview}..."  '
                f'→ #{r["rank"]:2d}  {arrow}'
            )

        # Highlight biggest movers
        biggest_up = max(reranked, key=lambda x: x.get('rank_change', 0))
        biggest_down = min(reranked, key=lambda x: x.get('rank_change', 0))

        if biggest_up['rank_change'] > 0:
            self.stdout.write(self.style.SUCCESS(
                f'\n  🏆 Biggest jump: #{biggest_up["original_rank"]} → '
                f'#{biggest_up["rank"]} (moved up {biggest_up["rank_change"]} spots)'
            ))

        # =====================================================================
        # FULL PIPELINE TEST
        # =====================================================================
        self.stdout.write(self.style.HTTP_INFO(
            '\n🚀 FULL PIPELINE TEST (RetrievalPipeline.retrieve())'
        ))
        self.stdout.write('-' * 60)

        from apps.retrieval.retrieval_pipeline import RetrievalPipeline
        pipeline = RetrievalPipeline()
        result = pipeline.retrieve(query, top_k_final=top_k)

        self.stdout.write(f'  Query: "{result["query"]}"')
        self.stdout.write(f'  Candidates: {result["total_candidates"]}')
        self.stdout.write(f'  Final results: {result["total_results"]}')
        self.stdout.write(f'  Confidence: {result["confidence"]:.2f} ({result["confidence_level"]})')
        self.stdout.write(f'  Time: {result["retrieval_time_ms"]}ms')

        self.stdout.write(self.style.SUCCESS('\n' + '=' * 70))
        self.stdout.write(self.style.SUCCESS('RERANKING TEST COMPLETE'))
        self.stdout.write(self.style.SUCCESS('=' * 70 + '\n'))
