"""
BM25SearchEngine — Keyword-based search using PostgreSQL full-text search.

==========================================================================
WHAT IS BM25? (PLAIN ENGLISH)
==========================================================================
BM25 (Best Matching 25) is a ranking formula that scores documents based
on HOW OFTEN and HOW UNIQUELY the search keywords appear.

Two key ideas:

  1. TERM FREQUENCY (TF): If "rollback" appears 5 times in a chunk,
     that chunk is probably about rollbacks. More occurrences = higher score.
     But there's diminishing returns — 50 occurrences isn't 10x better
     than 5 occurrences.

  2. INVERSE DOCUMENT FREQUENCY (IDF): Common words like "the", "is", "and"
     appear in EVERY chunk, so they're useless for ranking. Rare words like
     "CrashLoopBackOff" or "OOMKilled" appear in few chunks, so they're
     very valuable for finding the right result.

  BM25 score = TF × IDF (simplified)
    "the" → high TF but very low IDF → low score (useless word)
    "CrashLoopBackOff" → moderate TF but very high IDF → high score (distinctive)

==========================================================================
WHEN BM25 BEATS SEMANTIC SEARCH
==========================================================================
Semantic search understands MEANING but can struggle with:
  - Exact error codes: "ORA-00942" (semantic model may not distinguish error codes)
  - Function names: "get_user_by_id()" (treated as general text by embeddings)
  - File paths: "/etc/kubernetes/manifests/kube-apiserver.yaml"
  - Acronyms: "RBAC", "MTTR", "SLO" (may not have strong embeddings)
  - Version numbers: "v1.28.3" (semantically meaningless but exact match matters)

BM25 excels here because it does EXACT keyword matching — if the user types
"ORA-00942", BM25 finds chunks containing exactly that string.

==========================================================================
PostgreSQL FULL-TEXT SEARCH vs LIKE QUERIES
==========================================================================
  LIKE '%rollback%':
    - Scans every single row (O(n) — very slow on 100K chunks)
    - No stemming: "rollback" won't match "rolling back"
    - No ranking: returns all matches, no relevance order
    - Case-sensitive unless you use ILIKE

  Full-text search (SearchVector + SearchQuery):
    - Uses a GIN index (O(log n) — fast even on millions of rows)
    - Stemming: "rollback" matches "rolling back", "rolled back"
    - Ranking: results sorted by BM25 relevance score
    - Language-aware: handles stop words ("the", "a", "is")
    - Built into PostgreSQL — no extra service needed

  Under the hood, PostgreSQL full-text search:
    1. TOKENIZES the text: "How to rollback" → ["how", "rollback"]
    2. STEMS each token: "rolling" → "roll", "deployments" → "deploy"
    3. Removes STOP WORDS: "to", "the", "a" → removed
    4. Creates a TSVECTOR: 'deploy':2 'rollback':3 (positions included)
    5. Matches against a TSQUERY: 'rollback' & 'deploy'
    6. Ranks results using ts_rank (PostgreSQL's BM25-like algorithm)
"""

import logging

from django.conf import settings
from django.contrib.postgres.search import (
    SearchQuery,
    SearchRank,
    SearchVector,
)
from django.db.models import F
from apps.ingestion.github_metadata import extract_github_result_fields

logger = logging.getLogger(__name__)


