"""
PDF Loader — Hybrid text extraction from PDF documents using PyMuPDF (fitz).

==========================================================================
THE PROBLEM WITH THE OLD APPROACH
==========================================================================
The previous version did:
  1. page.get_text("text")  → got normal text
  2. If text existed → skip OCR entirely for that page
  3. If no text → flag the whole page for OCR

This MISSED text inside embedded images on pages that already had normal text.
Real engineering documents commonly have:
  - Architecture diagrams with labeled boxes ("API Gateway", "Auth Service")
  - Terminal screenshots with command output
  - Flowcharts with decision text ("Is user authenticated?")
  - UI screenshots with button labels and error messages
  - Annotated screenshots with callout text

These images sit ON TOP of pages that already have regular PDF text.
The old logic saw "page has text" and never looked at the images.

==========================================================================
THE HYBRID APPROACH (THIS FILE)
==========================================================================
For EVERY page, we now do:

  1. Extract normal PDF text layer  (page.get_text)
  2. Find ALL embedded images       (page.get_images)
  3. Extract each image's raw bytes  (doc.extract_image)
  4. Run OCR on each image           (EasyOCR)
  5. Deduplicate OCR text against PDF text
  6. Merge everything into combined_text

This captures text from ALL sources — the PDF text layer AND embedded images.

==========================================================================
HOW page.get_text() WORKS
==========================================================================
PDF files have two separate layers:
  - Text layer: Invisible character data positioned at exact coordinates.
    This is what you select when you Ctrl+A in a PDF viewer.
  - Visual layer: What you SEE — rendered fonts, images, vector graphics.

page.get_text("text") reads ONLY the text layer. It:
  1. Iterates through the page's content stream
  2. Finds all text-drawing operators (Tj, TJ, etc.)
  3. Extracts the Unicode characters and their positions
  4. Returns them as a plain string in reading order

It does NOT see text rendered inside images — those are just pixels.

==========================================================================
HOW page.get_images() WORKS
==========================================================================
PDFs can contain embedded images (JPEG, PNG, TIFF, etc.) stored as
binary objects called "XObjects." Each image has a unique cross-reference
number (xref) within the PDF.

page.get_images(full=True) returns a list of tuples, one per image:
  (xref, smask, width, height, bpc, colorspace, alt_colorspace, name, filter, referencer)

We primarily use:
  - xref: The cross-reference ID — used to extract the image bytes
  - width, height: Image dimensions in pixels
  - bpc: Bits per component (usually 8)
  - colorspace: "DeviceRGB", "DeviceGray", etc.

==========================================================================
HOW TO EXTRACT IMAGE BYTES FROM A PDF
==========================================================================
Once you have the xref from get_images(), you call:
  doc.extract_image(xref)

This returns a dict:
  {
    "ext": "png",              # Image format
    "width": 800,
    "height": 600,
    "colorspace": 3,           # Number of color channels
    "image": b"\\x89PNG..."    # Raw image bytes
  }

You then convert these bytes to a NumPy array for EasyOCR.

==========================================================================
HOW EasyOCR PROCESSES IMAGE ARRAYS
==========================================================================
EasyOCR's readtext() accepts:
  1. A file path (string)
  2. A NumPy array of shape (H, W, C) — height, width, channels
  3. Raw image bytes

For each input, it:
  1. Preprocesses: resize, normalize, convert to grayscale internally
  2. Detection: A CRAFT neural network finds rectangular text regions
  3. Recognition: Each text region is passed through a CRNN that converts
     pixel patterns → character sequences
  4. Returns: List of (bounding_box, text, confidence) tuples

==========================================================================
DEDUPLICATION STRATEGY
==========================================================================
OCR on embedded images can return text that already exists in the PDF
text layer. Example: a diagram might have labels that are BOTH in the
PDF text layer (as real text) AND visible in the image (as pixels).

Our deduplication approach uses normalized substring matching:
  1. Normalize both texts: lowercase, strip whitespace, remove punctuation
  2. Split OCR text into individual lines
  3. For each OCR line, check if it's a substring of the normalized PDF text
  4. Only keep OCR lines that are NOT already in the PDF text

This is simple but effective. More sophisticated approaches (TF-IDF,
fuzzy matching) add complexity without significant benefit here because
the duplicates are typically exact or near-exact matches.
"""

import io
import logging
import re
from pathlib import Path
from typing import Optional

