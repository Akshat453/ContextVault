"""
CrossEncoderReranker — Precision reranking using a cross-encoder model.

==========================================================================
BI-ENCODER vs CROSS-ENCODER (THE KEY DIFFERENCE)
==========================================================================

  BI-ENCODER (used in semantic search — Step 6):
    Think of it like comparing two FINGERPRINTS separately.
    - You scan fingerprint A → get a pattern (embedding)
    - You scan fingerprint B → get a pattern (embedding)
    - You compare the two patterns (cosine similarity)
    - Fast because you can precompute fingerprint B for all documents
    - But you never see both fingerprints SIDE BY SIDE

    Under the hood:
      query  → [Encoder] → vector_q (384 floats)
      chunk  → [Encoder] → vector_c (384 floats)
      score = cosine(vector_q, vector_c)

    Speed: ~2,500 pairs/second (because vectors are precomputed)
    Accuracy: Good but misses nuanced interactions between query and chunk

  CROSS-ENCODER (this file):
    Think of it like reading two DOCUMENTS SIDE BY SIDE.
    - You read the query AND the chunk text TOGETHER
    - The model sees how every word in the query relates to every word
      in the chunk (full attention across both texts)
    - Much more accurate because it understands the interaction
    - Slow because it can't precompute anything — each pair is unique

    Under the hood:
      "[CLS] query [SEP] chunk [SEP]" → [Transformer] → single score

    Speed: ~100 pairs/second (each pair goes through the full model)
    Accuracy: Much better — catches subtle relevance signals

  CONCRETE EXAMPLE of why cross-encoder is better:
    Query: "How to rollback a Kubernetes deployment?"

    Chunk A: "To rollback, run kubectl rollout undo deployment/myapp"
      Bi-encoder score: 0.65 (good — "rollback" and "deployment" match)
      Cross-encoder score: 0.92 (excellent — directly answers the question)

    Chunk B: "Our deployment process involves rolling out new versions"
      Bi-encoder score: 0.63 (close to A! "deployment" and "rolling" match)
      Cross-encoder score: 0.15 (low — talks about deploying, not rollback)

    The bi-encoder can't tell the difference because it encodes query and
    chunk separately. The cross-encoder reads them together and understands
    that Chunk A ANSWERS the question while Chunk B merely CONTAINS similar words.

==========================================================================
WHY ONLY RERANK TOP 20 (NOT ALL CHUNKS)?
==========================================================================
If you have 10,000 chunks in Qdrant:
  - Bi-encoder search: ~50ms (vectors are precomputed, Qdrant uses HNSW index)
  - Cross-encoder on 10,000: ~100 seconds (10,000 pairs × 10ms each)
  - Cross-encoder on 20:    ~200ms (20 pairs × 10ms each)

The two-stage pipeline:
  Stage 1: Bi-encoder retrieves 20 candidates (fast, rough filtering)
  Stage 2: Cross-encoder reranks 20 → picks top 5 (slow, precise scoring)

Total time: ~50ms + ~200ms = ~250ms — acceptable for a search API.

==========================================================================
ABOUT THE MODEL: ms-marco-MiniLM-L-6-v2
==========================================================================
  MS-MARCO = Microsoft Machine Reading Comprehension dataset
  - 8.8 million passages from real Bing search queries
  - Human annotators labeled which passages actually answer each query
  - Training on this teaches the model: "given a question, does this
    passage really answer it, or just contain similar words?"

  MiniLM-L-6 = 6-layer MiniLM architecture
  - Small and fast (~22MB model)
  - 6 transformer layers (vs 12 in full BERT)
  - Good enough for reranking where we only process 20 pairs

  WHY this matters for engineering docs:
  - Trained on real Q&A pairs, not just similar sentences
  - Understands the difference between "contains relevant keywords"
    and "actually answers the question"
  - Works well on technical text (error messages, commands, procedures)

==========================================================================
RAW LOGIT SCORES vs PROBABILITIES
==========================================================================
model.predict() returns RAW LOGIT scores, not 0-1 probabilities:
  - Logit scores range from roughly -10 to +10
  - Higher = more relevant (but not a percentage)
  - A score of 8.5 means "very relevant"
  - A score of -3.2 means "not relevant at all"
  - A score of 0.5 means "somewhat relevant"

To convert logits to 0-1 for DISPLAY, we use sigmoid: 1/(1+e^(-score/2))
  - Sigmoid is the mathematically correct inverse of logit
  - The /2 scaling prevents the curve from saturating too early
  - Without /2: sigmoid(3.0) = 0.95, sigmoid(5.0) = 0.993 → indistinguishable
  - With /2:    sigmoid(3.0/2) = 0.82, sigmoid(5.0/2) = 0.92  → informative range

For RANKING, raw scores are fine — we just need relative order.
For LEVEL DECISIONS, raw logit thresholds are used (set empirically).
For DISPLAY to users, sigmoid-normalized 0-1 value is used.

==========================================================================
TWO-SIGNAL ARCHITECTURE
==========================================================================
This module implements SIGNAL 1 of 2: Retrieval Confidence.

  Signal 1 — Retrieval Confidence (this file):
    Source: cross-encoder logit score
    Computed: BEFORE GPT runs
    Answers: "Did we retrieve chunks relevant enough to call the LLM?"
    Used for: fallback decision gate

  Signal 2 — Faithfulness Score (chat/faithfulness_checker.py):
    Source: token overlap between GPT output and chunk texts
    Computed: AFTER GPT runs
    Answers: "Did GPT stay grounded in the retrieved chunks?"
    Used for: post-generation validation and UI warning

These signals are kept separate because they measure different things.
A high retrieval confidence does NOT guarantee high faithfulness.
Retrieval can succeed perfectly while GPT still hallucinates.
"""