class BM25SearchEngine:
    """
    Keyword-based search using PostgreSQL full-text search (tsvector/tsquery).

    Usage:
        engine = BM25SearchEngine()
        results = engine.search("kubectl rollback deployment")
    """

    def search(
        self,
        query: str,
        top_k: int = 20,
        filters: dict | None = None,
    ) -> list[dict]:
        """
        Perform BM25-style keyword search using PostgreSQL full-text search.

        Args:
            query: Natural language search query.
            top_k: Maximum number of results to return.
            filters: Optional dict with team_owner, doc_category, source_type.

        Returns:
            List of result dicts sorted by descending bm25_score:
            [
                {
                    "chunk_id": "uuid",
                    "chunk_text": "...",
                    "document_id": "uuid",
                    "document_title": "...",
                    "team_owner": "...",
                    "doc_category": "...",
                    "source_type": "...",
                    "bm25_score": 0.45,
                    "chunk_index": 3,
                    "qdrant_point_id": "uuid"
                },
                ...
            ]
        """
        if not query or not query.strip():
            logger.warning("Empty query provided for BM25 search")
            return []

        from apps.ingestion.models import Chunk

        logger.info(f"BM25 search: \"{query[:80]}...\"")

        # -----------------------------------------------------------------
        # STEP 1: Build SearchQuery
        # -----------------------------------------------------------------
        # SearchQuery: Parses the user's query into searchable tokens.
        #
        # WHY 'websearch' instead of 'plain'?
        #   'plain' uses AND logic: "ACID properties" → 'acid' & 'properti'
        #     → only matches chunks containing BOTH words
        #   'websearch' uses OR logic by default: "ACID properties" → 'acid' | 'properti'
        #     → matches chunks containing EITHER word, ranked by relevance
        #   This is critical for queries like "What does ACID stand for?"
        #   where the chunk may discuss ACID without the word "stand"
        search_query = SearchQuery(query, config='english', search_type='websearch')

        # -----------------------------------------------------------------
        # STEP 2: Check if stored search_vector is populated
        # -----------------------------------------------------------------
        # If the search_vector column has data, use it directly (GIN-indexed).
        # If not populated yet, fall back to on-the-fly SearchVector annotation.
        has_stored_vectors = Chunk.objects.filter(
            search_vector__isnull=False
        ).exists()

        if has_stored_vectors:
            # FAST PATH: Use stored search_vector field (GIN-indexed)
            # PostgreSQL does: WHERE search_vector @@ tsquery → uses GIN index
            queryset = (
                Chunk.objects
                .filter(search_vector=search_query)
                .annotate(rank=SearchRank(F('search_vector'), search_query))
                .select_related('document')
            )
            logger.debug("BM25: Using stored search_vector (GIN-indexed)")
        else:
            # SLOW FALLBACK: Compute SearchVector on-the-fly (no index)
            # PostgreSQL does: WHERE to_tsvector('english', chunk_text) @@ tsquery
            # This scans every row — O(n). Only used before rebuild_search_vectors runs.
            search_vector = SearchVector('chunk_text', config='english')
            queryset = (
                Chunk.objects
                .annotate(
                    search=search_vector,
                    rank=SearchRank(search_vector, search_query),
                )
                .filter(search=search_query)
                .select_related('document')
            )
            logger.debug("BM25: Using on-the-fly SearchVector (no GIN index)")

        # -----------------------------------------------------------------
        # STEP 3: Apply metadata filters
        # -----------------------------------------------------------------
        # These filter on the DOCUMENT level (joined via FK), not on chunk.
        if filters:
            if filters.get('team_owner'):
                queryset = queryset.filter(
                    document__team_owner__icontains=filters['team_owner']
                )
            if filters.get('doc_category'):
                queryset = queryset.filter(
                    document__doc_category=filters['doc_category']
                )
            if filters.get('source_type'):
                queryset = queryset.filter(
                    document__source_type=filters['source_type']
                )
            if filters.get('file_type'):
                queryset = queryset.filter(metadata__file_type=filters['file_type'])
            if filters.get('exclude_source_type'):
                queryset = queryset.exclude(
                    document__source_type=filters['exclude_source_type']
                )
            if filters.get('exclude_file_type'):
                queryset = queryset.exclude(metadata__file_type=filters['exclude_file_type'])

        # -----------------------------------------------------------------
        # STEP 4: Order by rank and limit
        # -----------------------------------------------------------------
        queryset = queryset.order_by('-rank')[:top_k]

        # -----------------------------------------------------------------
        # STEP 5: Build response
        # -----------------------------------------------------------------
        results = []
        for chunk in queryset:
            metadata = chunk.metadata or {}
            result = {
                'chunk_id': str(chunk.id),
                'chunk_text': chunk.chunk_text,
                'document_id': str(chunk.document_id),
                'document_title': chunk.document.title,
                'team_owner': chunk.document.team_owner,
                'doc_category': chunk.document.doc_category,
                'source_type': chunk.document.source_type,
                'bm25_score': round(float(chunk.rank), 4),
                'chunk_index': chunk.chunk_index,
                'qdrant_point_id': chunk.qdrant_point_id,
                'page_primary': chunk.page_primary,
                'page_numbers': chunk.page_numbers,
                'section_heading': chunk.section_heading,
                'metadata': metadata,
                'code_type': metadata.get('code_type'),
                'language': metadata.get('language'),
                'function_name': metadata.get('function_name', ''),
            }
            result.update(
                extract_github_result_fields(
                    source_type=chunk.document.source_type,
                    document_title=chunk.document.title,
                    metadata=metadata,
                    source_url=chunk.document.source_url,
                )
            )
            results.append(result)

        logger.info(
            f"BM25 search complete: {len(results)} results, "
            f"top score: {results[0]['bm25_score'] if results else 0}"
        )
        return results