import fitz  # PyMuPDF
import numpy as np
from PIL import Image

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# CONSTANTS
# ---------------------------------------------------------------------------
# Images smaller than this are likely icons, bullets, or decorative elements
# — not worth OCR processing. 50x50 is a reasonable threshold because:
#   - A 50x50 image can hold at most ~2-3 characters at readable size
#   - Most meaningful diagrams/screenshots are at least 200x200
#   - Skipping tiny images saves significant OCR time on image-heavy PDFs
MIN_IMAGE_WIDTH = 50
MIN_IMAGE_HEIGHT = 50

# Images larger than this might cause memory issues with OCR.
# 5000x5000 is generous — even a 4K screenshot is 3840x2160.
MAX_IMAGE_WIDTH = 5000
MAX_IMAGE_HEIGHT = 5000


def _normalize_text(text: str) -> str:
    """
    Normalize text for deduplication comparison.

    Converts to lowercase, removes extra whitespace, and strips punctuation.
    This ensures that "API Gateway" matches "api gateway" and
    "API  Gateway." matches "api gateway".

    Args:
        text: Raw text string to normalize.

    Returns:
        Normalized lowercase string with single spaces and no punctuation.
    """
    # Step 1: Lowercase everything
    text = text.lower()
    # Step 2: Remove punctuation (keep only alphanumeric and spaces)
    #   WHY keep spaces? "apigateway" and "api gateway" are different meanings.
    text = re.sub(r'[^\w\s]', '', text)
    # Step 3: Collapse multiple whitespace into single space
    text = re.sub(r'\s+', ' ', text).strip()
    return text


def _deduplicate_ocr_text(pdf_text: str, ocr_text: str) -> str:
    """
    Remove OCR text lines that already exist in the PDF text layer.

    Strategy:
      1. Normalize both the PDF text and each OCR line
      2. Check if the normalized OCR line appears as a substring of
         the normalized PDF text
      3. Only keep OCR lines that are NOT found in the PDF text

    WHY substring matching instead of exact equality?
      The PDF text might have "API Gateway handles authentication and routing"
      while the OCR from a diagram returns just "API Gateway". Substring
      matching catches this partial overlap.

    Args:
        pdf_text: Text extracted from the PDF text layer.
        ocr_text: Text extracted from images via OCR.

    Returns:
        Deduplicated OCR text — only lines not found in PDF text.
    """
    if not pdf_text or not ocr_text:
        return ocr_text

    # Normalize the full PDF text once (expensive for long texts)
    normalized_pdf = _normalize_text(pdf_text)

    # Check each OCR line against the PDF text
    unique_ocr_lines = []
    for line in ocr_text.split('\n'):
        line = line.strip()
        if not line:
            continue

        normalized_line = _normalize_text(line)

        # Skip very short lines (1-2 chars) — they're noise like bullet chars
        if len(normalized_line) <= 2:
            continue

        # Check if this OCR line already exists in the PDF text
        if normalized_line in normalized_pdf:
            logger.debug(f"Dedup: Removing duplicate OCR line: '{line[:50]}'")
            continue

        unique_ocr_lines.append(line)

    return '\n'.join(unique_ocr_lines)