import math
import logging
from typing import Optional

from sentence_transformers import CrossEncoder

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# MODULE-LEVEL SINGLETON (same pattern as embedding model and OCR reader)
# ---------------------------------------------------------------------------
# The cross-encoder model is ~22MB. Loading it takes ~2 seconds.
# We keep one instance alive for the entire process lifetime.
_cross_encoder: Optional[CrossEncoder] = None

CROSS_ENCODER_MODEL = 'cross-encoder/ms-marco-MiniLM-L-6-v2'


def _get_cross_encoder() -> CrossEncoder:
    """Lazy-load the cross-encoder model (singleton)."""
    global _cross_encoder
    if _cross_encoder is None:
        logger.info(f"Loading cross-encoder model: {CROSS_ENCODER_MODEL}...")
        _cross_encoder = CrossEncoder(CROSS_ENCODER_MODEL)
        logger.info("Cross-encoder model loaded successfully")
    return _cross_encoder


class CrossEncoderReranker:
    """
    Reranks search results using a cross-encoder for higher precision.

    Usage:
        reranker = CrossEncoderReranker()
        reranked = reranker.rerank(query, hybrid_results, top_k=5)
        confidence, level = reranker.compute_retrieval_confidence(reranked)
    """

    def __init__(self):
        """
        Initialize with the singleton cross-encoder model.

        The model loads on first use (~2 seconds, ~22MB) and is
        reused across all reranking calls in the same process.
        """
        self.model = _get_cross_encoder()
        logger.info("CrossEncoderReranker ready")

    def rerank(
        self,
        query: str,
        chunks: list[dict],
        top_k: int = 5,
    ) -> list[dict]:
        """
        Rerank chunks using cross-encoder scoring.

        Args:
            query: The user's original search query.
            chunks: List of chunk dicts from hybrid search (typically 20).
                    Each dict must have 'chunk_text' key.
            top_k: Number of top results to return after reranking.

        Returns:
            Top-k chunks sorted by reranker_score descending, each with:
              - reranker_score (float): Cross-encoder relevance score
              - rank (int): Final rank (1, 2, 3, ...)
              - original_rank (int): Position before reranking
              - rank_change (int): How much the rank changed (+up, -down)

        Step by step:
          1. Build [query, chunk_text] pairs for the cross-encoder
          2. model.predict() processes ALL pairs in one batch
          3. Attach scores, sort, add rank metadata
        """
        if not chunks:
            return []

        if not query or not query.strip():
            logger.warning("Empty query for reranking")
            return chunks[:top_k]

        logger.info(f"Reranking {len(chunks)} chunks for: \"{query[:80]}\"")

        # -----------------------------------------------------------------
        # STEP 1: Build input pairs
        # -----------------------------------------------------------------
        # The cross-encoder expects pairs: [[query, text], [query, text], ...]
        # Each pair is fed through the transformer TOGETHER — the model
        # sees the query and chunk side by side with full cross-attention.
        #
        # This is fundamentally different from the bi-encoder which encodes
        # query and chunk SEPARATELY and only compares their embeddings.
        pairs = [[query, chunk['chunk_text']] for chunk in chunks]

        # -----------------------------------------------------------------
        # STEP 2: Get cross-encoder scores
        # -----------------------------------------------------------------
        # model.predict() does:
        #   1. Tokenizes each pair as: "[CLS] query [SEP] chunk [SEP]"
        #   2. Passes through 6 transformer layers with cross-attention
        #      (every query token attends to every chunk token and vice versa)
        #   3. Takes the [CLS] token output and passes through a linear layer
        #   4. Returns a single float per pair — the relevance score (logit)
        #
        # show_progress_bar=False because 20 pairs process in ~200ms.
        scores = self.model.predict(pairs, show_progress_bar=False)

        # -----------------------------------------------------------------
        # STEP 3: Attach scores and original rank
        # -----------------------------------------------------------------
        for i, chunk in enumerate(chunks):
            chunk['reranker_score'] = round(float(scores[i]), 4)
            chunk['original_rank'] = i + 1  # 1-indexed position before reranking

        # -----------------------------------------------------------------
        # STEP 4: Sort by reranker_score descending
        # -----------------------------------------------------------------
        reranked = sorted(
            chunks,
            key=lambda x: x['reranker_score'],
            reverse=True,
        )

        # -----------------------------------------------------------------
        # STEP 5: Take top_k and add final rank metadata
        # -----------------------------------------------------------------
        top_results = reranked[:top_k]
        for i, chunk in enumerate(top_results):
            chunk['rank'] = i + 1  # New rank after reranking
            # How much did this chunk move?
            # Positive = moved UP (improved), Negative = moved DOWN
            chunk['rank_change'] = chunk['original_rank'] - chunk['rank']

        logger.info(
            f"Reranking complete: top score={top_results[0]['reranker_score']:.4f}, "
            f"top chunk moved from #{top_results[0]['original_rank']} → #1"
        )

        return top_results

    @staticmethod
    def compute_retrieval_confidence(reranked_chunks: list[dict]) -> tuple:
        """
        Compute retrieval confidence from the top reranker score.

        SIGNAL 1 OF 2: Retrieval Confidence.
        Answers: "Did we retrieve chunks relevant enough to call the LLM?"
        Source: ms-marco-MiniLM-L-6-v2 cross-encoder logit score.

        IMPORTANT: this model outputs raw logits, NOT probabilities.
        Empirical logit ranges for this model (from calibrate_confidence):
          Direct factual match:    +4.0 to +10.0
          Relevant but indirect:   +0.5 to +4.0
          Marginally relevant:     -1.5 to +0.5
          Genuinely irrelevant:    below -1.5
          Completely out-of-scope: below -3.0

        Returns:
            tuple: (retrieval_confidence: float, retrieval_level: str)
              - retrieval_confidence: 0.0-1.0 display value (sigmoid-normalized)
              - retrieval_level: 'high', 'medium', 'low_medium', or 'low'

        Why two different representations?
          - retrieval_confidence (0-1): for display to users in the UI.
            Uses sigmoid to convert logit to a percentage-like number.
          - retrieval_level (string): for decision logic (call LLM or not).
            Uses raw logit thresholds because the decision boundaries
            should be set at empirically meaningful logit values, not
            at arbitrary sigmoid outputs.
        """
        if not reranked_chunks:
            return 0.0, 'low'

        top_score = reranked_chunks[0].get('reranker_score', -10)

        # ── Sigmoid normalization for DISPLAY ──
        #
        # What is sigmoid?
        #   sigmoid(x) = 1 / (1 + e^(-x))
        #   It maps any real number to (0, 1).
        #   Negative inputs → values near 0.
        #   Positive inputs → values near 1.
        #   Input of 0 → exactly 0.5.
        #
        # Why sigmoid is mathematically correct for logits?
        #   A logit IS the log-odds: logit = log(p / (1-p))
        #   Sigmoid is the INVERSE of this: p = 1 / (1 + e^(-logit))
        #   So applying sigmoid to a logit recovers the probability.
        #
        # Why /2 scaling?
        #   Without scaling: sigmoid(3.0) = 0.953, sigmoid(5.0) = 0.993
        #   With /2:         sigmoid(1.5) = 0.818, sigmoid(2.5) = 0.924
        #
        #   Without /2, the displayed value saturates above ~3.0 and
        #   all "good" scores look like 0.95-0.99. The user can't tell
        #   a direct match (score 8.0 → 99.97%) from a decent match
        #   (score 3.0 → 95.3%). That's unhelpful.
        #
        #   With /2, the displayable range spreads across 0.3-0.95,
        #   giving users a more informative gradient. A score of 3.0
        #   shows as 82% and a score of 5.0 shows as 92% — visually
        #   distinguishable and meaningful.
        retrieval_confidence = 1 / (1 + math.exp(-top_score / 2))

        # ── Level decision using RAW LOGIT thresholds ──
        #
        # These thresholds come from empirical calibration:
        #   (see: python manage.py calibrate_confidence)
        #
        # > 3.0 → HIGH: chunk directly answers the query.
        #   Example: "What does ACID stand for?" vs chunk about ACID → score ~5.0
        #
        # > 0.5 → MEDIUM: chunk is relevant but the match is indirect.
        #   Example: "How do databases handle transactions?" vs chunk about
        #   transaction isolation levels → score ~1.5
        #
        # > -1.5 → LOW_MEDIUM: marginally relevant, paraphrased, or vague.
        #   Example: "money transfers never go wrong halfway" (paraphrased ACID
        #   question) vs chunk about ACID → score ~-0.4
        #   Decision: GPT SHOULD be called with a cautious prompt.
        #   This is the fix for the 6 unexpected fallbacks at 65% accuracy.
        #
        # ≤ -1.5 → LOW: genuinely irrelevant. Don't waste an LLM call.
        #   Example: "React login form" vs any DBMS chunk → score ~-4.0
        if top_score > 3.0:
            retrieval_level = 'high'
        elif top_score > 0.5:
            retrieval_level = 'medium'
        elif top_score > -1.5:
            retrieval_level = 'low_medium'
        else:
            retrieval_level = 'low'

        logger.info(
            f"Retrieval confidence: logit={top_score:.2f}, "
            f"sigmoid={retrieval_confidence:.3f}, level={retrieval_level}"
        )

        return round(retrieval_confidence, 3), retrieval_level

    # Keep the old methods as aliases for backward compatibility
    # with any code that still calls compute_confidence / get_confidence_level
    @staticmethod
    def compute_confidence(reranked_chunks: list[dict]) -> float:
        """DEPRECATED: Use compute_retrieval_confidence() instead."""
        conf, _ = CrossEncoderReranker.compute_retrieval_confidence(reranked_chunks)
        return conf

    @staticmethod
    def get_confidence_level(confidence: float) -> str:
        """DEPRECATED: Level is now returned by compute_retrieval_confidence()."""
        if confidence >= 0.8:
            return 'high'
        elif confidence >= 0.5:
            return 'medium'
        elif confidence >= 0.3:
            return 'low_medium'
        else:
            return 'low'
