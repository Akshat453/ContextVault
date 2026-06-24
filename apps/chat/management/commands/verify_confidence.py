"""
verify_confidence — Run the 29-question test set with the two-signal architecture.

Produces a report showing:
  - SIGNAL 1: How many questions correctly proceeded / were rejected
  - SIGNAL 2: Faithfulness score distribution across answered questions
  - OVERALL: Before vs after accuracy comparison

Usage:
    python manage.py verify_confidence
    python manage.py verify_confidence --verbose
"""

import time
import traceback

from django.core.management.base import BaseCommand


# ============================================================================
# 29-QUESTION TEST SET (same as test_evaluation.py)
# ============================================================================
TEST_QUESTIONS = [
    # CATEGORY 1 — Exact keyword lookups
    {"q": "What is the CAP theorem?", "cat": 1, "label": "Exact Keyword", "should_fallback": False},
    {"q": "Define referential integrity.", "cat": 1, "label": "Exact Keyword", "should_fallback": False},
    {"q": "What is a clustered index?", "cat": 1, "label": "Exact Keyword", "should_fallback": False},
    {"q": "What does ACID stand for?", "cat": 1, "label": "Exact Keyword", "should_fallback": False},
    {"q": "What is a foreign key?", "cat": 1, "label": "Exact Keyword", "should_fallback": False},

    # CATEGORY 2 — Paraphrased questions
    {"q": "How does a database make sure money transfers never go wrong halfway?", "cat": 2, "label": "Paraphrased", "should_fallback": False},
    {"q": "Why would Flipkart store login sessions differently than payment records?", "cat": 2, "label": "Paraphrased", "should_fallback": False},
    {"q": "What happens if two teachers try to grade the same paper at the same time?", "cat": 2, "label": "Paraphrased", "should_fallback": False},
    {"q": "How can a college update its database hardware without breaking existing queries?", "cat": 2, "label": "Paraphrased", "should_fallback": False},
    {"q": "How would you hide a student's bank account number from a helpdesk worker?", "cat": 2, "label": "Paraphrased", "should_fallback": False},

    # CATEGORY 3 — Multi-hop questions
    {"q": "What is the relationship between normalization and denormalization, and when would you choose one over the other?", "cat": 3, "label": "Multi-hop", "should_fallback": False},
    {"q": "How do isolation levels relate to dirty read, non-repeatable read, and phantom read problems?", "cat": 3, "label": "Multi-hop", "should_fallback": False},
    {"q": "How does indexing relate to the B+-tree structure and why does it speed up range queries?", "cat": 3, "label": "Multi-hop", "should_fallback": False},
    {"q": "How do super keys, candidate keys, and primary keys relate to each other?", "cat": 3, "label": "Multi-hop", "should_fallback": False},

    # CATEGORY 4 — Comparison questions
    {"q": "Compare 2NF and 3NF — what's the key difference?", "cat": 4, "label": "Comparison", "should_fallback": False},
    {"q": "Compare static data masking and dynamic data masking.", "cat": 4, "label": "Comparison", "should_fallback": False},
    {"q": "Compare vertical scaling and horizontal scaling with examples.", "cat": 4, "label": "Comparison", "should_fallback": False},
    {"q": "Compare a B-tree and a B+-tree.", "cat": 4, "label": "Comparison", "should_fallback": False},

    # CATEGORY 5 — Out-of-scope (SHOULD trigger fallback)
    {"q": "How do I create a React component for a login form?", "cat": 5, "label": "Out-of-scope", "should_fallback": True},
    {"q": "What is the syntax for Python list comprehensions?", "cat": 5, "label": "Out-of-scope", "should_fallback": True},
    {"q": "What is the capital of France?", "cat": 5, "label": "Out-of-scope", "should_fallback": True},
    {"q": "Explain the difference between TCP and UDP.", "cat": 5, "label": "Out-of-scope", "should_fallback": True},

    # CATEGORY 6 — Vague/ambiguous
    {"q": "database stuff about keys", "cat": 6, "label": "Vague", "should_fallback": False},
    {"q": "how to make queries fast", "cat": 6, "label": "Vague", "should_fallback": False},
    {"q": "tell me about locking", "cat": 6, "label": "Vague", "should_fallback": False},
    {"q": "explain transactions", "cat": 6, "label": "Vague", "should_fallback": False},

    # CATEGORY 7 — "Why" questions
    {"q": "Why is BCNF considered stronger than 3NF?", "cat": 7, "label": "Why", "should_fallback": False},
    {"q": "Why does denormalization improve read performance but hurt write performance?", "cat": 7, "label": "Why", "should_fallback": False},
    {"q": "Why would a company choose optimistic concurrency control over locking?", "cat": 7, "label": "Why", "should_fallback": False},
]