def _extract_image_from_page(
    doc: fitz.Document,
    xref: int,
) -> Optional[np.ndarray]:
    """
    Extract a single embedded image from the PDF and convert to NumPy array.

    Args:
        doc: The open fitz.Document instance.
        xref: Cross-reference ID of the image within the PDF.

    Returns:
        NumPy array of shape (H, W, 3) in RGB format, or None if the
        image couldn't be extracted or is too small/large.

    HOW extract_image() WORKS:
      PDFs store images as binary blobs identified by xref numbers.
      doc.extract_image(xref) reads the blob and returns the raw bytes
      along with metadata (format, dimensions, colorspace).
      We then use PIL (Pillow) to decode these bytes into a usable image.
    """
    try:
        img_data = doc.extract_image(xref)
    except Exception as e:
        logger.debug(f"Could not extract image xref={xref}: {e}")
        return None

    if not img_data:
        return None

    width = img_data.get('width', 0)
    height = img_data.get('height', 0)
    image_bytes = img_data.get('image')

    if not image_bytes:
        return None

    # --- Size filtering ---
    # Skip images that are too small to contain meaningful text.
    # These are typically: bullet point icons, logo fragments, separator lines,
    # 1x1 pixel spacers, decorative borders.
    if width < MIN_IMAGE_WIDTH or height < MIN_IMAGE_HEIGHT:
        logger.debug(
            f"Skipping tiny image xref={xref}: {width}x{height} "
            f"(below {MIN_IMAGE_WIDTH}x{MIN_IMAGE_HEIGHT} threshold)"
        )
        return None

    # Skip images that are unreasonably large — they'd consume too much
    # memory during OCR (a 5000x5000 RGB image = 75MB in memory).
    if width > MAX_IMAGE_WIDTH or height > MAX_IMAGE_HEIGHT:
        logger.warning(
            f"Skipping oversized image xref={xref}: {width}x{height} "
            f"(exceeds {MAX_IMAGE_WIDTH}x{MAX_IMAGE_HEIGHT} limit)"
        )
        return None

    # --- Convert bytes → NumPy array ---
    # We use PIL as an intermediary because:
    #   1. PDF images can be in many formats (JPEG, PNG, TIFF, JPEG2000)
    #   2. PIL handles all these formats transparently
    #   3. PIL gives us a consistent RGB output regardless of input format
    try:
        pil_image = Image.open(io.BytesIO(image_bytes))

        # Convert to RGB regardless of original mode.
        # Images can be: L (grayscale), LA (gray+alpha), RGBA, CMYK, P (palette)
        # EasyOCR needs RGB (3 channels).
        if pil_image.mode != 'RGB':
            pil_image = pil_image.convert('RGB')

        img_array = np.array(pil_image)
        return img_array

    except Exception as e:
        logger.debug(f"Could not decode image xref={xref}: {e}")
        return None


def _ocr_image(
    img_array: np.ndarray,
    reader,
    min_confidence: float = 0.3,
) -> dict:
    """
    Run OCR on a single image array and return structured results.

    Args:
        img_array: NumPy array of shape (H, W, 3) in RGB format.
        reader: An initialized EasyOCR Reader instance.
        min_confidence: Discard detections below this confidence threshold.

    Returns:
        dict with:
            - text (str): All recognized text joined by spaces
            - detections (int): Number of valid text regions found
            - avg_confidence (float): Mean confidence of valid detections
            - raw_results (list): List of (text, confidence) tuples
    """
    try:
        # readtext() parameters:
        #   detail=1: Return full results (bbox, text, confidence)
        #   paragraph=False: Keep individual text regions separate.
        #     WHY? Diagram labels are spatially separated — merging them
        #     into paragraphs would create nonsensical sentences.
        results = reader.readtext(img_array, detail=1, paragraph=False)
    except Exception as e:
        logger.debug(f"OCR failed on image: {e}")
        return {'text': '', 'detections': 0, 'avg_confidence': 0.0, 'raw_results': []}

    # Filter by confidence and collect results
    valid_texts = []
    valid_confidences = []
    raw_results = []

    for (bbox, text, confidence) in results:
        text = text.strip()
        if not text:
            continue

        raw_results.append({'text': text, 'confidence': confidence})

        if confidence >= min_confidence:
            valid_texts.append(text)
            valid_confidences.append(confidence)

    return {
        'text': ' '.join(valid_texts),
        'detections': len(valid_texts),
        'avg_confidence': (
            sum(valid_confidences) / len(valid_confidences)
            if valid_confidences else 0.0
        ),
        'raw_results': raw_results,
    }


