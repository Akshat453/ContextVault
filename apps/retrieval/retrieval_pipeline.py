"""
RetrievalPipeline — Complete orchestrator for search + reranking.

==========================================================================
THE FULL RETRIEVAL FLOW (PLAIN ENGLISH)
==========================================================================
When a user asks "How to rollback a Kubernetes deployment?":

  Stage 1 — RECALL (HybridSearchEngine, ~70ms):
    "Find me 20 chunks that MIGHT answer this question."
    - Semantic search: finds chunks with similar MEANING (via Qdrant)
    - BM25 search: finds chunks with matching KEYWORDS (via PostgreSQL)
    - Merge + normalize + weight → top 20 candidates

  Stage 2 — PRECISION (CrossEncoderReranker, ~200ms):
    "Read each of these 20 chunks alongside the question.
     Which ones actually ANSWER the question?"
    - Cross-encoder reads [query, chunk] together
    - Much more accurate than comparing embeddings
    - Reranks 20 → returns top 5

  Stage 3 — CONFIDENCE (compute_confidence):
    "How confident are we that these chunks contain the answer?"
    - Based on the top reranker score
    - Tells the LLM (and user) whether to trust the answer

  Total time: ~270ms → fast enough for real-time search API.
"""

import logging
import time

logger = logging.getLogger(__name__)


class RetrievalPipeline:
    """
    Complete retrieval pipeline: Hybrid Search → Cross-Encoder Reranking.

    Usage:
        pipeline = RetrievalPipeline()
        result = pipeline.retrieve("How to rollback a deployment?")
        # result['top_chunks'] → top 5 most relevant chunks
        # result['confidence'] → 0.9 (high confidence)
    """

    def __init__(self):
        """
        Initialize both retrieval stages.

        Lazy imports to avoid circular dependencies and heavy model
        loading until actually needed.
        """
        from .hybrid_search import HybridSearchEngine
        from .reranker import CrossEncoderReranker

        self.search_engine = HybridSearchEngine()
        self.reranker = CrossEncoderReranker()
        logger.info("RetrievalPipeline initialized (hybrid search + cross-encoder)")

    def retrieve(
        self,
        query: str,
        top_k_retrieve: int = 20,
        top_k_final: int = 5,
        filters: dict | None = None,
        semantic_weight: float = 0.6,
        bm25_weight: float = 0.4,
    ) -> dict:
        """
        Run the full retrieval pipeline: search → rerank → confidence.

        Args:
            query: The user's natural language question.
            top_k_retrieve: Number of candidates from hybrid search (default 20).
            top_k_final: Number of results after reranking (default 5).
            filters: Optional metadata filters (team_owner, doc_category, source_type).
            semantic_weight: Weight for semantic scores in hybrid search.
            bm25_weight: Weight for BM25 scores in hybrid search.

        Returns:
            {
                "query": "How to rollback a deployment?",
                "top_chunks": [
                    {
                        "chunk_text": "...",
                        "document_title": "K8s Runbook",
                        "hybrid_score": 0.82,
                        "reranker_score": 0.95,
                        "rank": 1,
                        "original_rank": 3,
                        "rank_change": +2,
                        ...
                    },
                    ...
                ],
                "confidence": 0.9,
                "confidence_level": "high",
                "total_candidates": 20,
                "total_results": 5,
                "retrieval_time_ms": 270,
                "filters_applied": {}
            }
        """
        if not query or not query.strip():
            return {
                'query': query,
                'top_chunks': [],
                'confidence': 0.0,
                'confidence_level': 'low',
                'total_candidates': 0,
                'total_results': 0,
                'retrieval_time_ms': 0,
                'filters_applied': filters or {},
            }

        start_time = time.time()
        logger.info(f"RetrievalPipeline: \"{query[:80]}\"")

        # =================================================================
        # STAGE 1: Hybrid Search (recall — cast a wide net)
        # =================================================================
        hybrid_results = self.search_engine.search(
            query=query,
            top_k=top_k_retrieve,
            filters=filters,
            semantic_weight=semantic_weight,
            bm25_weight=bm25_weight,
        )

        total_candidates = len(hybrid_results)
        logger.info(f"Stage 1 (hybrid search): {total_candidates} candidates")

        if not hybrid_results:
            elapsed_ms = int((time.time() - start_time) * 1000)
            return {
                'query': query,
                'top_chunks': [],
                'confidence': 0.0,
                'confidence_level': 'low',
                'total_candidates': 0,
                'total_results': 0,
                'retrieval_time_ms': elapsed_ms,
                'filters_applied': filters or {},
            }

        # =================================================================
        # STAGE 2: Cross-Encoder Reranking (precision — pick the best)
        # =================================================================
        reranked = self.reranker.rerank(
            query=query,
            chunks=hybrid_results,
            top_k=top_k_final,
        )

        logger.info(f"Stage 2 (reranking): {len(reranked)} final results")

        # =================================================================
        # STAGE 3: Confidence Estimation (Signal 1 of 2)
        # =================================================================
        # compute_retrieval_confidence returns (float, str) tuple:
        #   - float: sigmoid-normalized 0-1 value for display
        #   - str: raw-logit-based level for decision logic
        confidence, confidence_level = self.reranker.compute_retrieval_confidence(reranked)

        elapsed_ms = int((time.time() - start_time) * 1000)

        logger.info(
            f"RetrievalPipeline complete: {len(reranked)} results, "
            f"confidence={confidence} ({confidence_level}), "
            f"time={elapsed_ms}ms"
        )

        return {
            'query': query,
            'top_chunks': reranked,
            'confidence': confidence,
            'confidence_level': confidence_level,
            'total_candidates': total_candidates,
            'total_results': len(reranked),
            'retrieval_time_ms': elapsed_ms,
            'filters_applied': filters or {},
        }
