"""
SemanticSearchEngine — Vector similarity search using Qdrant.

==========================================================================
WHAT IS COSINE SIMILARITY? (ANALOGY)
==========================================================================
Imagine two arrows pointing from the same origin in 3D space:
  - Arrow A points northeast and slightly up
  - Arrow B points northeast and slightly up (similar direction)
  - Arrow C points straight down (completely different direction)

Cosine similarity measures the ANGLE between the arrows:
  - A and B → small angle → cosine ≈ 0.95 (very similar)
  - A and C → large angle → cosine ≈ 0.10 (very different)

Now extend this to 384 dimensions instead of 3:
  - "How to rollback a deployment?" → arrow pointing in some direction
  - "kubectl rollout undo deployment" → arrow pointing in nearly the same direction
  - "Italian pasta recipes" → arrow pointing in a completely different direction

Cosine similarity ranges from -1 to 1 for general vectors, but since
our embeddings are normalized (non-negative), scores are typically 0 to 1:
  0.0 = completely unrelated
  0.5 = somewhat related
  0.7+ = strongly related
  1.0 = identical meaning

==========================================================================
WHY RETRIEVE top_k=20 NOT JUST 3?
==========================================================================
The retrieval pipeline has TWO stages:

  Stage 1 (THIS FILE): Semantic search retrieves top 20 candidates
    - Fast but imperfect — bi-encoder encodes query and chunks independently
    - May include some irrelevant results
    - May miss some relevant results ranked at position 21+

  Stage 2 (LATER — reranker): Cross-encoder rescores top 20 → picks top 5
    - Slow but accurate — processes (query, chunk) PAIRS together
    - Sees the interaction between query and chunk text
    - Much better at judging relevance

Getting 20 candidates gives the reranker enough material to find the
truly best 3-5 chunks. If we only retrieved 3, we'd miss good chunks
that the bi-encoder ranked at positions 4-20.

==========================================================================
WHY THE SAME MODEL FOR QUERY AND CHUNKS?
==========================================================================
Query embedding and chunk embedding MUST use the same model because:
  - Each model creates its own "coordinate system" in 384-D space
  - "kubectl rollback" might be [0.2, -0.5, ...] in Model A
    but [0.8, 0.1, ...] in Model B
  - Cosine similarity only works when both vectors are in the SAME space

If you embed chunks with Model A and queries with Model B, the search
results would be random noise — the coordinates wouldn't be comparable.
"""

import logging

from django.conf import settings
from qdrant_client import QdrantClient
from qdrant_client.http import models as qdrant_models
from apps.ingestion.github_metadata import extract_github_result_fields

logger = logging.getLogger(__name__)


