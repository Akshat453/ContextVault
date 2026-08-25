"""
IngestionPipeline — The ORCHESTRATOR that connects all ingestion components.

==========================================================================
WHAT THIS FILE DOES
==========================================================================
This is the single entry point for processing a document end-to-end.
When a document is uploaded, the system calls:

    pipeline = IngestionPipeline()
    result = pipeline.process_document(document_id)

And the pipeline handles EVERYTHING:
  Step 1:  Fetch document metadata from PostgreSQL
  Step 2:  Update status to "processing"
  Step 3:  Extract text using the right loader (PDF/Markdown/etc.)
  Step 4:  Split text into chunks
  Step 5:  Generate embeddings for each chunk
  Step 6:  Store vectors in Qdrant
  Step 7:  Create Chunk records in PostgreSQL
  Step 8:  Update document status to "indexed"

If ANY step fails, the pipeline:
  - Catches the exception
  - Sets document status to "failed"
  - Stores the error message for debugging
  - Returns a summary with the error

==========================================================================
THE DOCUMENT'S JOURNEY (PLAIN ENGLISH)
==========================================================================
Imagine you're a PDF file called "k8s-runbook.pdf":

  1. You get uploaded → a Document record is created with status="queued"
  2. The pipeline picks you up → status becomes "processing"
  3. PyMuPDF opens you page by page, extracts your text
     (if you have diagrams, EasyOCR reads those too)
  4. Your 10 pages of text get split into ~20 chunks of ~500 chars each
  5. Each chunk is fed through the MiniLM neural network → 384 numbers come out
  6. Those 20 vectors (each 384 numbers) get stored in Qdrant
  7. 20 Chunk records get created in PostgreSQL (linking to your Document)
  8. Your Document record gets updated: status="indexed", chunk_count=20

  Now when someone asks "How to rollback a deployment?":
  → Their question becomes a vector
  → Qdrant finds YOUR chunks as the most similar
  → The LLM reads YOUR text and generates an answer citing YOU
"""

import logging
import time
import traceback
import uuid as uuid_lib

from django.utils import timezone
from apps.core.cache_utils import invalidate_document_query_caches
from apps.ingestion.github_metadata import extract_github_result_fields

logger = logging.getLogger(__name__)


