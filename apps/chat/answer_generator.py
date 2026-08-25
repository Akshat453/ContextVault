"""
AnswerGenerator — The TOP-LEVEL orchestrator for the entire RAG system.

==========================================================================
THE COMPLETE RAG FLOW WITH TWO-SIGNAL ARCHITECTURE
==========================================================================
When an engineer asks "How to rollback a Kubernetes deployment?":

  Step 1: RETRIEVE — Find relevant chunks
    HybridSearchEngine.search() → 20 candidates
    CrossEncoderReranker.rerank() → top 5 chunks

  Step 2: SIGNAL 1 — Retrieval Confidence (BEFORE GPT)
    compute_retrieval_confidence(reranked_chunks)
    → retrieval_confidence: 0.92 (sigmoid-normalized for display)
    → retrieval_level: 'high' (raw logit > 3.0)
    Question answered: "Are the retrieved chunks good enough to call GPT?"

  Step 3: DECIDE — Should we call the LLM?
    if retrieval_level == 'low' → return fallback (no GPT call)
    if retrieval_level == 'low_medium' → call GPT with cautious prompt
    if retrieval_level == 'medium'/'high' → normal GPT call

  Step 4: AUGMENT — Build the prompt
    PromptBuilder.build_prompt() → messages with numbered chunks

  Step 5: GENERATE — Call GPT
    LLMService.generate_answer() → answer text with [1], [2] citations

  Step 6: SIGNAL 2 — Faithfulness Score (AFTER GPT)
    SimpleFaithfulnessChecker.check_overlap(answer, chunks)
    → faithfulness_score: 0.71 (token overlap ratio)
    → faithfulness_flag: False (no warning needed)
    Question answered: "Did GPT stay grounded in the chunks?"

  Step 7: CITE — Extract and format citations
    CitationProcessor.extract_citations() → citation mapping

  Step 8: COMBINE — Compute overall reliability
    overall_reliability = 0.7 * retrieval + 0.3 * faithfulness
    Both signals visible in API response and UI.

==========================================================================
WHY TWO SIGNALS INSTEAD OF ONE?
==========================================================================
The cross-encoder score (Signal 1) runs BEFORE GPT. It answers:
  "Did we retrieve relevant chunks?"
It CANNOT answer: "Did GPT use those chunks faithfully?"

The faithfulness score (Signal 2) runs AFTER GPT. It answers:
  "Did GPT's output stay within the chunk content?"
It CANNOT answer: "Were the chunks relevant to the query?"

These are two independent failure modes:
  - Retrieval SUCCESS + Faithfulness FAILURE: chunks were great, GPT hallucinated
  - Retrieval FAILURE + Faithfulness N/A: no good chunks, GPT never ran
  - Retrieval SUCCESS + Faithfulness SUCCESS: everything worked

A single merged score would hide which part failed.

==========================================================================
WHY SKIP THE LLM FOR LOW CONFIDENCE?
==========================================================================
If the retrieval system can't find relevant chunks (retrieval_level == 'low'):

  1. COST: GPT costs money per token. Calling it with irrelevant context
     wastes money and produces garbage output.

  2. HALLUCINATION: With weak context, GPT tends to "make up" answers
     that SOUND correct but are fabricated. For an engineering knowledge
     system, a wrong answer is WORSE than no answer.

  3. TRUST: Explicitly saying "I don't have enough information" builds
     user trust. The user knows to search elsewhere or ask a colleague.

==========================================================================
WHY CALL GPT FOR LOW_MEDIUM CONFIDENCE?
==========================================================================
Low_medium (logit -1.5 to +0.5) means the chunks are marginally relevant.
This happens with paraphrased queries like:
  "How does a database make sure money transfers never go wrong halfway?"
The chunk about ACID transactions IS relevant, but the cross-encoder
scores it low because the surface-level keywords don't match well.

Returning a fallback here is WRONG — the chunk contains the answer.
GPT with a cautious prompt can extract it. This fixes the 6 unexpected
fallbacks that caused the 65% accuracy problem.
"""

