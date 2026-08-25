"""
QdrantService — Interface for storing and managing vectors in Qdrant.

==========================================================================
WHAT IS QDRANT?
==========================================================================
Qdrant is a vector database — it stores high-dimensional vectors (our
384-float embeddings) and finds the most similar ones for a given query.

Think of it as:
  PostgreSQL stores TEXT (rows and columns)
  Qdrant stores VECTORS (points in 384-dimensional space)

When a user searches "How to rollback a deployment?":
  1. The query is embedded into a 384-dim vector
  2. Qdrant finds the 5 closest stored vectors (nearest neighbors)
  3. We look up the corresponding text chunks in PostgreSQL

==========================================================================
KEY QDRANT CONCEPTS
==========================================================================
  Collection = like a SQL table. All vectors must have the same dimension.
  Point = like a SQL row. Contains:
    - id: Unique identifier (we use UUID strings)
    - vector: The 384-float embedding
    - payload: Arbitrary JSON metadata (chunk text, document info, etc.)
  Upsert = INSERT + UPDATE. If the point ID exists, update it. Otherwise, insert it.
  Filter = like SQL WHERE. Search only within specific payload values.

==========================================================================
QDRANT DATA STRUCTURE FOR ONE CHUNK
==========================================================================
Here's exactly what gets stored for a single chunk:

  Point {
    id: "a1b2c3d4-e5f6-7890-abcd-ef1234567890",   ← UUID string
    vector: [0.023, -0.156, 0.089, ..., 0.041],     ← 384 floats
    payload: {
      "chunk_text": "To rollback, run kubectl rollout undo...",
      "chunk_index": 3,
      "document_id": "f9e8d7c6-b5a4-3210-fedc-ba0987654321",
      "document_title": "Kubernetes Deployment Runbook",
      "team_owner": "Platform Engineering",
      "doc_category": "runbook",
      "source_type": "pdf"
    }
  }

WHY store metadata in the payload?
  - After Qdrant finds the nearest vectors, we need to know which
    document and chunk they belong to
  - Payload filters let us restrict search to specific teams or categories
    (e.g., "search only in runbooks" or "only SRE team documents")
  - document_title is denormalized (also in PostgreSQL) for fast display
    in search results without a second database lookup
"""

import logging
import uuid as uuid_lib

from django.conf import settings
from qdrant_client import QdrantClient
from qdrant_client.http import models as qdrant_models
from apps.ingestion.github_metadata import extract_github_result_fields

logger = logging.getLogger(__name__)