class SemanticSearchEngine:
    """
    Performs semantic (meaning-based) search using Qdrant vector similarity.

    Usage:
        engine = SemanticSearchEngine()
        results = engine.search("How to rollback a deployment?")
        # Returns list of dicts with chunk_text, document_title, semantic_score, etc.
    """

    def __init__(self):
        """
        Initialize with the SAME embedding model used during ingestion
        and a Qdrant client connection.
        """
        # Lazy import to avoid circular imports and heavy model loading
        # until actually needed. The EmbeddingGenerator uses a singleton
        # internally, so this is cheap after the first call.
        from apps.ingestion.embedder import EmbeddingGenerator

        self.embedder = EmbeddingGenerator()
        self.client = QdrantClient(
            host=getattr(settings, 'QDRANT_HOST', 'localhost'),
            port=getattr(settings, 'QDRANT_PORT', 6333),
            api_key=getattr(settings, 'QDRANT_API_KEY', '') or None,
        )
        self.collection_name = getattr(
            settings, 'QDRANT_COLLECTION_NAME', 'engineering_docs'
        )
        logger.info("SemanticSearchEngine initialized")

    def _build_qdrant_filter(self, filters: dict | None) -> qdrant_models.Filter | None:
        """
        Convert a simple filter dict into a Qdrant Filter object.

        Supported filter keys:
          - team_owner: "SRE" → only chunks from the SRE team
          - doc_category: "runbook" → only runbook chunks
          - source_type: "pdf" → only chunks from PDFs

        These correspond to the payload fields we stored during ingestion.
        Qdrant applies these BEFORE the vector similarity search, which
        makes filtering extremely fast (no post-filtering).

        Args:
            filters: Dict like {"team_owner": "SRE", "doc_category": "runbook"}

        Returns:
            Qdrant Filter object, or None if no filters.
        """
        if not filters:
            return None

        conditions = []
        excluded_source_type = None
        excluded_file_type = None

        # Map our simple filter keys to Qdrant FieldCondition objects
        for key in ('team_owner', 'doc_category', 'source_type', 'file_type'):
            if key in filters and filters[key]:
                conditions.append(
                    qdrant_models.FieldCondition(
                        key=key,
                        match=qdrant_models.MatchValue(value=filters[key]),
                    )
                )
        if filters.get('exclude_source_type'):
            excluded_source_type = filters['exclude_source_type']
        if filters.get('exclude_file_type'):
            excluded_file_type = filters['exclude_file_type']

        if not conditions and not excluded_source_type and not excluded_file_type:
            return None

        # "must" = AND logic. All conditions must match.
        # For OR logic, you'd use "should" instead.
        filter_kwargs = {'must': conditions}
        must_not = []
        if excluded_source_type:
            must_not.append(
                qdrant_models.FieldCondition(
                    key='source_type',
                    match=qdrant_models.MatchValue(value=excluded_source_type),
                )
            )
        if excluded_file_type:
            must_not.append(
                qdrant_models.FieldCondition(
                    key='file_type',
                    match=qdrant_models.MatchValue(value=excluded_file_type),
                )
            )
        if must_not:
            filter_kwargs['must_not'] = must_not
        return qdrant_models.Filter(**filter_kwargs)

    def search(
        self,
        query: str,
        top_k: int = 20,
        filters: dict | None = None,
    ) -> list[dict]:
        """
        Perform semantic search: embed the query → find nearest vectors in Qdrant.

        Args:
            query: Natural language search query from the user.
            top_k: Number of results to return (default 20 for reranker input).
            filters: Optional dict to restrict results by team/category/type.

        Returns:
            List of result dicts, sorted by descending semantic_score:
            [
                {
                    "chunk_id": "uuid-from-postgres-or-None",
                    "chunk_text": "The actual chunk text...",
                    "document_id": "uuid-string",
                    "document_title": "Kubernetes Runbook",
                    "team_owner": "Platform",
                    "doc_category": "runbook",
                    "source_type": "markdown",
                    "semantic_score": 0.82,
                    "chunk_index": 3,
                    "qdrant_point_id": "uuid-string"
                },
                ...
            ]
        """
        if not query or not query.strip():
            logger.warning("Empty query provided for semantic search")
            return []

        # -----------------------------------------------------------------
        # STEP 1: Embed the query using the SAME model as ingestion
        # -----------------------------------------------------------------
        # The query becomes a 384-dim vector in the same "coordinate system"
        # as the stored chunk vectors. This makes cosine similarity meaningful.
        logger.info(f"Semantic search: \"{query[:80]}...\"")
        query_vector = self.embedder.generate_embedding(query)

        # -----------------------------------------------------------------
        # STEP 2: Build Qdrant filter (if provided)
        # -----------------------------------------------------------------
        qdrant_filter = self._build_qdrant_filter(filters)

        # -----------------------------------------------------------------
        # STEP 3: Query Qdrant for nearest vectors
        # -----------------------------------------------------------------
        # client.search() does:
        #   1. Takes the query_vector
        #   2. Computes cosine similarity against ALL vectors in the collection
        #      (optimized internally with HNSW index — not brute force)
        #   3. Returns the top `limit` most similar points
        #   4. Includes their payloads (chunk_text, document_title, etc.)
        #
        # with_payload=True → include the metadata we stored during ingestion.
        # Without it, we'd only get point IDs and scores — useless.
        search_results = self.client.search(
            collection_name=self.collection_name,
            query_vector=query_vector,
            limit=top_k,
            query_filter=qdrant_filter,
            with_payload=True,
        )

        logger.info(f"Qdrant returned {len(search_results)} results")

        # -----------------------------------------------------------------
        # STEP 4: Enrich results with PostgreSQL data
        # -----------------------------------------------------------------
        # WHY also fetch from PostgreSQL?
        # The Qdrant payload has the essentials (chunk_text, document_title),
        # but PostgreSQL has the canonical Chunk record with:
        #   - chunk.id (the actual PostgreSQL primary key UUID)
        #   - Full relational data (document FK, etc.)
        # We look up by qdrant_point_id to link the two databases.
        from apps.ingestion.models import Chunk

        # Batch-fetch all matching chunks in ONE query (not N queries).
        qdrant_point_ids = [hit.id for hit in search_results]
        chunk_map = {}
        if qdrant_point_ids:
            chunks_qs = Chunk.objects.filter(
                qdrant_point_id__in=qdrant_point_ids
            ).select_related('document')
            chunk_map = {c.qdrant_point_id: c for c in chunks_qs}

        # -----------------------------------------------------------------
        # STEP 5: Build the response list
        # -----------------------------------------------------------------
        results = []
        for hit in search_results:
            payload = hit.payload or {}
            pg_chunk = chunk_map.get(hit.id)
            metadata = payload.get('metadata') or (pg_chunk.metadata if pg_chunk else {}) or {}
            result = {
                'chunk_id': str(pg_chunk.id) if pg_chunk else None,
                'chunk_text': payload.get('chunk_text', ''),
                'document_id': payload.get('document_id', ''),
                'document_title': payload.get('document_title', ''),
                'team_owner': payload.get('team_owner', ''),
                'doc_category': payload.get('doc_category', ''),
                'source_type': payload.get('source_type', ''),
                'semantic_score': round(hit.score, 4),
                'chunk_index': payload.get('chunk_index', 0),
                'qdrant_point_id': str(hit.id),
                'page_primary': payload.get('page_primary'),
                'page_numbers': payload.get('page_numbers', []),
                'section_heading': payload.get('section_heading'),
                'metadata': metadata,
                'code_type': metadata.get('code_type'),
                'language': metadata.get('language'),
                'function_name': metadata.get('function_name', ''),
            }
            result.update(
                extract_github_result_fields(
                    source_type=result['source_type'],
                    document_title=result['document_title'],
                    metadata={
                        **metadata,
                        'repo_name': payload.get('repo_name') or metadata.get('repo_name'),
                        'branch': payload.get('branch') or metadata.get('branch'),
                        'file_path': payload.get('file_path') or metadata.get('file_path'),
                        'file_name': payload.get('file_name') or metadata.get('file_name'),
                        'file_extension': payload.get('file_extension') or metadata.get('file_extension'),
                        'file_type': payload.get('file_type') or metadata.get('file_type'),
                        'github_url': payload.get('github_url') or metadata.get('github_url'),
                        'start_line': payload.get('start_line', metadata.get('start_line')),
                        'end_line': payload.get('end_line', metadata.get('end_line')),
                    },
                    source_url=(pg_chunk.document.source_url if pg_chunk else payload.get('github_url')),
                )
            )
            results.append(result)

        logger.info(
            f"Semantic search complete: {len(results)} results, "
            f"top score: {results[0]['semantic_score'] if results else 0}"
        )
        return results
