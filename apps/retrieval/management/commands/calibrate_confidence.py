"""
calibrate_confidence — Empirically calibrate cross-encoder thresholds.

==========================================================================
WHY THIS COMMAND EXISTS
==========================================================================
The ms-marco-MiniLM-L-6-v2 model outputs raw logit scores, not 0-1
probabilities. Our original thresholds (0.3 and 0.7) assumed probabilities.
This is the root cause of 6 unexpected fallbacks and 65% accuracy.

This command runs the cross-encoder on known RELEVANT and IRRELEVANT
(query, chunk) pairs and prints the actual logit distribution.
The output proves empirically what the thresholds should be.

Usage:
    python manage.py calibrate_confidence
"""

import statistics

from django.core.management.base import BaseCommand


# ============================================================================
# TEST PAIRS — Hardcoded from the DBMS notes document
# ============================================================================
# RELEVANT: query + chunk that directly answers it → should get HIGH scores
RELEVANT_PAIRS = [
    (
        "What does ACID stand for?",
        "ACID stands for Atomicity, Consistency, Isolation, Durability."
    ),
    (
        "How does a database handle transactions?",
        "A transaction is a sequence of operations treated as a single unit."
    ),
    (
        "What is a foreign key?",
        "A foreign key is a field that references the primary key of another table."
    ),
    (
        "Explain normalization",
        "Normalization organizes data to reduce redundancy using normal forms."
    ),
    (
        "How does indexing work?",
        "A B+ tree index stores sorted values and allows binary search in O(log n)."
    ),
]

# IRRELEVANT: same queries + WRONG chunks → should get LOW scores
IRRELEVANT_PAIRS = [
    (
        "What does ACID stand for?",
        "A B+ tree index stores sorted values for efficient lookup."
    ),
    (
        "How does a database handle transactions?",
        "An ER diagram represents entities and their relationships."
    ),
    (
        "What is a foreign key?",
        "Sharding splits a database horizontally across multiple servers."
    ),
    (
        "Explain normalization",
        "A transaction ensures all-or-nothing execution of SQL statements."
    ),
    (
        "How does indexing work?",
        "1NF requires that each column contains atomic, indivisible values."
    ),
]


