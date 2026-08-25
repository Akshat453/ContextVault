"""
HybridSearchEngine — Combines semantic search + BM25 keyword search.

==========================================================================
WHY HYBRID SEARCH?
==========================================================================
Neither semantic search nor BM25 is perfect alone:

  Query: "How to rollback a Kubernetes deployment?"
    Semantic search → GREAT (understands "rollback" ≈ "undo" ≈ "revert")
    BM25 → OKAY (finds "rollback" keyword but misses "undo")

  Query: "ORA-00942 table not found error"
    Semantic search → POOR (can't distinguish Oracle error codes by meaning)
    BM25 → GREAT (exact keyword match on "ORA-00942")

  Hybrid combines both: each chunk gets a weighted average of its
  semantic score and BM25 score. Chunks that score well on BOTH
  methods rise to the top. Chunks that only score well on one method
  still appear, but lower.

==========================================================================
MIN-MAX NORMALIZATION — WORKED EXAMPLE
==========================================================================
WHY normalize? Semantic scores (cosine similarity) range from 0 to 1,
but BM25 scores (PostgreSQL ts_rank) range from 0 to ~0.6. If we just
added them, semantic scores would always dominate.

  Raw semantic scores:  [0.85, 0.72, 0.60, 0.45]
  Raw BM25 scores:      [0.35, 0.20, 0.10, 0.05]

  Without normalization:
    Chunk A: 0.85 + 0.05 = 0.90  (high semantic, low BM25)
    Chunk B: 0.45 + 0.35 = 0.80  (medium semantic, high BM25)
    → Semantic dominates unfairly

  Min-max normalization formula:
    normalized = (score - min_score) / (max_score - min_score)

  Normalize semantic: min=0.45, max=0.85
    0.85 → (0.85-0.45)/(0.85-0.45) = 1.00
    0.72 → (0.72-0.45)/(0.85-0.45) = 0.675
    0.60 → (0.60-0.45)/(0.85-0.45) = 0.375
    0.45 → (0.45-0.45)/(0.85-0.45) = 0.00

  Normalize BM25: min=0.05, max=0.35
    0.35 → (0.35-0.05)/(0.35-0.05) = 1.00
    0.20 → (0.20-0.05)/(0.35-0.05) = 0.50
    0.10 → (0.10-0.05)/(0.35-0.05) = 0.167
    0.05 → (0.05-0.05)/(0.35-0.05) = 0.00

  Now both are on the same 0-1 scale → fair to combine.

  Final (weight 0.6 semantic + 0.4 BM25):
    Chunk with semantic=1.00, BM25=0.00: 0.6*1.00 + 0.4*0.00 = 0.60
    Chunk with semantic=0.00, BM25=1.00: 0.6*0.00 + 0.4*1.00 = 0.40
    Chunk with semantic=0.675, BM25=0.50: 0.6*0.675 + 0.4*0.50 = 0.605
    → Chunks scoring well on BOTH methods rise to the top.

==========================================================================
DEFAULT WEIGHTS: 0.6 SEMANTIC + 0.4 BM25
==========================================================================
WHY semantic gets more weight:
  - Most engineering questions are natural language ("how to deploy?")
  - Semantic search understands synonyms and paraphrases
  - It handles the majority of queries better

WHY BM25 still gets 0.4 (not 0.1):
  - Engineers search for exact terms often (error codes, function names)
  - BM25 provides a safety net for queries semantic search mishandles
  - Research shows hybrid consistently outperforms either method alone

The weights are configurable per-query, so the reranker or frontend
could adjust them based on query type detection later.
"""

import logging

from .code_search import CodeSearchEngine
from .query_classifier import classify_query

logger = logging.getLogger(__name__)