def extract_text_from_pdf(
    file_path: str,
    ocr_images: bool = True,
    min_confidence: float = 0.3,
) -> dict:
    """
    Hybrid PDF text extraction — combines PDF text layer + OCR of embedded images.

    For EVERY page, this function:
      1. Extracts normal PDF text (text layer)
      2. Finds all embedded images on the page
      3. Runs OCR on each image (if ocr_images=True)
      4. Deduplicates OCR text against PDF text
      5. Merges everything into combined_text

    Args:
        file_path: Path to the PDF file.
        ocr_images: If True, extract and OCR embedded images on every page.
                    Set to False for a fast text-only extraction.
        min_confidence: Minimum OCR confidence threshold (0.0–1.0).

    Returns:
        dict with keys:
            - text (str): Full combined text from all pages
            - page_count (int): Total number of pages
            - pages (list[dict]): Per-page extraction details
            - extraction_stats (dict): Summary statistics

    Raises:
        FileNotFoundError: If the file doesn't exist
        ValueError: If the file is not a valid PDF
    """

    # =========================================================================
    # STEP 1: Validate input
    # =========================================================================
    file_path = Path(file_path)
    if not file_path.exists():
        raise FileNotFoundError(f"PDF file not found: {file_path}")
    if file_path.suffix.lower() != '.pdf':
        raise ValueError(f"Expected a .pdf file, got: {file_path.suffix}")

    logger.info(f"Opening PDF for hybrid extraction: {file_path}")

    # =========================================================================
    # STEP 2: Open the PDF
    # =========================================================================
    try:
        doc = fitz.open(str(file_path))
    except Exception as e:
        raise ValueError(f"Cannot open PDF (corrupted or invalid): {e}")

    page_count = len(doc)
    logger.info(f"PDF has {page_count} pages, ocr_images={ocr_images}")

    # =========================================================================
    # STEP 3: Lazy-load OCR reader (only if we're doing image OCR)
    # =========================================================================
    # WHY lazy? If ocr_images=False, we never load the ~100MB EasyOCR model.
    # This keeps text-only extraction fast (~0.1s vs ~5s with model loading).
    reader = None
    if ocr_images:
        from .ocr_loader import get_ocr_reader
        reader = get_ocr_reader()

    # =========================================================================
    # STEP 4: Process each page
    # =========================================================================
    all_combined_parts = []
    pages_data = []

    # Running statistics
    total_images_found = 0
    total_images_ocred = 0
    total_ocr_detections = 0
    pages_with_no_text = 0

    for page_num in range(page_count):
        page = doc[page_num]

        # -----------------------------------------------------------------
        # 4a: Extract PDF text layer
        # -----------------------------------------------------------------
        pdf_text = page.get_text("text").strip()
        has_pdf_text = len(pdf_text) > 0

        if not has_pdf_text:
            pages_with_no_text += 1

        # -----------------------------------------------------------------
        # 4b: Find and OCR embedded images
        # -----------------------------------------------------------------
        ocr_text = ''
        images_found = 0
        images_ocred = 0
        page_ocr_results = []

        if ocr_images and reader:
            # page.get_images(full=True) returns metadata for every image
            # embedded on this page. We need full=True to get the xref
            # (cross-reference number) used to extract the actual image bytes.
            #
            # Each tuple: (xref, smask, width, height, bpc, colorspace,
            #              alt_cs, name, filter, referencer)
            image_list = page.get_images(full=True)
            images_found = len(image_list)
            total_images_found += images_found

            if images_found > 0:
                logger.debug(
                    f"Page {page_num + 1}: Found {images_found} embedded images"
                )

            # Track xrefs we've already processed on this page to avoid
            # duplicates. The same image can appear multiple times if it's
            # repeated (e.g., a watermark on every page).
            processed_xrefs = set()

            for img_info in image_list:
                xref = img_info[0]  # Cross-reference ID

                # Skip if we've already OCR'd this exact image on this page
                if xref in processed_xrefs:
                    continue
                processed_xrefs.add(xref)

                # Extract the image bytes and convert to NumPy array
                img_array = _extract_image_from_page(doc, xref)
                if img_array is None:
                    continue  # Image too small, too large, or unreadable

                # Run OCR on this single image
                ocr_result = _ocr_image(img_array, reader, min_confidence)
                images_ocred += 1
                total_images_ocred += 1
                total_ocr_detections += ocr_result['detections']

                if ocr_result['text']:
                    page_ocr_results.append({
                        'image_xref': xref,
                        'text': ocr_result['text'],
                        'detections': ocr_result['detections'],
                        'avg_confidence': ocr_result['avg_confidence'],
                    })

            # Combine all OCR text from all images on this page
            raw_ocr_text = '\n'.join(
                r['text'] for r in page_ocr_results if r['text']
            )

            # -----------------------------------------------------------------
            # 4c: Deduplicate OCR text against PDF text
            # -----------------------------------------------------------------
            # WHY? A diagram might have labels like "Auth Service" that appear
            # both in the PDF text layer (as real text) AND in the diagram image
            # (as pixels). Without dedup, the same label appears twice in
            # combined_text, which wastes token budget and confuses the LLM.
            ocr_text = _deduplicate_ocr_text(pdf_text, raw_ocr_text)

        # -----------------------------------------------------------------
        # 4d: Merge PDF text + OCR text into combined_text
        # -----------------------------------------------------------------
        # WHY merge with a separator?
        # The PDF text is usually the "main content" (paragraphs, headings).
        # The OCR text is "supplementary content" from images (labels, captions).
        # A clear separator helps the chunker keep them as distinct passages
        # and helps the LLM understand the text's origin.
        parts = []
        if pdf_text:
            parts.append(pdf_text)
        if ocr_text:
            parts.append(f"[Image Text] {ocr_text}")

        combined_text = '\n\n'.join(parts)

        if combined_text:
            all_combined_parts.append(combined_text)

        # -----------------------------------------------------------------
        # 4e: Store per-page metadata
        # -----------------------------------------------------------------
        pages_data.append({
            'page_number': page_num + 1,
            'pdf_text': pdf_text,
            'ocr_text': ocr_text,
            'combined_text': combined_text,
            'has_pdf_text': has_pdf_text,
            'images_found': images_found,
            'images_ocred': images_ocred,
            'ocr_results': page_ocr_results,
            'char_count': len(combined_text),
        })

        # Log progress for large PDFs
        if (page_num + 1) % 10 == 0:
            logger.info(f"Processed {page_num + 1}/{page_count} pages...")

    # =========================================================================
    # STEP 5: Handle fully image-based pages (no text layer at all)
    # =========================================================================
    # If a page had NO PDF text AND no embedded images were found by
    # get_images(), it might be a full-page scan (the entire page IS one
    # image rendered as the page background). For these, we fall back to
    # rendering the whole page as an image and OCR'ing it.
    if ocr_images and reader:
        for page_data in pages_data:
            if (not page_data['has_pdf_text']
                    and page_data['images_found'] == 0
                    and not page_data['ocr_text']):

                page_num = page_data['page_number'] - 1
                logger.info(
                    f"Page {page_num + 1}: No text or images found — "
                    f"falling back to full-page OCR"
                )

                page = doc[page_num]
                # Render full page at 300 DPI
                zoom = 300 / 72
                matrix = fitz.Matrix(zoom, zoom)
                pixmap = page.get_pixmap(matrix=matrix)
                img_array = np.frombuffer(
                    pixmap.samples, dtype=np.uint8
                ).reshape(pixmap.height, pixmap.width, pixmap.n)

                if pixmap.n == 4:  # RGBA → RGB
                    img_array = img_array[:, :, :3]

                ocr_result = _ocr_image(img_array, reader, min_confidence)

                if ocr_result['text']:
                    page_data['ocr_text'] = ocr_result['text']
                    page_data['combined_text'] = f"[Full Page OCR] {ocr_result['text']}"
                    page_data['char_count'] = len(page_data['combined_text'])
                    # Add to the full text
                    all_combined_parts.append(page_data['combined_text'])

                    total_ocr_detections += ocr_result['detections']

    # =========================================================================
    # STEP 6: Close document and build final result
    # =========================================================================
    doc.close()

    # Rebuild full_text and compute precise char_start / char_end offsets 
    # across the entire document
    full_text_parts = []
    current_char_idx = 0

    for page_data in pages_data:
        text = page_data.get('combined_text', '')
        if text:
            page_data['char_start'] = current_char_idx
            page_data['char_end'] = current_char_idx + len(text)
            current_char_idx += len(text) + 2  # account for \n\n
            full_text_parts.append(text)
            page_data['text'] = text # the required "text" key for the API format
        else:
            page_data['char_start'] = current_char_idx
            page_data['char_end'] = current_char_idx
            page_data['text'] = ''

    full_text = '\n\n'.join(full_text_parts)

    result = {
        'text': full_text,
        'page_count': page_count,
        'pages': pages_data,
        'extraction_stats': {
            'total_chars': len(full_text),
            'total_images_found': total_images_found,
            'total_images_ocred': total_images_ocred,
            'total_ocr_detections': total_ocr_detections,
            'pages_with_no_text': pages_with_no_text,
            'ocr_enabled': ocr_images,
        },
    }

    logger.info(
        f"Hybrid extraction complete: {file_path.name} — "
        f"{page_count} pages, {len(full_text)} chars, "
        f"{total_images_found} images found, {total_images_ocred} OCR'd, "
        f"{total_ocr_detections} text detections"
    )

    return result
