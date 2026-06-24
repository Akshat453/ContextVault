"""
test_evaluation — Systematic RAG pipeline evaluation command.

Runs 30 test questions across 7 categories through the full
AnswerGenerator pipeline and produces a diagnostic report showing
exactly where failures occur (retrieval / reranking / LLM / citation).

Usage:
    python manage.py test_evaluation
    python manage.py test_evaluation --category 1       # run only category 1
    python manage.py test_evaluation --verbose           # show chunk details
"""

import time
import traceback

from django.core.management.base import BaseCommand


# ============================================================================
# TEST QUESTIONS — Organized by category
# ============================================================================
TEST_QUESTIONS = [
    # CATEGORY 1 — Exact keyword lookups
    {"q": "What is the CAP theorem?", "cat": 1, "label": "Exact Keyword"},
    {"q": "Define referential integrity.", "cat": 1, "label": "Exact Keyword"},
    {"q": "What is a clustered index?", "cat": 1, "label": "Exact Keyword"},
    {"q": "What does ACID stand for?", "cat": 1, "label": "Exact Keyword"},
    {"q": "What is a foreign key?", "cat": 1, "label": "Exact Keyword"},

    # CATEGORY 2 — Paraphrased questions
    {"q": "How does a database make sure money transfers never go wrong halfway?", "cat": 2, "label": "Paraphrased"},
    {"q": "Why would Flipkart store login sessions differently than payment records?", "cat": 2, "label": "Paraphrased"},
    {"q": "What happens if two teachers try to grade the same paper at the same time?", "cat": 2, "label": "Paraphrased"},
    {"q": "How can a college update its database hardware without breaking existing queries?", "cat": 2, "label": "Paraphrased"},
    {"q": "How would you hide a student's bank account number from a helpdesk worker?", "cat": 2, "label": "Paraphrased"},

    # CATEGORY 3 — Multi-hop questions
    {"q": "What is the relationship between normalization and denormalization, and when would you choose one over the other?", "cat": 3, "label": "Multi-hop"},
    {"q": "How do isolation levels relate to dirty read, non-repeatable read, and phantom read problems?", "cat": 3, "label": "Multi-hop"},
    {"q": "How does indexing relate to the B+-tree structure and why does it speed up range queries?", "cat": 3, "label": "Multi-hop"},
    {"q": "How do super keys, candidate keys, and primary keys relate to each other?", "cat": 3, "label": "Multi-hop"},

    # CATEGORY 4 — Comparison questions
    {"q": "Compare 2NF and 3NF — what's the key difference?", "cat": 4, "label": "Comparison"},
    {"q": "Compare static data masking and dynamic data masking.", "cat": 4, "label": "Comparison"},
    {"q": "Compare vertical scaling and horizontal scaling with examples.", "cat": 4, "label": "Comparison"},
    {"q": "Compare a B-tree and a B+-tree.", "cat": 4, "label": "Comparison"},

    # CATEGORY 5 — Out-of-scope (SHOULD trigger fallback)
    {"q": "How do I create a React component for a login form?", "cat": 5, "label": "Out-of-scope"},
    {"q": "What is the syntax for Python list comprehensions?", "cat": 5, "label": "Out-of-scope"},
    {"q": "What is the capital of France?", "cat": 5, "label": "Out-of-scope"},
    {"q": "Explain the difference between TCP and UDP.", "cat": 5, "label": "Out-of-scope"},

    # CATEGORY 6 — Vague/ambiguous
    {"q": "database stuff about keys", "cat": 6, "label": "Vague"},
    {"q": "how to make queries fast", "cat": 6, "label": "Vague"},
    {"q": "tell me about locking", "cat": 6, "label": "Vague"},
    {"q": "explain transactions", "cat": 6, "label": "Vague"},

    # CATEGORY 7 — "Why" questions
    {"q": "Why is BCNF considered stronger than 3NF?", "cat": 7, "label": "Why"},
    {"q": "Why does denormalization improve read performance but hurt write performance?", "cat": 7, "label": "Why"},
    {"q": "Why would a company choose optimistic concurrency control over locking?", "cat": 7, "label": "Why"},
]