class HybridSearchEngine:
    """
    Combines semantic vector search and BM25 keyword search with
    min-max normalization and weighted scoring.

    Usage:
        engine = HybridSearchEngine()
        results = engine.search("How to rollback a deployment?")
    """

    def __init__(self):
        """
        Initialize both search engines.

        SemanticSearchEngine loads the embedding model (singleton, ~80MB).
        BM25SearchEngine is lightweight (just Django ORM queries).
        """
        from .semantic_search import SemanticSearchEngine
        from .bm25_search import BM25SearchEngine

        self.semantic_engine = SemanticSearchEngine()
        self.bm25_engine = BM25SearchEngine()
        self.code_engine = CodeSearchEngine()
        logger.info("HybridSearchEngine initialized (semantic + BM25)")

    @staticmethod
    def _normalize_scores(scores: dict[str, float]) -> dict[str, float]:
        """
        Apply min-max normalization to a set of scores.

        Transforms any range [min, max] → [0, 1]:
          normalized = (score - min) / (max - min)

        If all scores are identical (max == min), all get normalized to 0.
        This prevents division by zero and treats uniform scores as
        providing no discriminative signal.

        Args:
            scores: Dict mapping chunk_id → raw score.

        Returns:
            Dict mapping chunk_id → normalized score (0 to 1).
        """
        if not scores:
            return {}

        values = list(scores.values())
        min_score = min(values)
        max_score = max(values)
        score_range = max_score - min_score

        if score_range == 0:
            # All scores identical — no discriminative signal
            return {k: 0.0 for k in scores}

        return {
            k: (v - min_score) / score_range
            for k, v in scores.items()
        }

    def search(
        self,
        query: str,
        top_k: int = 20,
        filters: dict | None = None,
        semantic_weight: float = 0.6,
        bm25_weight: float = 0.4,
    ) -> list[dict]:
        """
        Run hybrid search: semantic + BM25, normalized, weighted, merged.

        Args:
            query: Natural language search query.
            top_k: Number of final results to return.
            filters: Optional metadata filters (team_owner, doc_category, source_type).
            semantic_weight: Weight for semantic scores (default 0.6).
            bm25_weight: Weight for BM25 scores (default 0.4).

        Returns:
            List of result dicts sorted by descending hybrid_score:
            [
                {
                    "chunk_id": "uuid",
                    "chunk_text": "...",
                    "document_id": "uuid",
                    "document_title": "...",
                    "team_owner": "...",
                    "doc_category": "...",
                    "source_type": "...",
                    "semantic_score": 0.82,      # Raw score
                    "bm25_score": 0.35,           # Raw score
                    "semantic_score_norm": 0.91,  # Normalized
                    "bm25_score_norm": 0.70,      # Normalized
                    "hybrid_score": 0.826,        # Weighted combination
                    "chunk_index": 3,
                    "qdrant_point_id": "uuid"
                },
                ...
            ]
        """
        if not query or not query.strip():
            return []

        logger.info(
            f"Hybrid search: \"{query[:80]}\" "
            f"(semantic={semantic_weight}, bm25={bm25_weight})"
        )

        query_classification = classify_query(query)
        effective_filters = dict(filters or {})
        if query_classification['type'] == 'code':
            effective_filters.setdefault('source_type', 'github')
            effective_filters.setdefault('file_type', 'code')
        elif query_classification['type'] == 'docs':
            effective_filters.pop('file_type', None)

        # =================================================================
        # STEP 1 & 2: Run both searches
        # =================================================================
        # Conceptually these could run in parallel (asyncio or threads),
        # but for simplicity we run them sequentially. The total time is
        # ~50ms (semantic) + ~20ms (BM25) = ~70ms, which is fast enough.
        semantic_results = self.semantic_engine.search(
            query=query, top_k=top_k, filters=effective_filters,
        )
        bm25_results = self.bm25_engine.search(
            query=query, top_k=top_k, filters=effective_filters,
        )
        code_results = []
        if query_classification['type'] in {'code', 'mixed'}:
            code_results.extend(self.code_engine.structure_search(query, top_k=top_k))
            code_results.extend(self.code_engine.file_search(query, top_k=top_k))
            for hint in query_classification['code_hints']:
                if hint.startswith('symbol detected: '):
                    symbol = hint.split(': ', 1)[1]
                    code_results.extend(self.code_engine.definition_search(symbol, top_k=top_k))

        logger.info(
            f"Semantic: {len(semantic_results)} results, "
            f"BM25: {len(bm25_results)} results, "
            f"Code: {len(code_results)} results"
        )

        # =================================================================
        # STEP 3: Collect ALL unique chunks from both result sets
        # =================================================================
        # Use qdrant_point_id as the universal key (present in both results).
        # A chunk might appear in semantic results only, BM25 only, or both.
        all_chunks: dict[str, dict] = {}

        for r in semantic_results:
            pid = r['qdrant_point_id']
            all_chunks[pid] = r.copy()
            all_chunks[pid]['semantic_score'] = r.get('semantic_score', 0)
            all_chunks[pid]['bm25_score'] = 0.0  # Default, may be overwritten

        for r in bm25_results:
            pid = r['qdrant_point_id']
            if pid in all_chunks:
                # Chunk appears in BOTH — update BM25 score
                all_chunks[pid]['bm25_score'] = r.get('bm25_score', 0)
            else:
                # Chunk only in BM25 results
                all_chunks[pid] = r.copy()
                all_chunks[pid]['bm25_score'] = r.get('bm25_score', 0)
                all_chunks[pid]['semantic_score'] = 0.0

        for r in code_results:
            pid = r['qdrant_point_id']
            if pid in all_chunks:
                all_chunks[pid]['code_search_score'] = max(
                    all_chunks[pid].get('code_search_score', 0.0),
                    r.get('code_search_score', 0.0),
                )
            else:
                all_chunks[pid] = r.copy()
                all_chunks[pid]['semantic_score'] = 0.0
                all_chunks[pid]['bm25_score'] = 0.0
                all_chunks[pid]['code_search_score'] = r.get('code_search_score', 0.0)

        if not all_chunks:
            logger.info("Hybrid search: no results from either engine")
            return []

        # =================================================================
        # STEP 4 & 5: Normalize scores independently
        # =================================================================
        semantic_scores = {
            pid: c['semantic_score'] for pid, c in all_chunks.items()
        }
        bm25_scores = {
            pid: c['bm25_score'] for pid, c in all_chunks.items()
        }
        code_scores = {
            pid: c.get('code_search_score', 0.0) for pid, c in all_chunks.items()
        }

        norm_semantic = self._normalize_scores(semantic_scores)
        norm_bm25 = self._normalize_scores(bm25_scores)
        norm_code = self._normalize_scores(code_scores)

        # =================================================================
        # STEP 6: Compute weighted hybrid score
        # =================================================================
        for pid, chunk in all_chunks.items():
            sem_norm = norm_semantic.get(pid, 0.0)
            bm25_norm = norm_bm25.get(pid, 0.0)
            code_norm = norm_code.get(pid, 0.0)
            hybrid = (semantic_weight * sem_norm) + (bm25_weight * bm25_norm)
            if query_classification['type'] == 'code':
                hybrid += 0.35 * code_norm
            elif query_classification['type'] == 'mixed':
                hybrid += 0.15 * code_norm

            chunk['semantic_score_norm'] = round(sem_norm, 4)
            chunk['bm25_score_norm'] = round(bm25_norm, 4)
            chunk['code_search_score_norm'] = round(code_norm, 4)
            chunk['hybrid_score'] = round(hybrid, 4)
            chunk['query_type'] = query_classification['type']
            chunk['query_type_confidence'] = query_classification['confidence']

        # =================================================================
        # STEP 7: Sort by hybrid_score descending, return top_k
        # =================================================================
        sorted_results = sorted(
            all_chunks.values(),
            key=lambda x: x['hybrid_score'],
            reverse=True,
        )[:top_k]

        logger.info(
            f"Hybrid search complete: {len(sorted_results)} results, "
            f"top hybrid score: {sorted_results[0]['hybrid_score'] if sorted_results else 0}"
        )

        return sorted_results