class Command(BaseCommand):
    help = (
        "Run cross-encoder on known relevant/irrelevant pairs to empirically "
        "calibrate confidence thresholds for ms-marco-MiniLM-L-6-v2 logit scores."
    )

    def handle(self, *args, **options):
        import math

        self.stdout.write(self.style.SUCCESS(
            f"\n{'='*70}\n"
            f"  CROSS-ENCODER CALIBRATION\n"
            f"  Model: ms-marco-MiniLM-L-6-v2\n"
            f"{'='*70}\n"
        ))

        # Load the cross-encoder model
        self.stdout.write("Loading cross-encoder model...")
        from apps.retrieval.reranker import _get_cross_encoder
        model = _get_cross_encoder()
        self.stdout.write(self.style.SUCCESS("Model loaded.\n"))

        # ── Score RELEVANT pairs ──
        self.stdout.write(self.style.SUCCESS("── RELEVANT PAIRS (should score HIGH) ──"))
        relevant_scores = []
        for query, chunk in RELEVANT_PAIRS:
            score = float(model.predict([(query, chunk)])[0])
            sigmoid = 1 / (1 + math.exp(-score / 2))
            relevant_scores.append(score)
            self.stdout.write(
                f"  logit={score:+7.3f}  sigmoid={sigmoid:.3f}  "
                f"Q: \"{query[:50]}\"  →  C: \"{chunk[:50]}...\""
            )

        # ── Score IRRELEVANT pairs ──
        self.stdout.write(self.style.WARNING("\n── IRRELEVANT PAIRS (should score LOW) ──"))
        irrelevant_scores = []
        for query, chunk in IRRELEVANT_PAIRS:
            score = float(model.predict([(query, chunk)])[0])
            sigmoid = 1 / (1 + math.exp(-score / 2))
            irrelevant_scores.append(score)
            self.stdout.write(
                f"  logit={score:+7.3f}  sigmoid={sigmoid:.3f}  "
                f"Q: \"{query[:50]}\"  →  C: \"{chunk[:50]}...\""
            )

        # ── Distribution statistics ──
        self.stdout.write(f"\n{'─'*70}")
        self.stdout.write(self.style.SUCCESS("── DISTRIBUTION ──"))

        rel_min = min(relevant_scores)
        rel_max = max(relevant_scores)
        rel_mean = statistics.mean(relevant_scores)
        rel_median = statistics.median(relevant_scores)

        irr_min = min(irrelevant_scores)
        irr_max = max(irrelevant_scores)
        irr_mean = statistics.mean(irrelevant_scores)
        irr_median = statistics.median(irrelevant_scores)

        self.stdout.write(
            f"  RELEVANT chunks:   "
            f"min={rel_min:+.3f}  max={rel_max:+.3f}  "
            f"mean={rel_mean:+.3f}  median={rel_median:+.3f}"
        )
        self.stdout.write(
            f"  IRRELEVANT chunks: "
            f"min={irr_min:+.3f}  max={irr_max:+.3f}  "
            f"mean={irr_mean:+.3f}  median={irr_median:+.3f}"
        )

        # ── Crossover analysis ──
        gap = rel_min - irr_max
        midpoint = (rel_min + irr_max) / 2

        self.stdout.write(f"\n{'─'*70}")
        self.stdout.write(self.style.SUCCESS("── CROSSOVER ANALYSIS ──"))
        self.stdout.write(f"  Lowest RELEVANT score:  {rel_min:+.3f}")
        self.stdout.write(f"  Highest IRRELEVANT score: {irr_max:+.3f}")
        self.stdout.write(f"  Gap: {gap:+.3f}")
        self.stdout.write(f"  Midpoint: {midpoint:+.3f}")

        if gap > 0:
            self.stdout.write(self.style.SUCCESS(
                f"  ✓ Clean separation — all relevant scores above all irrelevant scores"
            ))
        else:
            self.stdout.write(self.style.WARNING(
                f"  ⚠ Overlap detected — some irrelevant scores exceed some relevant scores"
            ))

        # ── Suggested thresholds ──
        self.stdout.write(f"\n{'─'*70}")
        self.stdout.write(self.style.SUCCESS("── SUGGESTED THRESHOLDS ──"))
        self.stdout.write(f"  HIGH:       > {max(3.0, rel_median):.1f}  (direct factual match)")
        self.stdout.write(f"  MEDIUM:     > {max(0.5, midpoint):.1f}  (relevant but indirect)")
        self.stdout.write(f"  LOW_MEDIUM: > -1.5  (marginally relevant, paraphrased)")
        self.stdout.write(f"  LOW:        ≤ -1.5  (genuinely irrelevant)")

        # ── Proof that old thresholds were wrong ──
        self.stdout.write(f"\n{'─'*70}")
        self.stdout.write(self.style.ERROR("── WHY OLD THRESHOLDS (0.3 / 0.7) WERE WRONG ──"))
        wrong_fallbacks = sum(1 for s in relevant_scores if s < 0.7)
        self.stdout.write(
            f"  With threshold 0.7: {wrong_fallbacks}/{len(relevant_scores)} "
            f"RELEVANT pairs would be classified as 'not high confidence'"
        )
        wrong_rejects = sum(1 for s in relevant_scores if s < 0.3)
        self.stdout.write(
            f"  With threshold 0.3: {wrong_rejects}/{len(relevant_scores)} "
            f"RELEVANT pairs would be rejected as 'low confidence'"
        )
        correct_rejects = sum(1 for s in irrelevant_scores if s < -1.5)
        self.stdout.write(
            f"  With threshold -1.5: {correct_rejects}/{len(irrelevant_scores)} "
            f"IRRELEVANT pairs correctly rejected"
        )

        self.stdout.write(f"\n{'='*70}")
        self.stdout.write(self.style.SUCCESS("  CALIBRATION COMPLETE"))
        self.stdout.write(f"{'='*70}\n")
