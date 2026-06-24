"""
SimpleFaithfulnessChecker — Post-generation answer quality validator.

==========================================================================
SIGNAL 2 OF 2: FAITHFULNESS SCORE
==========================================================================

  What it answers: "Did GPT's answer stay within the retrieved chunks?"

  When it runs: AFTER GPT generates its answer (Step 7 in the pipeline).
                This is critical — the cross-encoder (Signal 1) runs BEFORE
                GPT, so it cannot measure answer quality. This checker runs
                AFTER GPT, measuring how well the generated text matches the
                source material.

  What it is NOT:
    - NOT a hallucination detector (that would require an LLM-as-judge)
    - NOT an accuracy check (that would require ground truth)
    - It IS a lightweight heuristic warning signal that catches the most
      common category of unfaithful generation: when GPT adds content
      (statistics, claims, generalizations) not present in the chunks.

==========================================================================
WHY TOKEN OVERLAP WORKS FOR TECHNICAL DOMAINS
==========================================================================

  Technical domain terms are almost never paraphrased by GPT:
    - "ACID" stays "ACID" (never becomes "four guarantees")
    - "B+ tree" stays "B+ tree" (never becomes "balanced search structure")
    - "normalization" stays "normalization" (never becomes "data organizing")
    - "serializability" stays "serializability"
    - "2PL" stays "2PL" or becomes "two-phase locking" (still overlaps)

  This means: if GPT stays on topic using the chunk content, the overlap
  ratio will be high (0.6+). If GPT fabricates claims, comparisons, or
  statistics not in the chunks, those words won't appear in the chunk
  vocabulary → the overlap drops.

  Limitation (acknowledged): GPT can faithfully paraphrase in non-technical
  ways that lower overlap. That's why this is a WARNING signal, not a gate.
  A low faithfulness score doesn't block the answer — it adds a disclaimer.

==========================================================================
WHY NOT USE RAGAS / LLM-AS-JUDGE / SEMANTIC ENTROPY?
==========================================================================

  1. RAGAS: Requires an extra LLM call per query (adds 2-3s latency),
     needs ground truth labels, and fails on short answers. Overkill
     for an 8-week project.

  2. LLM-as-judge: Doubles API cost and latency. The marginal accuracy
     improvement doesn't justify 2x cost for a warning signal.

  3. Semantic entropy / token probabilities: GPT-4o-mini doesn't expose
     usable logprobs. ACL 2025 research shows these methods fail in RAG
     settings regardless.

  Token overlap runs in <5ms as pure Python. Zero API calls. Zero cost.
  It catches the most important failure mode (ungrounded additions)
  while staying within the project's complexity budget.
"""

import re
import logging

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# STOP WORDS — Function words that carry no semantic content.
# Removing them ensures we compare MEANINGFUL terms, not filler.
# Without stop word removal, "the", "is", "a" would inflate overlap
# artificially because they appear in almost every English sentence.
# ---------------------------------------------------------------------------
STOP_WORDS = {
    'the', 'a', 'an', 'is', 'are', 'was', 'were', 'in', 'of',
    'to', 'and', 'or', 'it', 'this', 'that', 'for', 'on', 'with',
    'be', 'been', 'have', 'has', 'had', 'do', 'does', 'did',
    'will', 'would', 'can', 'could', 'should', 'may', 'might',
    'which', 'who', 'what', 'when', 'where', 'how', 'by', 'at',
    'from', 'not', 'no', 'but', 'if', 'as', 'so', 'than', 'then',
    'also', 'its', 'such', 'these', 'those', 'each', 'every',
    'any', 'both', 'all', 'some', 'more', 'most', 'other', 'only',
    'very', 'just', 'about', 'into', 'through', 'during', 'before',
    'after', 'above', 'below', 'between', 'under', 'over',
}