import logging
import time

logger = logging.getLogger(__name__)


# ── Cautious system prompt injection for low_medium confidence ──
# When retrieval finds marginally relevant chunks (paraphrased queries,
# vague phrasing), we inject this note to make GPT more conservative.
# Without this, GPT might over-extrapolate from weak context.
CAUTIOUS_CONTEXT_NOTE = (
    "Note: The retrieved context may be indirectly related to the "
    "question. Answer carefully using only what is explicitly provided. "
    "Do not add interpretation beyond what the context states."
)


class AnswerGenerator:
    """
    Complete RAG pipeline: Retrieve → Decide → Augment → Generate → Validate → Cite.

    Usage:
        gen = AnswerGenerator()
        result = gen.answer("How to rollback a deployment?")
        print(result['answer'])                # Full answer with citations
        print(result['retrieval_confidence'])   # Signal 1: retrieval quality
        print(result['faithfulness_score'])     # Signal 2: answer groundedness
    """

    def __init__(self):
        """
        Initialize all pipeline components.

        Components are imported here (not at module level) to avoid
        circular imports and to defer heavy model loading.
        """
        from apps.retrieval.retrieval_pipeline import RetrievalPipeline
        from .code_prompt_builder import CodePromptBuilder
        from .llm_service import LLMService
        from .citation_processor import CitationProcessor
        from .faithfulness_checker import SimpleFaithfulnessChecker

        self.retrieval = RetrievalPipeline()
        self.prompt_builder = CodePromptBuilder()
        self.llm = LLMService()
        self.citation_processor = CitationProcessor()
        self.faithfulness_checker = SimpleFaithfulnessChecker()

        logger.info("AnswerGenerator initialized — full RAG pipeline ready (two-signal architecture)")

    def answer(
        self,
        query: str,
        filters: dict | None = None,
        top_k_final: int = 5,
    ) -> dict:
        """
        Generate a cited answer for a natural language question.

        Pipeline:
          1. Retrieve chunks (hybrid search + reranking)
          2. Compute retrieval confidence [SIGNAL 1]
          3. Decide: call GPT, fallback, or cautious GPT
          4. Build prompt (with cautious note for low_medium)
          5. Call GPT
          6. Check faithfulness [SIGNAL 2]
          7. Extract citations
          8. Compute overall reliability
          9. Add disclaimer if faithfulness flag fires
         10. Return complete response with both signals

        Returns:
            {
                "query": "...",
                "answer": "...",
                "citations": {...},
                "sources": [...],

                # Signal 1: Retrieval Confidence
                "retrieval_confidence": 0.92,
                "retrieval_level": "high",
                "retrieval_raw_logit": 5.23,

                # Signal 2: Faithfulness Score
                "faithfulness_score": 0.71,
                "faithfulness_level": "high",
                "faithfulness_flag": false,
                "warning_phrases": [],

                # Combined
                "overall_reliability": 0.857,
                "overall_level": "high",

                # Legacy (backward compat)
                "confidence": 0.92,
                "confidence_level": "high",

                "is_fallback": false,
                "response_time_ms": 1470,
                ...
            }
        """
        total_start = time.time()

        if not query or not query.strip():
            return self._empty_response(query, "Empty query provided")

        logger.info(f"AnswerGenerator: \"{query[:80]}\"")

        # =================================================================
        # STEP 1: RETRIEVE — Find relevant chunks
        # =================================================================
        retrieval_result = self.retrieval.retrieve(
            query=query,
            top_k_final=top_k_final,
            filters=filters,
        )

        top_chunks = retrieval_result['top_chunks']
        retrieval_confidence = retrieval_result['confidence']
        retrieval_level = retrieval_result['confidence_level']
        retrieval_time_ms = retrieval_result['retrieval_time_ms']

        # Raw logit for debugging/display
        retrieval_raw_logit = (
            top_chunks[0].get('reranker_score', 0.0) if top_chunks else 0.0
        )

        logger.info(
            f"Step 1: Retrieved {len(top_chunks)} chunks, "
            f"retrieval_confidence={retrieval_confidence} ({retrieval_level}), "
            f"raw_logit={retrieval_raw_logit:.2f}"
        )

        # =================================================================
        # STEP 2: DECIDE — Should we call the LLM?
        # =================================================================
        # 'low' = genuinely irrelevant chunks (reranker top score < -1.5)
        #   → Skip LLM entirely, return fallback. Saves cost + prevents hallucination.
        # 'low_medium' = indirect but possibly useful chunks (score -1.5 to 0.5)
        #   → Call LLM but inject cautious prompt note.
        # 'medium' / 'high' = relevant chunks → normal LLM call.
        is_low_medium = retrieval_level == 'low_medium'

        if retrieval_level == 'low' or not top_chunks:
            logger.info("Step 2: Low confidence — returning fallback (no LLM call)")
            return self._fallback_response(
                query=query,
                chunks=top_chunks,
                retrieval_confidence=retrieval_confidence,
                retrieval_level=retrieval_level,
                retrieval_raw_logit=retrieval_raw_logit,
                retrieval_time_ms=retrieval_time_ms,
                total_start=total_start,
            )

        # =================================================================
        # STEP 3: AUGMENT — Build the prompt
        # =================================================================
        messages = self.prompt_builder.build_prompt(query, top_chunks)
        estimated_tokens = self.prompt_builder.estimate_prompt_tokens(top_chunks)

        # For low_medium: inject cautious note into system prompt.
        # This makes GPT more conservative with weak context, reducing
        # hallucination risk while still attempting to answer.
        if is_low_medium:
            messages[0]['content'] += f"\n\n{CAUTIOUS_CONTEXT_NOTE}"
            logger.info("Step 3: Injected cautious prompt note for low_medium confidence")

        logger.info(f"Step 3: Prompt built (~{estimated_tokens} estimated tokens)")

        # =================================================================
        # STEP 4: GENERATE — Call GPT
        # =================================================================
        llm_result = self.llm.generate_answer(messages)

        if llm_result['error']:
            logger.error(f"Step 4: LLM error — {llm_result['error']}")
            total_time_ms = int((time.time() - total_start) * 1000)
            return {
                'query': query,
                'answer': f"I encountered an error generating the answer: {llm_result['error']}",
                'answer_raw': '',
                'citations': {},
                'sources': [],
                # Signal 1
                'retrieval_confidence': retrieval_confidence,
                'retrieval_level': retrieval_level,
                'retrieval_raw_logit': retrieval_raw_logit,
                # Signal 2 (not computed — GPT failed)
                'faithfulness_score': 0.0,
                'faithfulness_level': 'low',
                'faithfulness_flag': False,
                'warning_phrases': [],
                # Combined
                'overall_reliability': retrieval_confidence * 0.7,
                'overall_level': 'low',
                # Legacy
                'confidence': retrieval_confidence,
                'confidence_level': retrieval_level,
                'is_fallback': False,
                'tokens_used': 0,
                'prompt_tokens': 0,
                'completion_tokens': 0,
                'model': '',
                'retrieval_time_ms': retrieval_time_ms,
                'llm_time_ms': llm_result['response_time_ms'],
                'total_time_ms': total_time_ms,
                'chunks_used': len(top_chunks),
                'error': llm_result['error'],
                'chunks': top_chunks,
                'top_reranker_score': retrieval_raw_logit,
            }

        answer_text = llm_result['answer_text']
        logger.info(
            f"Step 4: GPT responded — {llm_result['total_tokens_used']} tokens, "
            f"{llm_result['response_time_ms']}ms"
        )

        # =================================================================
        # STEP 5: SIGNAL 2 — Faithfulness Check (AFTER GPT)
        # =================================================================
        # This runs AFTER GPT generates its answer. The cross-encoder
        # (Signal 1) ran BEFORE GPT — it cannot measure answer quality.
        # This checker measures how much of GPT's output vocabulary
        # comes from the source chunks.
        faithfulness_result = self.faithfulness_checker.check_overlap(
            answer_text, top_chunks
        )

        logger.info(
            f"Step 5: Faithfulness — score={faithfulness_result['faithfulness_score']:.3f} "
            f"({faithfulness_result['faithfulness_level']}), "
            f"flag={faithfulness_result['faithfulness_flag']}"
        )

        # =================================================================
        # STEP 6: CITE — Extract and format citations
        # =================================================================
        citation_result = self.citation_processor.extract_citations(
            answer_text, top_chunks
        )
        formatted_answer = self.citation_processor.format_answer_with_sources(
            answer_text, citation_result
        )

        logger.info(
            f"Step 6: {citation_result['citation_count']} citations from "
            f"{len(citation_result['sources'])} sources"
        )

        # =================================================================
        # STEP 7: COMBINE — Overall reliability from both signals
        # =================================================================
        # Weight: 0.7 retrieval + 0.3 faithfulness
        #
        # WHY 0.7/0.3?
        #   Retrieval confidence comes from ms-marco, a model specifically
        #   trained for query-document relevance scoring on 8.8M pairs.
        #   It is a RELIABLE signal — trained on the exact task.
        #
        #   Faithfulness score is a token overlap heuristic. It is USEFUL
        #   but IMPERFECT — GPT can faithfully paraphrase and still score
        #   lower overlap. It can also copy chunk words while adding
        #   hallucinated claims.
        #
        #   0.7/0.3 reflects this asymmetry in trust. The trained model
        #   gets 70% weight; the heuristic gets 30%.
        overall_reliability = (
            0.7 * retrieval_confidence
            + 0.3 * faithfulness_result['faithfulness_score']
        )

        # Penalty if faithfulness flag fires (warning phrases or very low overlap).
        # This ensures that even high-retrieval answers get downgraded
        # if GPT added ungrounded content.
        if faithfulness_result['faithfulness_flag']:
            overall_reliability = max(0.0, overall_reliability - 0.15)

        # Map to level
        if overall_reliability >= 0.75:
            overall_level = 'high'
        elif overall_reliability >= 0.50:
            overall_level = 'medium'
        elif overall_reliability >= 0.30:
            overall_level = 'low_medium'
        else:
            overall_level = 'low'

        # =================================================================
        # STEP 8: DISCLAIMER — Append warning if needed
        # =================================================================
        # Add faithfulness warning AFTER citation formatting
        if faithfulness_result['faithfulness_flag']:
            formatted_answer += (
                "\n\n⚠️ This answer may extend beyond the available "
                "documentation. Please verify with the source documents."
            )
            logger.info("Step 8: Faithfulness warning appended to answer")

        # Add low_medium retrieval disclaimer
        if is_low_medium:
            formatted_answer += (
                "\n\n⚠ Note: Limited direct context found in the knowledge base. "
                "This answer may be incomplete — verify with the original documentation."
            )

        total_time_ms = int((time.time() - total_start) * 1000)

        # =================================================================
        # STEP 9: RETURN — Complete response with both signals
        # =================================================================
        return {
            'query': query,
            'answer': formatted_answer,
            'answer_raw': answer_text,
            'citations': citation_result['citations'],
            'sources': citation_result['sources'],

            # ── Signal 1: Retrieval Confidence ──
            'retrieval_confidence': retrieval_confidence,
            'retrieval_level': retrieval_level,
            'retrieval_raw_logit': retrieval_raw_logit,

            # ── Signal 2: Faithfulness Score ──
            'faithfulness_score': faithfulness_result['faithfulness_score'],
            'faithfulness_level': faithfulness_result['faithfulness_level'],
            'faithfulness_flag': faithfulness_result['faithfulness_flag'],
            'warning_phrases': faithfulness_result['warning_phrases_found'],

            # ── Combined ──
            'overall_reliability': round(overall_reliability, 3),
            'overall_level': overall_level,

            # ── Legacy fields (backward compatibility) ──
            'confidence': retrieval_confidence,
            'confidence_level': retrieval_level,

            'is_fallback': False,
            'tokens_used': llm_result['total_tokens_used'],
            'prompt_tokens': llm_result['prompt_tokens'],
            'completion_tokens': llm_result['completion_tokens'],
            'model': llm_result['model'],
            'retrieval_time_ms': retrieval_time_ms,
            'llm_time_ms': llm_result['response_time_ms'],
            'total_time_ms': total_time_ms,
            'chunks_used': len(top_chunks),
            'error': None,
            'chunks': top_chunks,
            'top_reranker_score': retrieval_raw_logit,
        }

    def _fallback_response(
        self,
        query: str,
        chunks: list,
        retrieval_confidence: float,
        retrieval_level: str,
        retrieval_raw_logit: float,
        retrieval_time_ms: int,
        total_start: float,
    ) -> dict:
        """
        Generate a response when retrieval confidence is too low to call GPT.

        Instead of calling GPT with weak context (which leads to hallucination),
        we return an honest "I don't know" with the closest matches found.
        """
        fallback_text = (
            "I could not find sufficient relevant information in the knowledge base "
            "to confidently answer this question."
        )

        # Include closest matches as context (even if weak)
        if chunks:
            match_lines = []
            for i, chunk in enumerate(chunks[:3], start=1):
                title = chunk.get('document_title', 'Unknown')
                score = chunk.get('reranker_score', chunk.get('hybrid_score', 0))
                preview = chunk.get('chunk_text', '')[:100].replace('\n', ' ')
                match_lines.append(
                    f"  {i}. {title} (score: {score:.2f}): \"{preview}...\""
                )
            closest = "\n".join(match_lines)
            fallback_text += f"\n\nClosest matches found:\n{closest}"

        total_time_ms = int((time.time() - total_start) * 1000)

        return {
            'query': query,
            'answer': fallback_text,
            'answer_raw': fallback_text,
            'citations': {},
            'sources': [],
            # Signal 1
            'retrieval_confidence': retrieval_confidence,
            'retrieval_level': retrieval_level,
            'retrieval_raw_logit': retrieval_raw_logit,
            # Signal 2 (not computed — GPT never ran)
            'faithfulness_score': 0.0,
            'faithfulness_level': 'low',
            'faithfulness_flag': False,
            'warning_phrases': [],
            # Combined
            'overall_reliability': round(retrieval_confidence * 0.7, 3),
            'overall_level': 'low',
            # Legacy
            'confidence': retrieval_confidence,
            'confidence_level': retrieval_level,
            'is_fallback': True,
            'tokens_used': 0,
            'prompt_tokens': 0,
            'completion_tokens': 0,
            'model': '',
            'retrieval_time_ms': retrieval_time_ms,
            'llm_time_ms': 0,
            'total_time_ms': total_time_ms,
            'chunks_used': len(chunks),
            'error': None,
            'chunks': chunks,
            'top_reranker_score': retrieval_raw_logit,
        }

    @staticmethod
    def _empty_response(query: str, error: str) -> dict:
        """Response for empty/invalid queries."""
        return {
            'query': query,
            'answer': '',
            'answer_raw': '',
            'citations': {},
            'sources': [],
            'retrieval_confidence': 0.0,
            'retrieval_level': 'low',
            'retrieval_raw_logit': 0.0,
            'faithfulness_score': 0.0,
            'faithfulness_level': 'low',
            'faithfulness_flag': False,
            'warning_phrases': [],
            'overall_reliability': 0.0,
            'overall_level': 'low',
            'confidence': 0.0,
            'confidence_level': 'low',
            'is_fallback': True,
            'tokens_used': 0,
            'prompt_tokens': 0,
            'completion_tokens': 0,
            'model': '',
            'retrieval_time_ms': 0,
            'llm_time_ms': 0,
            'total_time_ms': 0,
            'chunks_used': 0,
            'error': error,
            'chunks': [],
            'top_reranker_score': 0.0,
        }