class Command(BaseCommand):
    help = "Verify the two-signal confidence architecture on the 29-question test set."

    def add_arguments(self, parser):
        parser.add_argument('--verbose', action='store_true', help='Show detailed output per question')

    def handle(self, *args, **options):
        verbose = options['verbose']

        self.stdout.write(self.style.SUCCESS(
            f"\n{'='*80}\n"
            f"  TWO-SIGNAL VERIFICATION — {len(TEST_QUESTIONS)} questions\n"
            f"{'='*80}\n"
        ))

        # Initialize pipeline
        self.stdout.write("Loading AnswerGenerator (models initializing)...")
        init_start = time.time()
        from apps.chat.answer_generator import AnswerGenerator
        generator = AnswerGenerator()
        init_ms = int((time.time() - init_start) * 1000)
        self.stdout.write(f"Ready in {init_ms}ms\n")

        # Run all questions
        results = []
        for i, q_info in enumerate(TEST_QUESTIONS, start=1):
            query = q_info['q']
            should_fallback = q_info['should_fallback']

            self.stdout.write(f"\n{'─'*70}")
            self.stdout.write(f"[{i}/{len(TEST_QUESTIONS)}] Cat {q_info['cat']} ({q_info['label']})")
            self.stdout.write(f"  Q: {query}")

            try:
                result = generator.answer(query=query)
                record = {
                    'index': i,
                    'query': query,
                    'category': q_info['cat'],
                    'label': q_info['label'],
                    'should_fallback': should_fallback,
                    'is_fallback': result.get('is_fallback', False),
                    'retrieval_confidence': result.get('retrieval_confidence', 0.0),
                    'retrieval_level': result.get('retrieval_level', 'low'),
                    'retrieval_raw_logit': result.get('retrieval_raw_logit', 0.0),
                    'faithfulness_score': result.get('faithfulness_score', 0.0),
                    'faithfulness_level': result.get('faithfulness_level', 'low'),
                    'faithfulness_flag': result.get('faithfulness_flag', False),
                    'warning_phrases': result.get('warning_phrases', []),
                    'overall_reliability': result.get('overall_reliability', 0.0),
                    'overall_level': result.get('overall_level', 'low'),
                    'answer_preview': (result.get('answer', '') or '')[:120],
                    'response_time_ms': result.get('total_time_ms', 0),
                    'error': result.get('error'),
                    'status': 'FALLBACK' if result.get('is_fallback') else ('ERROR' if result.get('error') else 'SUCCESS'),
                }

            except Exception as e:
                record = {
                    'index': i, 'query': query, 'category': q_info['cat'],
                    'label': q_info['label'], 'should_fallback': should_fallback,
                    'is_fallback': False, 'retrieval_confidence': 0.0,
                    'retrieval_level': 'low', 'retrieval_raw_logit': 0.0,
                    'faithfulness_score': 0.0, 'faithfulness_level': 'low',
                    'faithfulness_flag': False, 'warning_phrases': [],
                    'overall_reliability': 0.0, 'overall_level': 'low',
                    'answer_preview': '', 'response_time_ms': 0,
                    'error': str(e), 'status': 'ERROR',
                }

            results.append(record)

            # Print per-question summary
            status_fn = {
                'SUCCESS': self.style.SUCCESS,
                'FALLBACK': self.style.WARNING,
                'ERROR': self.style.ERROR,
            }.get(record['status'], self.style.NOTICE)

            self.stdout.write(f"  {status_fn(record['status'])}")
            self.stdout.write(
                f"  Retrieval: {record['retrieval_confidence']:.3f} ({record['retrieval_level']}) "
                f"logit={record['retrieval_raw_logit']:+.2f}"
            )
            if not record['is_fallback']:
                self.stdout.write(
                    f"  Faithfulness: {record['faithfulness_score']:.3f} ({record['faithfulness_level']}) "
                    f"flag={record['faithfulness_flag']}"
                )
                self.stdout.write(
                    f"  Overall: {record['overall_reliability']:.3f} ({record['overall_level']})"
                )
            if verbose and record['answer_preview']:
                self.stdout.write(f"  Answer: {record['answer_preview']}…")

        # ================================================================
        # SIGNAL 1 SUMMARY — RETRIEVAL CONFIDENCE
        # ================================================================
        self.stdout.write(f"\n\n{'='*80}")
        self.stdout.write(self.style.SUCCESS("  SIGNAL 1 — RETRIEVAL CONFIDENCE"))
        self.stdout.write(f"{'='*80}\n")

        non_fallback_expected = [r for r in results if not r['should_fallback']]
        fallback_expected = [r for r in results if r['should_fallback']]

        correct_proceed = sum(1 for r in non_fallback_expected if not r['is_fallback'] and r['status'] != 'ERROR')
        wrong_fallback = [r for r in non_fallback_expected if r['is_fallback']]
        correct_fallback = sum(1 for r in fallback_expected if r['is_fallback'])
        wrong_proceed = [r for r in fallback_expected if not r['is_fallback']]

        self.stdout.write(
            f"  Questions that correctly proceeded to LLM:      "
            f"{self.style.SUCCESS(f'{correct_proceed}/{len(non_fallback_expected)}')}"
        )
        self.stdout.write(
            f"  Questions that correctly triggered fallback:     "
            f"{self.style.SUCCESS(f'{correct_fallback}/{len(fallback_expected)}')}"
        )
        self.stdout.write(
            f"  Questions that WRONGLY triggered fallback (bug): "
            f"{self.style.ERROR(f'{len(wrong_fallback)}/{len(non_fallback_expected)}')}"
        )

        if wrong_fallback:
            self.stdout.write(self.style.ERROR("\n  Wrong fallbacks:"))
            for r in wrong_fallback:
                self.stdout.write(
                    f"    [{r['index']}] logit={r['retrieval_raw_logit']:+.2f} "
                    f"level={r['retrieval_level']} → Q: {r['query'][:60]}"
                )

        if wrong_proceed:
            self.stdout.write(self.style.WARNING("\n  Should have been fallback but wasn't:"))
            for r in wrong_proceed:
                self.stdout.write(
                    f"    [{r['index']}] logit={r['retrieval_raw_logit']:+.2f} "
                    f"level={r['retrieval_level']} → Q: {r['query'][:60]}"
                )

        # ================================================================
        # SIGNAL 2 SUMMARY — FAITHFULNESS
        # ================================================================
        self.stdout.write(f"\n\n{'='*80}")
        self.stdout.write(self.style.SUCCESS("  SIGNAL 2 — FAITHFULNESS SCORE"))
        self.stdout.write(f"{'='*80}\n")

        answered = [r for r in results if r['status'] == 'SUCCESS']
        if answered:
            faith_high = sum(1 for r in answered if r['faithfulness_level'] == 'high')
            faith_medium = sum(1 for r in answered if r['faithfulness_level'] == 'medium')
            faith_low = sum(1 for r in answered if r['faithfulness_level'] == 'low')
            faith_flagged = [r for r in answered if r['faithfulness_flag']]

            self.stdout.write(f"  Answered questions: {len(answered)}")
            self.stdout.write(f"  Faithfulness HIGH:   {faith_high}")
            self.stdout.write(f"  Faithfulness MEDIUM: {faith_medium}")
            self.stdout.write(f"  Faithfulness LOW:    {faith_low}")
            self.stdout.write(f"  Flagged (disclaimer shown): {len(faith_flagged)}")

            if faith_flagged:
                self.stdout.write(self.style.WARNING("\n  Flagged questions:"))
                for r in faith_flagged:
                    self.stdout.write(
                        f"    [{r['index']}] faith={r['faithfulness_score']:.3f} "
                        f"phrases={r['warning_phrases']} → Q: {r['query'][:60]}"
                    )
        else:
            self.stdout.write(self.style.WARNING("  No questions were answered (all fallback/error)"))

        # ================================================================
        # OVERALL SUMMARY
        # ================================================================
        self.stdout.write(f"\n\n{'='*80}")
        self.stdout.write(self.style.SUCCESS("  OVERALL RESULTS"))
        self.stdout.write(f"{'='*80}\n")

        total = len(results)
        success = sum(1 for r in results if r['status'] == 'SUCCESS')
        fallback = sum(1 for r in results if r['status'] == 'FALLBACK')
        errors = sum(1 for r in results if r['status'] == 'ERROR')

        self.stdout.write(f"  Total questions:            {total}")
        self.stdout.write(self.style.SUCCESS(f"  ✓ Successful answers:       {success} ({success*100//total}%)"))
        self.stdout.write(self.style.WARNING(f"  ⚠ Fallbacks:                {fallback}"))
        self.stdout.write(self.style.ERROR(f"  ✗ Errors:                   {errors}"))

        self.stdout.write(f"\n  Before fix — accuracy:      65% (19/29)")
        self.stdout.write(f"  After fix  — accuracy:      {success*100//total}% ({success}/{total})")

        faith_warn_count = sum(1 for r in results if r['faithfulness_flag'] and r['status'] == 'SUCCESS')
        self.stdout.write(f"  Faithfulness warnings shown: {faith_warn_count} answers")

        self.stdout.write(f"\n{'='*80}")
        self.stdout.write(self.style.SUCCESS("  VERIFICATION COMPLETE"))
        self.stdout.write(f"{'='*80}\n")
