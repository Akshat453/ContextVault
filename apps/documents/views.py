"""
Document API Views — REST endpoints for document management.

==========================================================================
ENDPOINT OVERVIEW
==========================================================================
  POST   /api/documents/upload/     → Upload and ingest a document
  GET    /api/documents/            → List all documents (with filters)
  GET    /api/documents/{id}/       → Get details of one document + chunks
  DELETE /api/documents/{id}/       → Delete document from PostgreSQL + Qdrant

==========================================================================
WHY THESE HTTP METHODS?
==========================================================================
  POST   → Creating a new resource (upload creates a Document)
  GET    → Reading resources (safe, no side effects)
  DELETE → Removing a resource (destructive, requires the exact resource ID)

We don't have PUT/PATCH because documents aren't editable — if content
changes, you delete and re-upload. This is simpler and avoids partial
re-indexing complexity.

==========================================================================
SYNC vs ASYNC INGESTION
==========================================================================
Currently, process_document() runs SYNCHRONOUSLY inside the upload view.
This means the HTTP request blocks until ingestion completes (~5-30 seconds).

For production:
  - Move ingestion to a Celery background task
  - Return status="queued" immediately (HTTP 202 Accepted)
  - Frontend polls GET /api/documents/{id}/ to check status
  - When status changes to "indexed", show the result

For this phase (development), sync is fine because:
  - Simpler to debug (errors appear in the response immediately)
  - No need for Celery/Redis infrastructure yet
  - Documents are small in development
"""

import logging
import os
import uuid as uuid_lib
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import status
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Document
from .serializers import DocumentSerializer
from .validators import validate_file_type, validate_file_size
from apps.ingestion.models import Chunk

logger = logging.getLogger(__name__)


def _build_document_file_url(document: Document) -> str | None:
    """Return a browser-usable media URL for the stored document path."""
    if not document.file_path:
        return None

    normalized_path = document.file_path.replace('\\', '/').lstrip('/')
    if normalized_path.startswith('media/'):
        return f"/{normalized_path}"
    return f"{settings.MEDIA_URL.rstrip('/')}/{normalized_path}"


def _resolve_document_file_path(document: Document) -> Path | None:
    """Resolve a document's stored file_path to an actual file on disk."""
    if not document.file_path:
        return None

    raw_path = Path(document.file_path)
    candidates = []

    if raw_path.is_absolute():
        candidates.append(raw_path)
    else:
        candidates.extend([
            Path(settings.BASE_DIR) / raw_path,
            Path(settings.MEDIA_ROOT) / raw_path,
            Path(settings.MEDIA_ROOT) / raw_path.name,
        ])

    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def _normalize_search_text(text: str) -> str:
    return ' '.join((text or '').split())