# ---------------------------------------------------------------------------
# WARNING PHRASES — Hedging language that signals GPT is generating
# from its own training data rather than from the provided chunks.
#
# When GPT says "generally speaking" or "it is widely accepted", it's
# almost never quoting a retrieved chunk — it's falling back to its
# parametric knowledge. These phrases are strong hallucination signals
# in a RAG system where the answer should come from specific documents.
# ---------------------------------------------------------------------------
WARNING_PHRASES = [
    "generally speaking", "typically", "in most cases",
    "it is well known that", "it is widely accepted",
    "as a rule", "in general", "usually", "commonly",
    "studies show", "research suggests", "experts say",
    "it is generally understood", "it is important to note",
    "broadly speaking", "as a general principle",
]


class SimpleFaithfulnessChecker:
    """
    Lightweight post-generation faithfulness checker using token overlap.

    Usage:
        checker = SimpleFaithfulnessChecker()
        result = checker.check_overlap(answer_text, top_chunks)
        # result['faithfulness_score']  → 0.72
        # result['faithfulness_flag']   → False (no warning needed)
    """

    @staticmethod
    def _tokenize(text: str) -> set:
        """
        Convert text to a set of meaningful lowercase tokens.

        Steps:
          1. Lowercase: "ACID Stands" → "acid stands"
          2. Split on non-alphanumeric: "B+-tree" → ["b", "tree"]
             re.findall(r'\\w+') extracts only word characters.
          3. Remove stop words: filters out "is", "the", "a", etc.
          4. Remove single characters: "a", "i" carry no meaning here.

        Returns a SET (not list) because we need set intersection for
        overlap computation, and duplicates don't add information.
        """
        # Split on any non-word character, lowercase everything
        words = re.findall(r'\w+', text.lower())
        # Filter: remove stop words and single-character tokens
        return {w for w in words if w not in STOP_WORDS and len(w) > 1}

    @staticmethod
    def _extract_numbers(text: str) -> set:
        """
        Extract all numeric values from text.

        Regex: \\b\\d+\\.?\\d*%?\\b
          \\b         → word boundary (prevents matching within words)
          \\d+        → one or more digits (matches "42", "100")
          \\.?\\d*    → optional decimal part (matches "3.14", "99.9")
          %?          → optional percent sign (matches "87%", "0.5%")

        Returns a set of number strings for comparison.
        A number in GPT's answer that doesn't appear in ANY chunk text
        is a strong hallucination signal (GPT invented a statistic).
        """
        return set(re.findall(r'\b\d+\.?\d*%?\b', text))

    def check_overlap(self, answer: str, chunks: list) -> dict:
        """
        Check how well the generated answer stays grounded in retrieved chunks.

        Args:
            answer: The text GPT generated (post-generation).
            chunks: The retrieved chunks that were used as context.
                    Each chunk is a dict with 'chunk_text' key.

        Returns:
            {
                "faithfulness_score": 0.72,         # 0.0 to 1.0
                "faithfulness_level": "high",       # high/medium/low
                "warning_phrases_found": [],        # hedging phrases detected
                "ungrounded_numbers": ["95%"],      # numbers not in chunks
                "faithfulness_flag": False           # True = show disclaimer
            }

        Algorithm:
          1. Tokenize answer → set of meaningful words
          2. Tokenize all chunks combined → set of meaningful words
          3. overlap_ratio = |answer_words ∩ chunk_words| / |answer_words|
          4. Scan for warning phrases (hedging language)
          5. Check for ungrounded numbers
          6. Set flag if overlap < 0.35 OR warning phrases found
        """
        if not answer or not answer.strip():
            # Empty answer = nothing to check. Return perfect score.
            return {
                'faithfulness_score': 1.0,
                'faithfulness_level': 'high',
                'warning_phrases_found': [],
                'ungrounded_numbers': [],
                'faithfulness_flag': False,
            }

        # ------------------------------------------------------------------
        # STEP 1: Tokenize the GPT-generated answer
        # ------------------------------------------------------------------
        answer_words = self._tokenize(answer)

        # ------------------------------------------------------------------
        # STEP 2: Tokenize ALL chunk texts combined
        # ------------------------------------------------------------------
        # We combine all chunks into one vocabulary because GPT may draw
        # from multiple chunks in a single answer. The question is "did
        # this word appear in ANY of the provided context?" — not "which
        # specific chunk?"
        all_chunk_text = ' '.join(
            chunk.get('chunk_text', '') for chunk in chunks
        )
        chunk_words = self._tokenize(all_chunk_text)

        # ------------------------------------------------------------------
        # STEP 3: Compute overlap ratio
        # ------------------------------------------------------------------
        # overlap_ratio = |answer ∩ chunks| / |answer|
        #
        # Numerator: words that appear in BOTH the answer AND the chunks.
        #   High count = GPT used vocabulary from the source material.
        #
        # Denominator: total meaningful words in the answer.
        #   We divide by answer size (not chunk size) because the question
        #   is "what fraction of GPT's output is grounded?" — not "what
        #   fraction of the chunks were used?"
        #
        # Edge case: empty answer_words → return 1.0 (no words to check).
        if len(answer_words) == 0:
            overlap_ratio = 1.0
        else:
            overlap_ratio = len(answer_words & chunk_words) / len(answer_words)

        # ------------------------------------------------------------------
        # STEP 4: Scan for WARNING_PHRASES
        # ------------------------------------------------------------------
        # Case-insensitive search for hedging language in the raw answer.
        # These phrases signal GPT is drawing from parametric knowledge
        # rather than the provided chunks.
        answer_lower = answer.lower()
        warning_phrases_found = [
            phrase for phrase in WARNING_PHRASES
            if phrase in answer_lower
        ]

        # ------------------------------------------------------------------
        # STEP 5: Check for UNGROUNDED NUMBERS
        # ------------------------------------------------------------------
        # A number in the answer that doesn't appear in any chunk is a
        # strong signal that GPT invented a statistic or percentage.
        # Example: if GPT says "increases performance by 95%" but no chunk
        # mentions "95", that number is ungrounded.
        answer_numbers = self._extract_numbers(answer)
        chunk_numbers = self._extract_numbers(all_chunk_text)
        ungrounded_numbers = list(answer_numbers - chunk_numbers)

        # ------------------------------------------------------------------
        # STEP 6: Set faithfulness flag
        # ------------------------------------------------------------------
        # The flag triggers a UI disclaimer. It fires when:
        #   - overlap < 0.35: less than 35% of GPT's content words come
        #     from the chunks → GPT is adding a lot of its own content
        #   - warning phrases found: GPT is hedging with phrases like
        #     "generally speaking" which almost never come from chunks
        faithfulness_flag = (
            overlap_ratio < 0.35
            or len(warning_phrases_found) > 0
        )

        # ------------------------------------------------------------------
        # STEP 7: Map to level
        # ------------------------------------------------------------------
        # high (>0.6): most answer words come from chunks. GPT stayed on topic.
        # medium (0.35-0.6): moderate overlap. Some paraphrasing or additions.
        # low (<0.35): GPT is generating content not in the chunks.
        if overlap_ratio > 0.6:
            faithfulness_level = 'high'
        elif overlap_ratio >= 0.35:
            faithfulness_level = 'medium'
        else:
            faithfulness_level = 'low'

        logger.info(
            f"Faithfulness check: score={overlap_ratio:.3f} ({faithfulness_level}), "
            f"warning_phrases={len(warning_phrases_found)}, "
            f"ungrounded_numbers={len(ungrounded_numbers)}, "
            f"flag={faithfulness_flag}"
        )

        return {
            'faithfulness_score': round(overlap_ratio, 3),
            'faithfulness_level': faithfulness_level,
            'warning_phrases_found': warning_phrases_found,
            'ungrounded_numbers': ungrounded_numbers,
            'faithfulness_flag': faithfulness_flag,
        }