def classify_result(result):
    """
    Classify a pipeline result into one of four categories:
      - SUCCESS:  real answer, not fallback, no error
      - FALLBACK: is_fallback=True or confidence_level='low'
      - EMPTY:    answer is blank / missing
      - ERROR:    an error field or exception occurred
    """
    if result.get('error'):
        return 'ERROR'
    answer = (result.get('answer') or '').strip()
    if not answer:
        return 'EMPTY'
    if result.get('is_fallback'):
        return 'FALLBACK'
    return 'SUCCESS'


class Command(BaseCommand):
    help = "Run 30 test questions through the full RAG pipeline and produce a diagnostic report."

    def add_arguments(self, parser):
        parser.add_argument(
            '--category', type=int, default=0,
            help='Run only questions from a specific category (1-7). 0 = all.',
        )
        parser.add_argument(
            '--verbose', action='store_true',
            help='Print detailed chunk info for every question.',
        )

    def handle(self, *args, **options):
        target_cat = options['category']
        verbose = options['verbose']

        # Filter questions by category if requested
        questions = TEST_QUESTIONS
        if target_cat:
            questions = [q for q in questions if q['cat'] == target_cat]
            if not questions:
                self.stderr.write(f"No questions found for category {target_cat}.")
                return

        self.stdout.write(self.style.SUCCESS(
            f"\n{'='*80}\n"
            f"  RAG PIPELINE EVALUATION — {len(questions)} questions\n"
            f"{'='*80}\n"
        ))

        # Initialize the pipeline ONCE (expensive model loading)
        self.stdout.write("Initializing AnswerGenerator (loading models)...")
        init_start = time.time()

        from apps.chat.answer_generator import AnswerGenerator
        generator = AnswerGenerator()

        # Also get direct access to retrieval internals for debugging
        retrieval_pipeline = generator.retrieval

        init_ms = int((time.time() - init_start) * 1000)
        self.stdout.write(f"Models loaded in {init_ms}ms\n")

        # ---- Run all questions ----
        results = []

        for i, q_info in enumerate(questions, start=1):
            query = q_info['q']
            cat = q_info['cat']
            label = q_info['label']

            self.stdout.write(f"\n{'─'*70}")
            self.stdout.write(
                f"[{i}/{len(questions)}]  Cat {cat} ({label})")
            self.stdout.write(f"  Q: {query}")

            record = {
                'index': i,
                'query': query,
                'category': cat,
                'label': label,
                'status': None,
                'answer_preview': '',
                'confidence': 0.0,
                'confidence_level': '',
                'is_fallback': False,
                'chunks_used': 0,
                'top_chunk_title': '',
                'top_chunk_preview': '',
                'top_reranker_score': 0.0,
                'response_time_ms': 0,
                'error': None,
                'traceback': None,
                # Debugging internals
                'hybrid_count': 0,
                'reranked_count': 0,
                'failure_stage': None,
            }

            try:
                # ---- Step A: Run retrieval separately for diagnostics ----
                retrieval_start = time.time()
                try:
                    retrieval_result = retrieval_pipeline.retrieve(query=query, top_k_final=5)
                    hybrid_count = retrieval_result.get('total_candidates', 0)
                    reranked_chunks = retrieval_result.get('top_chunks', [])
                    reranked_count = len(reranked_chunks)
                    retrieval_ms = int((time.time() - retrieval_start) * 1000)

                    record['hybrid_count'] = hybrid_count
                    record['reranked_count'] = reranked_count

                    if hybrid_count == 0:
                        record['failure_stage'] = 'HYBRID_SEARCH (0 candidates returned)'
                    elif reranked_count == 0:
                        record['failure_stage'] = 'RERANKER (all candidates discarded)'

                except Exception as e:
                    record['failure_stage'] = f'RETRIEVAL_CRASH: {e}'
                    record['traceback'] = traceback.format_exc()

                # ---- Step B: Run the full pipeline ----
                full_start = time.time()
                result = generator.answer(query=query)
                full_ms = int((time.time() - full_start) * 1000)

                record['status'] = classify_result(result)
                record['confidence'] = result.get('confidence', 0.0)
                record['confidence_level'] = result.get('confidence_level', '')
                record['is_fallback'] = result.get('is_fallback', False)
                record['chunks_used'] = result.get('chunks_used', 0)
                record['response_time_ms'] = result.get('total_time_ms', full_ms)
                record['error'] = result.get('error')
                record['top_reranker_score'] = result.get('top_reranker_score', 0.0)

                # Answer preview (first 120 chars)
                answer = (result.get('answer') or '').strip()
                record['answer_preview'] = answer[:120] + ('…' if len(answer) > 120 else '')

                # Top chunk info
                chunks = result.get('chunks', [])
                if chunks:
                    top = chunks[0]
                    record['top_chunk_title'] = top.get('document_title', 'N/A')
                    text = (top.get('chunk_text', '') or '')[:100].replace('\n', ' ')
                    record['top_chunk_preview'] = text

                # Determine failure stage if status is EMPTY or ERROR
                if record['status'] == 'EMPTY' and not record['failure_stage']:
                    if record['hybrid_count'] == 0:
                        record['failure_stage'] = 'HYBRID_SEARCH (0 candidates)'
                    elif record['reranked_count'] == 0:
                        record['failure_stage'] = 'RERANKER (all discarded)'
                    elif result.get('error'):
                        record['failure_stage'] = f'LLM_CALL: {result["error"]}'
                    else:
                        record['failure_stage'] = 'UNKNOWN (answer generated but empty)'

                if record['status'] == 'ERROR' and not record['failure_stage']:
                    record['failure_stage'] = f'PIPELINE_ERROR: {result.get("error", "unknown")}'

            except Exception as e:
                record['status'] = 'ERROR'
                record['error'] = str(e)
                record['traceback'] = traceback.format_exc()
                record['failure_stage'] = f'UNHANDLED_EXCEPTION: {e}'

            results.append(record)

            # ---- Print per-question summary ----
            status_colors = {
                'SUCCESS': self.style.SUCCESS,
                'FALLBACK': self.style.WARNING,
                'EMPTY': self.style.ERROR,
                'ERROR': self.style.ERROR,
            }
            color_fn = status_colors.get(record['status'], self.style.NOTICE)
            self.stdout.write(f"  Status: {color_fn(record['status'])}")
            self.stdout.write(
                f"  Confidence: {record['confidence']:.3f} ({record['confidence_level']})  |  "
                f"Hybrid: {record['hybrid_count']}  |  Reranked: {record['reranked_count']}  |  "
                f"Time: {record['response_time_ms']}ms"
            )

            if record['answer_preview']:
                self.stdout.write(f"  Answer: {record['answer_preview']}")

            if verbose and record['top_chunk_title']:
                self.stdout.write(f"  Top Chunk: [{record['top_chunk_title']}] {record['top_chunk_preview']}")

            if record['failure_stage']:
                self.stdout.write(self.style.ERROR(f"  ⚠ Failure Stage: {record['failure_stage']}"))

        # ================================================================
        # SUMMARY TABLE
        # ================================================================
        self.stdout.write(f"\n\n{'='*80}")
        self.stdout.write(self.style.SUCCESS("  EVALUATION SUMMARY"))
        self.stdout.write(f"{'='*80}\n")

        total = len(results)
        success_count = sum(1 for r in results if r['status'] == 'SUCCESS')
        fallback_count = sum(1 for r in results if r['status'] == 'FALLBACK')
        empty_count = sum(1 for r in results if r['status'] == 'EMPTY')
        error_count = sum(1 for r in results if r['status'] == 'ERROR')

        confidences = [r['confidence'] for r in results if r['confidence'] > 0]
        avg_confidence = sum(confidences) / len(confidences) if confidences else 0.0

        times = [r['response_time_ms'] for r in results if r['response_time_ms'] > 0]
        avg_time = sum(times) / len(times) if times else 0.0

        self.stdout.write(f"  Total questions tested:    {total}")
        self.stdout.write(self.style.SUCCESS(f"  ✓ Successful answers:      {success_count} ({success_count*100//total}%)"))
        self.stdout.write(self.style.WARNING(f"  ⚠ Low-confidence fallback: {fallback_count} ({fallback_count*100//total}%)"))
        self.stdout.write(self.style.ERROR(f"  ✗ Empty / no output:       {empty_count} ({empty_count*100//total}%)"))
        self.stdout.write(self.style.ERROR(f"  💥 Exceptions / errors:     {error_count} ({error_count*100//total}%)"))
        self.stdout.write(f"  Avg confidence score:      {avg_confidence:.4f}")
        self.stdout.write(f"  Avg response time:         {avg_time:.0f}ms")

        # ---- Per-category breakdown ----
        self.stdout.write(f"\n{'─'*80}")
        self.stdout.write("  PER-CATEGORY BREAKDOWN")
        self.stdout.write(f"{'─'*80}")
        self.stdout.write(f"  {'Cat':<5} {'Label':<16} {'Total':<7} {'✓':<5} {'⚠':<5} {'✗':<5} {'💥':<5} {'Avg Conf':<10}")

        categories = sorted(set(r['category'] for r in results))
        for cat in categories:
            cat_results = [r for r in results if r['category'] == cat]
            cat_label = cat_results[0]['label']
            cat_total = len(cat_results)
            cat_success = sum(1 for r in cat_results if r['status'] == 'SUCCESS')
            cat_fallback = sum(1 for r in cat_results if r['status'] == 'FALLBACK')
            cat_empty = sum(1 for r in cat_results if r['status'] == 'EMPTY')
            cat_error = sum(1 for r in cat_results if r['status'] == 'ERROR')
            cat_confs = [r['confidence'] for r in cat_results if r['confidence'] > 0]
            cat_avg = sum(cat_confs) / len(cat_confs) if cat_confs else 0.0
            self.stdout.write(
                f"  {cat:<5} {cat_label:<16} {cat_total:<7} {cat_success:<5} "
                f"{cat_fallback:<5} {cat_empty:<5} {cat_error:<5} {cat_avg:<10.4f}"
            )

        # ================================================================
        # FAILURE DIAGNOSTICS
        # ================================================================
        failures = [r for r in results if r['status'] in ('EMPTY', 'ERROR')]
        if failures:
            self.stdout.write(f"\n\n{'='*80}")
            self.stdout.write(self.style.ERROR("  FAILURE DIAGNOSTICS"))
            self.stdout.write(f"{'='*80}\n")

            for r in failures:
                self.stdout.write(f"\n{'─'*70}")
                self.stdout.write(self.style.ERROR(
                    f"  [{r['index']}] Cat {r['category']} ({r['label']}) — {r['status']}"
                ))
                self.stdout.write(f"  Q: {r['query']}")
                self.stdout.write(f"  Failure Stage: {r['failure_stage'] or 'UNKNOWN'}")
                self.stdout.write(f"  Hybrid Results: {r['hybrid_count']}")
                self.stdout.write(f"  Reranked Results: {r['reranked_count']}")
                self.stdout.write(f"  Confidence: {r['confidence']:.4f} ({r['confidence_level']})")

                if r['error']:
                    self.stdout.write(self.style.ERROR(f"  Error: {r['error']}"))

                if r['traceback']:
                    self.stdout.write(self.style.ERROR("  Full Traceback:"))
                    for line in r['traceback'].split('\n'):
                        self.stdout.write(f"    {line}")

        # Also show fallbacks for review
        fallbacks = [r for r in results if r['status'] == 'FALLBACK']
        if fallbacks:
            self.stdout.write(f"\n\n{'='*80}")
            self.stdout.write(self.style.WARNING("  FALLBACK RESPONSES (Low Confidence)"))
            self.stdout.write(f"{'='*80}\n")

            for r in fallbacks:
                expected = '✓ EXPECTED' if r['category'] == 5 else '? UNEXPECTED'
                style_fn = self.style.SUCCESS if r['category'] == 5 else self.style.WARNING
                self.stdout.write(
                    f"  [{r['index']}] Cat {r['category']} ({r['label']}) — "
                    f"conf={r['confidence']:.3f}  "
                    f"hybrid={r['hybrid_count']}  reranked={r['reranked_count']}  "
                    f"{style_fn(expected)}"
                )
                self.stdout.write(f"       Q: {r['query']}")

        self.stdout.write(f"\n{'='*80}")
        self.stdout.write(self.style.SUCCESS("  EVALUATION COMPLETE"))
        self.stdout.write(f"{'='*80}\n")