def _build_highlight_candidates(page_text: str, overlap_text: str) -> list[str]:
    """
    Generate longest-first search candidates for PDF text matching.

    PyMuPDF's `search_for()` works best with reasonably sized phrases, so we
    try the overlap text itself and then progressively shorter windows.
    """
    candidates: list[str] = []

    normalized_overlap = _normalize_search_text(overlap_text)
    normalized_page = _normalize_search_text(page_text)

    for candidate in (normalized_overlap, normalized_page):
        if candidate and len(candidate) >= 12 and candidate not in candidates:
            candidates.append(candidate[:220])

    words = normalized_overlap.split()
    if len(words) >= 4:
        window_sizes = [min(len(words), 24), min(len(words), 16), min(len(words), 10), 6]
        for size in window_sizes:
            if size < 4:
                continue
            for start_idx in range(0, max(len(words) - size + 1, 1), max(size // 2, 1)):
                candidate = ' '.join(words[start_idx:start_idx + size]).strip()
                if len(candidate) >= 12 and candidate not in candidates:
                    candidates.append(candidate)
                if len(candidates) >= 8:
                    return candidates

    return candidates


def _locate_pdf_highlights(file_path: Path, page_number: int, page_text: str, overlap_text: str) -> tuple[list[dict], str | None]:
    """Locate rectangles for a cited excerpt on a PDF page, when possible."""
    if not page_text or not overlap_text:
        return [], None

    try:
        import fitz

        with fitz.open(file_path) as pdf_doc:
            page_index = page_number - 1
            if page_index < 0 or page_index >= len(pdf_doc):
                return [], None

            page = pdf_doc.load_page(page_index)
            page_rect = page.rect

            for candidate in _build_highlight_candidates(page_text, overlap_text):
                try:
                    matches = page.search_for(candidate)
                except Exception:
                    matches = []

                if not matches:
                    continue

                boxes = []
                for rect in matches:
                    boxes.append({
                        'x0': round(rect.x0, 2),
                        'y0': round(rect.y0, 2),
                        'x1': round(rect.x1, 2),
                        'y1': round(rect.y1, 2),
                        'width_pct': round((rect.width / page_rect.width) * 100, 2) if page_rect.width else 0,
                        'height_pct': round((rect.height / page_rect.height) * 100, 2) if page_rect.height else 0,
                        'left_pct': round((rect.x0 / page_rect.width) * 100, 2) if page_rect.width else 0,
                        'top_pct': round((rect.y0 / page_rect.height) * 100, 2) if page_rect.height else 0,
                    })

                return boxes, candidate
    except Exception as exc:
        logger.warning(
            "Unable to compute PDF highlights for page %s of %s: %s",
            page_number,
            file_path,
            exc,
        )

    return [], None


def _build_citation_focus(document: Document, page_number: int, page_data: dict, highlight_chunk_id: str | None) -> dict:
    """
    Build precise citation focus data for a page, including excerpt and boxes.
    """
    focus = {
        'chunk_id': highlight_chunk_id or '',
        'excerpt': '',
        'page_excerpt': '',
        'highlight_boxes': [],
        'matched_text': '',
        'match_strategy': None,
        'available': False,
    }

    if not highlight_chunk_id:
        return focus

    try:
        chunk = Chunk.objects.get(id=highlight_chunk_id, document=document)
    except (Chunk.DoesNotExist, ValueError):
        return focus

    page_text = page_data.get('text') or page_data.get('combined_text') or ''
    page_start = page_data.get('char_start')
    page_end = page_data.get('char_end')
    chunk_text = chunk.chunk_text or ''

    focus.update({
        'chunk_id': str(chunk.id),
        'excerpt': chunk_text,
    })

    if page_text and page_start is not None and page_end is not None and chunk.char_start is not None and chunk.char_end is not None:
        overlap_start = max(chunk.char_start, page_start)
        overlap_end = min(chunk.char_end, page_end)
        if overlap_end > overlap_start:
            relative_start = max(overlap_start - page_start, 0)
            relative_end = max(overlap_end - page_start, relative_start)
            focus['page_excerpt'] = page_text[relative_start:relative_end].strip()

    if not focus['page_excerpt']:
        focus['page_excerpt'] = chunk_text

    file_path = _resolve_document_file_path(document)
    if document.source_type == 'pdf' and file_path and focus['page_excerpt']:
        boxes, matched_text = _locate_pdf_highlights(
            file_path=file_path,
            page_number=page_number,
            page_text=page_text,
            overlap_text=focus['page_excerpt'],
        )
        focus['highlight_boxes'] = boxes
        focus['matched_text'] = matched_text or ''
        focus['match_strategy'] = 'pdf_text_search' if boxes else None
        focus['available'] = bool(boxes)

    return focus


class DocumentUploadView(APIView):
    """
    POST /api/documents/upload/

    Upload a document file and run the ingestion pipeline on it.

    Accepts multipart/form-data with:
      - file: The document file (.pdf or .md)
      - team_owner: Which engineering team owns this document (optional)
      - doc_category: Type of document — adr, runbook, postmortem, wiki, readme (optional)

    What happens step by step:
      1. Django receives the multipart request and creates an UploadedFile object
      2. We validate file type (.pdf or .md) and size (≤ 50MB)
      3. The file is saved to disk at MEDIA_ROOT/documents/
      4. A Document record is created in PostgreSQL with status="queued"
      5. The IngestionPipeline runs: extract → chunk → embed → store in Qdrant
      6. Document status becomes "indexed" (success) or "failed" (error)
      7. Response is returned with the result

    Status codes:
      201 Created     → Document uploaded and indexed successfully
      400 Bad Request → Invalid file type, file too large, or missing file
      500 Internal    → Pipeline error (extraction/chunking/embedding failed)
    """

    # Tell DRF to accept multipart file uploads.
    # Without this, DRF only accepts JSON (application/json).
    # MultiPartParser handles file + form fields together.
    # FormParser handles regular form fields without files.
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        """Handle document upload and ingestion."""

        # =====================================================================
        # STEP 1: Check that a file was provided
        # =====================================================================
        # request.FILES is a Django MultiValueDict containing uploaded files.
        # The key 'file' matches the field name in the form/curl command.
        file = request.FILES.get('file')
        if not file:
            return Response(
                {'error': 'No file provided. Send a file with the key "file".'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # =====================================================================
        # STEP 2: Validate file type and size
        # =====================================================================
        try:
            source_type = validate_file_type(file)
            validate_file_size(file)
        except DjangoValidationError as e:
            # DjangoValidationError.messages is a list of error strings
            return Response(
                {'error': e.messages[0] if e.messages else str(e)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # =====================================================================
        # STEP 3: Save the file to disk
        # =====================================================================
        # Generate a unique filename to prevent collisions.
        # "report.pdf" → "a1b2c3d4_report.pdf"
        # WHY unique prefix? Two teams might upload "runbook.pdf" —
        # without unique names, the second upload overwrites the first.
        unique_prefix = str(uuid_lib.uuid4())[:8]
        safe_filename = f"{unique_prefix}_{file.name}"
        upload_dir = os.path.join(settings.MEDIA_ROOT, 'documents')
        os.makedirs(upload_dir, exist_ok=True)
        file_path = os.path.join(upload_dir, safe_filename)

        # Write the uploaded file to disk in chunks.
        # WHY chunks? Large files (50MB) shouldn't be loaded entirely
        # into memory. file.chunks() yields ~64KB pieces.
        with open(file_path, 'wb') as destination:
            for chunk in file.chunks():
                destination.write(chunk)

        logger.info(f"File saved: {file_path} ({file.size / 1024:.1f} KB)")

        # =====================================================================
        # STEP 4: Create Document record in PostgreSQL
        # =====================================================================
        # Use the original filename as the title (user can update later).
        # Store the RELATIVE path (relative to project root) so the
        # path works regardless of deployment location.
        relative_path = os.path.relpath(file_path)

        # Read optional metadata from the form fields
        team_owner = request.data.get('team_owner', '')
        doc_category = request.data.get('doc_category', 'wiki')

        document = Document.objects.create(
            title=file.name,  # Original filename as default title
            source_type=source_type,
            file_path=relative_path,
            team_owner=team_owner,
            doc_category=doc_category,
            status='queued',
        )

        logger.info(
            f"Document created: {document.id} — '{document.title}' "
            f"(type={source_type}, team={team_owner})"
        )

        # =====================================================================
        # STEP 5: Run the ingestion pipeline (synchronous for now)
        # =====================================================================
        # TODO: In production, this should be a Celery task:
        #   from apps.ingestion.tasks import process_document_task
        #   process_document_task.delay(str(document.id))
        #   return Response({...status: "queued"}, status=202)
        try:
            from apps.ingestion.pipeline import IngestionPipeline
            pipeline = IngestionPipeline()
            result = pipeline.process_document(str(document.id))
        except Exception as e:
            logger.error(f"Pipeline initialization failed: {e}")
            document.status = 'failed'
            document.error_message = str(e)
            document.save(update_fields=['status', 'error_message', 'updated_at'])
            return Response(
                {
                    'document_id': str(document.id),
                    'title': document.title,
                    'status': 'failed',
                    'chunk_count': 0,
                    'message': f'Pipeline error: {str(e)}',
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        # =====================================================================
        # STEP 6: Return the result
        # =====================================================================
        if result['status'] == 'indexed':
            return Response(
                {
                    'document_id': str(document.id),
                    'title': document.title,
                    'status': 'indexed',
                    'chunk_count': result['chunk_count'],
                    'message': (
                        f"Document '{document.title}' uploaded and indexed "
                        f"successfully. {result['chunk_count']} chunks created."
                    ),
                },
                # 201 Created — a new resource was successfully created.
                # Not 200, because 200 means "request processed" but doesn't
                # imply a new resource. 201 is semantically correct for uploads.
                status=status.HTTP_201_CREATED,
            )
        else:
            return Response(
                {
                    'document_id': str(document.id),
                    'title': document.title,
                    'status': 'failed',
                    'chunk_count': 0,
                    'message': f"Ingestion failed: {result.get('error', 'Unknown error')}",
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class DocumentListView(APIView):
    """
    GET /api/documents/

    List all documents with optional filtering.

    Query parameters:
      ?status=indexed       → Only show indexed documents
      ?team=payments        → Only show documents from the payments team
      ?category=runbook     → Only show runbooks

    What happens step by step:
      1. Django routes the GET request to this view
      2. We start with all Document objects (ordered by -created_at)
      3. Apply any query parameter filters
      4. Serialize the queryset to JSON
      5. Return the paginated response

    Status codes:
      200 OK → Always (even if the list is empty)

    WHY GET for listing?
      GET is the standard HTTP method for retrieving resources.
      It's safe (no side effects), idempotent (calling it twice
      gives the same result), and cacheable.
    """

    def get(self, request):
        """Return filtered list of documents."""

        # Start with all documents, newest first
        queryset = Document.objects.all()

        # Apply optional filters from query parameters.
        # request.query_params is a Django QueryDict — like a dict but
        # supports multiple values for the same key.
        #
        # WHY filter in the view instead of using django-filter?
        # For 3 simple filters, explicit code is clearer than configuring
        # a FilterSet class. We'll use django-filter for complex cases.

        # Filter by status: ?status=indexed
        filter_status = request.query_params.get('status')
        if filter_status:
            queryset = queryset.filter(status=filter_status)

        # Filter by team: ?team=payments
        # Using icontains for case-insensitive partial matching.
        # "pay" matches "Payments", "payments", "Payment Processing"
        filter_team = request.query_params.get('team')
        if filter_team:
            queryset = queryset.filter(team_owner__icontains=filter_team)

        # Filter by category: ?category=runbook
        filter_category = request.query_params.get('category')
        if filter_category:
            queryset = queryset.filter(doc_category=filter_category)

        serializer = DocumentSerializer(queryset, many=True)

        return Response({
            'count': queryset.count(),
            'documents': serializer.data,
        })


class DocumentDetailView(APIView):
    """
    GET /api/documents/{id}/

    Get full details of a single document, including its chunks.

    What happens step by step:
      1. Extract the document UUID from the URL path
      2. Look up the Document in PostgreSQL
      3. If not found, return 404
      4. Serialize the document with all fields
      5. Also fetch all Chunk records for this document
      6. Include chunk previews (chunk_index + first 100 chars)
      7. Return the combined response

    Status codes:
      200 OK       → Document found
      404 Not Found → No document with that UUID

    WHY include chunk previews?
      So the frontend can show "This document was split into 15 chunks"
      with a preview of each, without loading full chunk text.
      The user can verify that chunking worked correctly.
    """

    def get(self, request, document_id):
        """Return document details with chunk previews."""

        # Look up the document — return 404 if not found
        try:
            document = Document.objects.get(id=document_id)
        except Document.DoesNotExist:
            return Response(
                {'error': f'Document not found: {document_id}'},
                status=status.HTTP_404_NOT_FOUND,
            )

        # Serialize the document
        doc_data = DocumentSerializer(document).data

        # Fetch chunks and create previews
        chunks = Chunk.objects.filter(
            document=document
        ).order_by('chunk_index').values(
            'id', 'chunk_index', 'chunk_text', 'token_count', 'qdrant_point_id'
        )

        # Build chunk preview list — full text would be too large for a
        # detail endpoint when a document has 200+ chunks.
        chunk_previews = []
        for chunk in chunks:
            preview = chunk['chunk_text'][:100]
            if len(chunk['chunk_text']) > 100:
                preview += '...'
            chunk_previews.append({
                'id': str(chunk['id']),
                'chunk_index': chunk['chunk_index'],
                'text_preview': preview,
                'token_count': chunk['token_count'],
                'qdrant_point_id': chunk['qdrant_point_id'],
            })

        doc_data['chunks'] = chunk_previews
        doc_data['total_chunks'] = len(chunk_previews)

        return Response(doc_data)


class DocumentDeleteView(APIView):
    """
    DELETE /api/documents/{id}/

    Delete a document and all its associated data from both databases.

    What happens step by step:
      1. Look up the Document in PostgreSQL
      2. Delete all vectors for this document from Qdrant
         (using payload filter on document_id)
      3. Delete the Document from PostgreSQL
         (CASCADE automatically deletes Chunk records)
      4. Optionally delete the file from disk
      5. Return confirmation

    WHY we must delete from BOTH databases:
      - PostgreSQL stores the Document and Chunk records (metadata)
      - Qdrant stores the embedding vectors (for search)
      - If we only delete from PostgreSQL, the vectors remain in Qdrant
        and search results would point to non-existent documents (ghost results)
      - If we only delete from Qdrant, the document would still appear
        in the document list but search would never find it

    Status codes:
      200 OK        → Document deleted successfully
      404 Not Found → No document with that UUID

    WHY DELETE method?
      DELETE is the standard HTTP method for removing resources.
      It should be idempotent — calling DELETE twice on the same resource
      should not cause an error (the second call returns 404, which is fine).
    """

    def delete(self, request, document_id):
        """Delete document from PostgreSQL and Qdrant."""

        # Look up the document
        try:
            document = Document.objects.get(id=document_id)
        except Document.DoesNotExist:
            return Response(
                {'error': f'Document not found: {document_id}'},
                status=status.HTTP_404_NOT_FOUND,
            )

        title = document.title
        chunk_count = document.chunk_count

        # Step 1: Delete vectors from Qdrant
        qdrant_deleted = 0
        try:
            from apps.ingestion.qdrant_service import QdrantService
            qdrant = QdrantService()
            qdrant_deleted = qdrant.delete_document_chunks(str(document.id))
        except Exception as e:
            # Log but don't fail the deletion — PostgreSQL cleanup is more
            # important. Orphan Qdrant vectors are harmless (they'll return
            # in search results but the chunk lookup will find nothing).
            logger.warning(
                f"Could not delete Qdrant vectors for document {document_id}: {e}"
            )

        # Step 2: Delete the file from disk (optional cleanup)
        try:
            if document.file_path and os.path.exists(document.file_path):
                os.remove(document.file_path)
                logger.info(f"Deleted file: {document.file_path}")
        except OSError as e:
            logger.warning(f"Could not delete file {document.file_path}: {e}")

        # Step 3: Delete from PostgreSQL (CASCADE deletes Chunks automatically)
        document.delete()

        logger.info(
            f"Document deleted: '{title}' — "
            f"{chunk_count} chunks removed from PostgreSQL, "
            f"{qdrant_deleted} vectors removed from Qdrant"
        )

        return Response({
            'message': f"Document '{title}' deleted successfully.",
            'details': {
                'chunks_deleted': chunk_count,
                'qdrant_vectors_deleted': qdrant_deleted,
            },
        })

class DocumentPageView(APIView):
    """
    GET /api/documents/{doc_id}/page/{page_number}/
    Returns the specific page data along with a rendered base64 PNG image for PDF sources.
    """
    def get(self, request, document_id, page_number):
        try:
            document = Document.objects.get(id=document_id)
        except Document.DoesNotExist:
            return Response({'error': 'Document not found'}, status=status.HTTP_404_NOT_FOUND)
        
        highlight_chunk = request.query_params.get('highlight')

        file_url = _build_document_file_url(document)
        metadata = document.metadata.get('extraction', {})
        pages = metadata.get('pages', [])
        page_data = next((p for p in pages if p.get('page_number') == int(page_number)), None)

        response_data = {
            'page_number': int(page_number),
            'text': '',
            'chunks_on_page': [],
            'highlighted_chunk': highlight_chunk,
            'source_type': document.source_type,
            'file_url': file_url,
            'document': {
                'id': str(document.id),
                'title': document.title,
                'team_owner': document.team_owner,
                'doc_category': document.doc_category,
                'source_type': document.source_type,
                'page_count': metadata.get('page_count'),
                'source_url': document.source_url,
                'file_url': file_url,
            },
            'citation_focus': {
                'chunk_id': highlight_chunk or '',
                'excerpt': '',
                'page_excerpt': '',
                'highlight_boxes': [],
                'matched_text': '',
                'match_strategy': None,
                'available': False,
            },
        }
                
        if page_data:
            response_data['text'] = page_data.get('text', page_data.get('combined_text', ''))
            response_data['page_char_start'] = page_data.get('char_start')
            response_data['page_char_end'] = page_data.get('char_end')

        # Get chunks that fall on this page
        # Postgres JSONField contains logic uses the subset operator @>
        chunks = Chunk.objects.filter(document=document, page_numbers__contains=[int(page_number)])
        response_data['chunks_on_page'] = [
            {
                'id': str(c.id),
                'text': c.chunk_text,
                'char_start': c.char_start,
                'char_end': c.char_end,
                'chunk_index': c.chunk_index,
            }
            for c in chunks
        ]

        if page_data:
            response_data['citation_focus'] = _build_citation_focus(
                document=document,
                page_number=int(page_number),
                page_data=page_data,
                highlight_chunk_id=highlight_chunk,
            )

        # Render PDF image server-side
        if document.source_type == 'pdf' and document.file_path:
            import fitz
            import base64

            full_path = _resolve_document_file_path(document)
            if full_path and full_path.exists():
                try:
                    doc = fitz.open(full_path)
                    page_idx = int(page_number) - 1
                    if 0 <= page_idx < len(doc):
                        page = doc.load_page(page_idx)
                        mat = fitz.Matrix(150/72, 150/72)
                        pix = page.get_pixmap(matrix=mat)
                        image_b64 = base64.b64encode(pix.tobytes()).decode()
                        response_data['image_b64'] = image_b64
                        response_data['page_image'] = {
                            'width': pix.width,
                            'height': pix.height,
                        }
                    doc.close()
                except Exception as e:
                    logger.error(f"Error rendering PDF page {page_number} for {document.id}: {e}")
                
        return Response(response_data)


class DocumentSectionView(APIView):
    """
    GET /api/documents/{doc_id}/section/{heading_slug}/
    Returns all chunks that belong to the specified markdown or PDF section.
    """
    def get(self, request, document_id, heading_slug):
        try:
            document = Document.objects.get(id=document_id)
        except Document.DoesNotExist:
            return Response({'error': 'Document not found'}, status=status.HTTP_404_NOT_FOUND)
            
        import urllib.parse
        heading = urllib.parse.unquote(heading_slug)
        
        chunks = Chunk.objects.filter(document=document, section_heading=heading)
        file_url = _build_document_file_url(document)

        response_data = {
            'heading': heading,
            'chunks': [
                {
                    'id': str(c.id),
                    'text': c.chunk_text,
                    'char_start': c.char_start,
                    'char_end': c.char_end,
                    'page_primary': c.page_primary,
                    'page_numbers': c.page_numbers,
                }
                for c in chunks
            ],
            'source_type': document.source_type,
            'file_url': file_url,
            'document': {
                'id': str(document.id),
                'title': document.title,
                'team_owner': document.team_owner,
                'doc_category': document.doc_category,
                'source_type': document.source_type,
                'source_url': document.source_url,
                'file_url': file_url,
            },
        }
        return Response(response_data)