class QdrantService:
    """
    Manages vector storage in Qdrant for the RAG pipeline.

    Usage:
        qdrant = QdrantService()
        qdrant.create_collection("engineering_docs")
        qdrant.upsert_chunks(chunks_with_embeddings)
    """

    def __init__(self):
        """
        Connect to the Qdrant instance.

        Reads host and port from Django settings (set via .env).
        The connection is lightweight — Qdrant uses HTTP/gRPC,
        so no persistent socket is held open.
        """
        self.host = getattr(settings, 'QDRANT_HOST', 'localhost')
        self.port = getattr(settings, 'QDRANT_PORT', 6333)
        self.api_key = getattr(settings, 'QDRANT_API_KEY', '') or None
        self.collection_name = getattr(
            settings, 'QDRANT_COLLECTION_NAME', 'engineering_docs'
        )
        self.dimension = getattr(settings, 'EMBEDDING_DIMENSION', 384)

        self.client = QdrantClient(host=self.host, port=self.port, api_key=self.api_key)
        logger.info(f"QdrantService connected to {self.host}:{self.port}")

    def create_collection(self, collection_name: str | None = None) -> bool:
        """
        Create a Qdrant collection if it doesn't already exist.

        A COLLECTION in Qdrant is like a TABLE in PostgreSQL:
          - All vectors in a collection must have the same dimensionality
          - Each collection has its own index for fast similarity search
          - You can have multiple collections for different use cases

        Args:
            collection_name: Name for the collection.
                             Defaults to settings.QDRANT_COLLECTION_NAME.

        Returns:
            True if collection was created, False if it already existed.

        Vector Config:
          - size=384: Must match the embedding model's output dimension.
            If you switch to a 768-dim model, you must recreate the collection.
          - distance=COSINE: Measures similarity by the angle between vectors.
            Cosine similarity ignores vector magnitude (length), focusing
            only on direction. Two vectors pointing the same "direction"
            in 384-D space have high similarity, regardless of their length.

            Other options:
              - EUCLID: Straight-line distance. Sensitive to vector magnitude.
              - DOT: Dot product. Fastest, but requires normalized vectors.
            We use COSINE because our embeddings are already normalized,
            and it's the most intuitive similarity metric.
        """
        collection_name = collection_name or self.collection_name

        # Check if collection already exists
        existing = [c.name for c in self.client.get_collections().collections]
        if collection_name in existing:
            logger.info(f"Collection '{collection_name}' already exists")
            return False

        # Create the collection with vector configuration
        self.client.create_collection(
            collection_name=collection_name,
            vectors_config=qdrant_models.VectorParams(
                size=self.dimension,          # 384 floats per vector
                distance=qdrant_models.Distance.COSINE,  # Similarity metric
            ),
        )

        logger.info(
            f"Created Qdrant collection: '{collection_name}' "
            f"(dim={self.dimension}, distance=COSINE)"
        )
        return True

    def upsert_chunks(
        self,
        chunks_with_embeddings: list[dict],
        collection_name: str | None = None,
    ) -> list[str]:
        """
        Store chunks with their embeddings in Qdrant.

        UPSERT = INSERT + UPDATE:
          - If a point with the given ID doesn't exist → INSERT it
          - If a point with the given ID already exists → UPDATE it
          This is idempotent — running it twice with the same data is safe.
          It's critical for re-indexing: delete old chunks, upsert new ones.

        Args:
            chunks_with_embeddings: List of dicts, each containing:
                - qdrant_point_id (str): UUID for this point
                - embedding (list[float]): 384-dim vector
                - chunk_text (str): The actual text content
                - chunk_index (int): Position in document
                - document_id (str): Parent document UUID
                - document_title (str): For display in search results
                - team_owner (str): For payload filtering
                - doc_category (str): For payload filtering
                - source_type (str): For payload filtering
            collection_name: Target collection. Defaults to settings value.

        Returns:
            List of qdrant_point_id strings that were stored.
        """
        collection_name = collection_name or self.collection_name

        if not chunks_with_embeddings:
            logger.warning("No chunks to upsert")
            return []

        # Build Qdrant PointStruct objects
        points = []
        point_ids = []

        for chunk in chunks_with_embeddings:
            point_id = chunk['qdrant_point_id']
            point_ids.append(point_id)

            # PAYLOAD is the metadata stored alongside the vector.
            # When Qdrant returns search results, it includes the payload,
            # so we can display chunk text and document info without
            # hitting PostgreSQL for every result.
            payload = {
                'chunk_text': chunk['chunk_text'],
                'chunk_index': chunk['chunk_index'],
                'document_id': chunk['document_id'],
                'document_title': chunk.get('document_title', ''),
                'team_owner': chunk.get('team_owner', ''),
                'doc_category': chunk.get('doc_category', ''),
                'source_type': chunk.get('source_type', ''),
                'page_numbers': chunk.get('page_numbers', []),
                'page_primary': chunk.get('page_primary'),
                'section_heading': chunk.get('section_heading'),
                'char_start': chunk.get('char_start'),
                'char_end': chunk.get('char_end'),
                'metadata': chunk.get('metadata', {}),
            }
            payload.update(
                extract_github_result_fields(
                    source_type=chunk.get('source_type', ''),
                    document_title=chunk.get('document_title', ''),
                    metadata=chunk.get('metadata', {}),
                    source_url=chunk.get('github_url'),
                )
            )

            points.append(
                qdrant_models.PointStruct(
                    id=point_id,
                    vector=chunk['embedding'],
                    payload=payload,
                )
            )

        # Batch upsert — Qdrant handles batching internally.
        # For very large uploads (10,000+ points), you'd batch in groups
        # of 100-500 to avoid timeouts. For our use case (typically
        # 50-200 chunks per document), a single upsert is fine.
        self.client.upsert(
            collection_name=collection_name,
            points=points,
        )

        logger.info(
            f"Upserted {len(points)} chunks to Qdrant collection '{collection_name}'"
        )
        return point_ids

    @staticmethod
    def generate_point_id() -> str:
        return str(uuid_lib.uuid4())

    def delete_document_chunks(
        self,
        document_id: str,
        collection_name: str | None = None,
    ) -> int:
        """
        Delete all chunks belonging to a specific document from Qdrant.

        WHY we need this:
          1. Document re-indexing: If a document is updated, we delete
             the old chunks and insert new ones.
          2. Document deletion: When a user deletes a document from the
             platform, we must also remove its vectors from Qdrant.
             Otherwise, search results would include chunks from
             deleted documents (ghost results).

        Uses PAYLOAD FILTER: We stored document_id in the payload, so
        we can delete all points where payload.document_id matches.
        This is like: DELETE FROM qdrant WHERE payload.document_id = 'uuid'

        Args:
            document_id: UUID string of the document to remove.
            collection_name: Target collection. Defaults to settings value.

        Returns:
            Number of points deleted (estimated, as Qdrant doesn't
            return exact count for delete operations).
        """
        collection_name = collection_name or self.collection_name

        # Count points before deletion for logging
        count_before = self.client.count(
            collection_name=collection_name,
            count_filter=qdrant_models.Filter(
                must=[
                    qdrant_models.FieldCondition(
                        key="document_id",
                        match=qdrant_models.MatchValue(value=str(document_id)),
                    )
                ]
            ),
        ).count

        if count_before == 0:
            logger.info(f"No chunks found in Qdrant for document {document_id}")
            return 0

        # Delete using payload filter
        self.client.delete(
            collection_name=collection_name,
            points_selector=qdrant_models.FilterSelector(
                filter=qdrant_models.Filter(
                    must=[
                        qdrant_models.FieldCondition(
                            key="document_id",
                            match=qdrant_models.MatchValue(
                                value=str(document_id)
                            ),
                        )
                    ]
                )
            ),
        )

        logger.info(
            f"Deleted {count_before} chunks from Qdrant for document {document_id}"
        )
        return count_before

    def collection_info(self, collection_name: str | None = None) -> dict:
        """
        Get information about a collection (point count, config, etc.).

        Useful for health checks and debugging.
        """
        collection_name = collection_name or self.collection_name
        try:
            info = self.client.get_collection(collection_name)
            return {
                'name': collection_name,
                'points_count': info.points_count,
                'vectors_count': info.vectors_count,
                'status': str(info.status),
            }
        except Exception as e:
            return {'name': collection_name, 'error': str(e)}
