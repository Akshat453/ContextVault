"""
OCR Loader — EasyOCR integration for the hybrid extraction pipeline.

==========================================================================
ROLE IN THE HYBRID PIPELINE
==========================================================================
This module provides two things:

  1. get_ocr_reader() — A lazy-loaded singleton EasyOCR reader.
     The pdf_loader imports this to OCR embedded images without creating
     a new reader for every image. The model loads ONCE (~5s, ~100MB)
     and is reused across all function calls for the entire server lifetime.

  2. extract_text_with_ocr() — A standalone function for OCR'ing
     entire PDF pages (full-page scan fallback). This is kept for
     backward compatibility and for cases where you want to OCR a
     PDF independently of the hybrid pipeline.

==========================================================================
PERFORMANCE CHARACTERISTICS
==========================================================================
  Operation                    | Time (CPU)  | Time (GPU)
  -----------------------------|-------------|------------
  Reader initialization        | ~5 seconds  | ~3 seconds
  OCR one small image (200x200)| ~0.3 sec    | ~0.05 sec
  OCR one full page (300 DPI)  | ~2-5 sec    | ~0.5 sec
  OCR 50-page scanned PDF      | ~3-5 min    | ~30 sec

==========================================================================
WHEN TO USE CELERY (ASYNC) vs SYNCHRONOUS OCR
==========================================================================
  - ≤ 5 images on a page → synchronous is fine (~1-2 seconds total)
  - A 50-page PDF with 200 images → Celery background task (minutes)
  - Rule of thumb: if expected time > 10 seconds, use Celery

  In our pipeline, document ingestion always runs as a Celery task,
  so even heavy OCR workloads won't block the Django request/response cycle.

==========================================================================
CACHING STRATEGY
==========================================================================
  We DON'T cache OCR results yet because:
  - Documents are ingested once and rarely re-processed
  - The cache key would need to hash image bytes (expensive)
  - Simple approach first, optimize if profiling shows OCR is a bottleneck

  If needed later, cache options:
  - Redis cache keyed by hash(image_bytes) → OCR text
  - SQLite cache in a local file for persistent caching
  - Store OCR text in the Chunk model metadata
"""

import logging
from pathlib import Path
from typing import Optional

import easyocr
import fitz  # PyMuPDF
import numpy as np

logger = logging.getLogger(__name__)

# =============================================================================
# SINGLETON OCR READER
# =============================================================================
# WHY a singleton?
# EasyOCR loads a ~100MB neural network model into memory. Creating a new
# Reader for every OCR call would:
#   1. Waste 5-10 seconds per initialization
#   2. Use 100MB+ of additional memory each time
#   3. Trigger repeated disk I/O to load model weights
#
# The singleton loads once and lives for the entire process lifetime.
# In a Celery worker, each worker process gets its own singleton.

_ocr_reader: Optional[easyocr.Reader] = None


def get_ocr_reader() -> easyocr.Reader:
    """
    Get or create the singleton EasyOCR reader.

    First call: Loads the model from disk (~5 seconds).
    Subsequent calls: Returns the same instance instantly.

    Returns:
        Initialized EasyOCR Reader instance.

    This function is imported by pdf_loader.py:
        from .ocr_loader import get_ocr_reader
    """
    global _ocr_reader
    if _ocr_reader is None:
        logger.info("Initializing EasyOCR reader (first-time model load)...")
        _ocr_reader = easyocr.Reader(
            ['en'],          # Languages to recognize
            gpu=False,       # CPU mode — set True if CUDA GPU available
            verbose=False,   # Suppress EasyOCR's internal logging
        )
        logger.info("EasyOCR reader initialized successfully")
    return _ocr_reader


def extract_text_with_ocr(
    file_path: str,
    ocr_pages: list[int] | None = None,
    dpi: int = 300,
    min_confidence: float = 0.3,
) -> dict:
    """
    Extract text from PDF pages by rendering them as images and running OCR.

    This is the STANDALONE OCR function — it renders entire pages as images
    and OCR's them. Use this for:
      - Fully scanned PDFs (every page is an image)
      - When you want to OCR specific pages independently

    For the hybrid approach (PDF text + image OCR), use pdf_loader.py's
    extract_text_from_pdf() instead — it calls this module's get_ocr_reader()
    internally.

    Args:
        file_path: Path to the PDF file.
        ocr_pages: 0-indexed page numbers to OCR. None = all pages.
        dpi: Rendering resolution. 300 = standard, 150 = fast but lower accuracy.
        min_confidence: Discard text detections below this threshold.

    Returns:
        dict with:
            - text (str): Combined OCR text from all processed pages
            - pages (list[dict]): Per-page OCR results
            - total_detections (int): Number of text regions found
            - avg_confidence (float): Mean confidence across all detections
    """
    file_path = Path(file_path)
    if not file_path.exists():
        raise FileNotFoundError(f"PDF file not found: {file_path}")

    logger.info(f"Starting full-page OCR on: {file_path.name}")

    doc = fitz.open(str(file_path))

    if ocr_pages is None:
        ocr_pages = list(range(len(doc)))

    logger.info(
        f"OCR will process {len(ocr_pages)} of {len(doc)} pages at {dpi} DPI"
    )

    reader = get_ocr_reader()

    all_text_parts = []
    pages_data = []
    total_detections = 0
    all_confidences = []

    for page_num in ocr_pages:
        if page_num >= len(doc):
            logger.warning(
                f"Page {page_num} out of range (PDF has {len(doc)} pages), skipping"
            )
            continue

        page = doc[page_num]

        # Render page as image at specified DPI
        # PDF default is 72 DPI. zoom = target_dpi / 72.
        zoom = dpi / 72
        matrix = fitz.Matrix(zoom, zoom)
        pixmap = page.get_pixmap(matrix=matrix)

        # Convert pixmap → NumPy array
        img_array = np.frombuffer(
            pixmap.samples, dtype=np.uint8
        ).reshape(pixmap.height, pixmap.width, pixmap.n)

        # RGBA → RGB if needed (EasyOCR expects 3 channels)
        if pixmap.n == 4:
            img_array = img_array[:, :, :3]

        # Run OCR
        results = reader.readtext(img_array, detail=1, paragraph=False)

        # Filter by confidence
        page_texts = []
        page_confidences = []

        for (bbox, text, confidence) in results:
            if confidence < min_confidence:
                continue
            text = text.strip()
            if text:
                page_texts.append(text)
                page_confidences.append(confidence)

        page_text = ' '.join(page_texts)
        total_detections += len(page_texts)
        all_confidences.extend(page_confidences)

        if page_text:
            all_text_parts.append(page_text)

        pages_data.append({
            'page_number': page_num,
            'text': page_text,
            'detections': len(page_texts),
            'avg_confidence': (
                sum(page_confidences) / len(page_confidences)
                if page_confidences else 0.0
            ),
        })

        logger.info(
            f"OCR page {page_num + 1}: {len(page_texts)} detections, "
            f"avg confidence: {pages_data[-1]['avg_confidence']:.2f}"
        )

    doc.close()

    full_text = '\n\n'.join(all_text_parts)
    avg_confidence = (
        sum(all_confidences) / len(all_confidences)
        if all_confidences else 0.0
    )

    result = {
        'text': full_text,
        'pages': pages_data,
        'total_detections': total_detections,
        'avg_confidence': avg_confidence,
    }

    logger.info(
        f"Full-page OCR complete: {file_path.name} — "
        f"{len(ocr_pages)} pages, {total_detections} detections, "
        f"avg confidence: {avg_confidence:.2f}"
    )

    return result