class IngestionPipeline:
    """
    Orchestrates the complete document ingestion flow:
    Load → Chunk → Embed → Store (Qdrant + PostgreSQL)

    Usage:
        pipeline = IngestionPipeline()
        result = pipeline.process_document("document-uuid-string")
    """

    def __init__(self):
        """
        Initialize all pipeline components.

        Each component is initialized once and reused for all documents.
        This is important because:
          - EmbeddingGenerator loads an 80MB model (slow to re-initialize)
          - QdrantService establishes a connection (should be reused)
          - DocumentChunker creates a text splitter (lightweight, but why recreate?)
        """
        from .chunker import DocumentChunker
        from .embedder import EmbeddingGenerator
        from .qdrant_service import QdrantService

        self.chunker = DocumentChunker()
        self.embedder = EmbeddingGenerator()
        self.qdrant = QdrantService()

        # Ensure the Qdrant collection exists
        self.qdrant.create_collection()

        logger.info("IngestionPipeline initialized — all components ready")

    def process_document(self, document_id: str) -> dict:
        """
        Process a single document through the complete ingestion pipeline.

        Args:
            document_id: UUID string of the Document record in PostgreSQL.

        Returns:
            dict with:
                - document_id (str): Echo of input
                - status (str): "indexed" or "failed"
                - chunk_count (int): Number of chunks created
                - processing_time_ms (int): Total time in milliseconds
                - error (str | None): Error message if failed
        """
        start_time = time.time()

        # Import Django models here (not at module level) to avoid
        # circular imports and to ensure Django is fully set up.
        from apps.documents.models import Document
        from apps.ingestion.models import Chunk

        try:
            # =================================================================
            # STEP 1: Fetch the Document from PostgreSQL
            # =================================================================
            # This is our starting point — we need the file_path and
            # source_type to know which loader to use.
            logger.info(f"Pipeline starting for document: {document_id}")

            try:
                document = Document.objects.get(id=document_id)
            except Document.DoesNotExist:
                raise ValueError(f"Document not found: {document_id}")

            logger.info(
                f"Step 1: Fetched document '{document.title}' "
                f"(type={document.source_type}, path={document.file_path})"
            )

            # =================================================================
            # STEP 2: Update status to "processing"
            # =================================================================
            # WHY update status? So the frontend can show a spinner/progress bar.
            # If the system crashes mid-pipeline, status stays "processing"
            # which tells us it needs to be retried.
            document.status = 'processing'
            document.error_message = ''  # Clear any previous error
            document.save(update_fields=['status', 'error_message', 'updated_at'])
            logger.info("Step 2: Status updated to 'processing'")

            # =================================================================
            # STEP 3: Extract text using the right loader
            # =================================================================
            # The loader_factory routes to the right extractor based on
            # source_type: PDF → pdf_loader, Markdown → markdown_loader, etc.
            from .loaders.loader_factory import load_document

            extraction_result = load_document(
                file_path=document.file_path,
                source_type=document.source_type,
                document_metadata=document.metadata or {},
            )
            extracted_text = extraction_result['text']

            if not extracted_text or not extracted_text.strip():
                raise ValueError(
                    f"No text extracted from document '{document.title}'. "
                    f"The file may be empty or contain only images."
                )

            logger.info(
                f"Step 3: Extracted {len(extracted_text)} chars "
                f"(method: {extraction_result['extraction_method']})"
            )

            # =================================================================
            # STEP 4: Split text into chunks
            # =================================================================
            chunks = self.chunker.chunk_text(
                text=extracted_text,
                document_id=str(document.id),
                metadata={**extraction_result, 'source_type': document.source_type}
            )

            if not chunks:
                raise ValueError(
                    f"Chunking produced 0 chunks for document '{document.title}'. "
                    f"The extracted text may be too short."
                )

            logger.info(f"Step 4: Created {len(chunks)} chunks")

            # =================================================================
            # STEP 5: Generate embeddings for each chunk
            # =================================================================
            # Batch embedding is ~10x faster than one-by-one.
            # For 50 chunks, this takes ~0.5 seconds on CPU.
            chunk_texts = [c['chunk_text'] for c in chunks]
            embeddings = self.embedder.generate_batch_embeddings(chunk_texts)

            logger.info(f"Step 5: Generated {len(embeddings)} embeddings")

            # =================================================================
            # STEP 6: Prepare data and store vectors in Qdrant
            # =================================================================
            # Each chunk needs a unique qdrant_point_id — a UUID that links
            # the Qdrant vector to the PostgreSQL Chunk record.
            chunks_with_embeddings = []
            for chunk, embedding in zip(chunks, embeddings):
                point_id = str(uuid_lib.uuid4())
                chunk['qdrant_point_id'] = point_id
                chunk['embedding'] = embedding

                chunks_with_embeddings.append({
                    'qdrant_point_id': point_id,
                    'embedding': embedding,
                    'chunk_text': chunk['chunk_text'],
                    'chunk_index': chunk['chunk_index'],
                    'document_id': str(document.id),
                    'document_title': document.title,
                    'team_owner': document.team_owner,
                    'doc_category': document.doc_category,
                    'source_type': document.source_type,
                    'page_numbers': chunk.get('page_numbers', []),
                    'page_primary': chunk.get('page_primary'),
                    'section_heading': chunk.get('section_heading'),
                    'char_start': chunk.get('char_start_in_doc'),
                    'char_end': chunk.get('char_end_in_doc'),
                    'metadata': chunk.get('metadata', {}),
                })
                chunks_with_embeddings[-1].update(
                    extract_github_result_fields(
                        source_type=document.source_type,
                        document_title=document.title,
                        metadata=chunk.get('metadata', {}),
                        source_url=document.source_url,
                    )
                )

            # First, delete any existing chunks for this document
            # (handles re-indexing case)
            self.qdrant.delete_document_chunks(str(document.id))

            # Upsert new chunks into Qdrant
            stored_ids = self.qdrant.upsert_chunks(chunks_with_embeddings)
            logger.info(f"Step 6: Stored {len(stored_ids)} vectors in Qdrant")

            # =================================================================
            # STEP 7: Create Chunk records in PostgreSQL
            # =================================================================
            # WHY store chunks in BOTH Qdrant AND PostgreSQL?
            # - Qdrant stores the VECTOR (for similarity search)
            # - PostgreSQL stores the TEXT + METADATA (for display, audit)
            # - The qdrant_point_id links them together
            #
            # When a user searches:
            #   1. Qdrant returns point_ids of the most similar vectors
            #   2. We look up those point_ids in PostgreSQL to get the text
            #      (or we use the payload from Qdrant directly — both work)

            # Delete existing chunks for this document (re-indexing)
            Chunk.objects.filter(document=document).delete()

            # Bulk create new chunks — much faster than creating one by one.
            # bulk_create() does a single INSERT with all rows, not N inserts.
            chunk_objects = [
                Chunk(
                    document=document,
                    chunk_text=chunk['chunk_text'],
                    chunk_index=chunk['chunk_index'],
                    token_count=chunk['token_count'],
                    qdrant_point_id=chunk['qdrant_point_id'],
                    page_numbers=chunk.get('page_numbers', []),
                    page_primary=chunk.get('page_primary'),
                    section_heading=chunk.get('section_heading'),
                    char_start=chunk.get('char_start_in_doc'),
                    char_end=chunk.get('char_end_in_doc'),
                    metadata=chunk.get('metadata', {}),
                )
                for chunk in chunks
            ]
            Chunk.objects.bulk_create(chunk_objects)

            # Populate search_vector for BM25 full-text search.
            # Django's bulk_create doesn't support SearchVector expressions,
            # so we use a single raw SQL UPDATE after insertion.
            # This computes to_tsvector('english', chunk_text) for all chunks
            # of this document in one shot — efficient even for 100+ chunks.
            from django.db import connection
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE chunks
                    SET search_vector = to_tsvector('english', chunk_text)
                    WHERE document_id = %s
                      AND search_vector IS NULL
                    """,
                    [str(document.id)]
                )
            logger.info(f"Step 7: Created {len(chunk_objects)} Chunk records in PostgreSQL (with search vectors)")

            # =================================================================
            # STEP 8: Update Document status to "indexed"
            # =================================================================
            document.metadata = {
                **(document.metadata or {}),
                'extraction': extraction_result.get('metadata', {}),
            }
            document.status = 'indexed'
            document.chunk_count = len(chunks)
            document.last_indexed_at = timezone.now()
            document.save(
                update_fields=[
                    'metadata',
                    'status',
                    'chunk_count',
                    'last_indexed_at',
                    'updated_at',
                ]
            )
            invalidated_cache_keys = invalidate_document_query_caches(str(document.id))

            processing_time_ms = int((time.time() - start_time) * 1000)
            logger.info(
                f"Step 8: Document '{document.title}' indexed successfully — "
                f"{len(chunks)} chunks, {processing_time_ms}ms, "
                f"invalidated_query_caches={invalidated_cache_keys}"
            )

            return {
                'document_id': str(document.id),
                'title': document.title,
                'status': 'indexed',
                'chunk_count': len(chunks),
                'processing_time_ms': processing_time_ms,
                'error': None,
            }

        except Exception as e:
            # =================================================================
            # ERROR HANDLING: Update status to "failed"
            # =================================================================
            processing_time_ms = int((time.time() - start_time) * 1000)
            error_msg = f"{type(e).__name__}: {str(e)}"
            logger.error(f"Pipeline FAILED for document {document_id}: {error_msg}")
            logger.debug(traceback.format_exc())

            # Try to update the document status to "failed"
            try:
                from apps.documents.models import Document
                doc = Document.objects.get(id=document_id)
                doc.status = 'failed'
                doc.error_message = error_msg
                doc.save(update_fields=['status', 'error_message', 'updated_at'])
            except Exception:
                logger.error(f"Could not update document status to 'failed'")

            return {
                'document_id': str(document_id),
                'title': '',
                'status': 'failed',
                'chunk_count': 0,
                'processing_time_ms': processing_time_ms,
                'error': error_msg,
            }
