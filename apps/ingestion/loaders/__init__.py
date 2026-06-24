"""
Loaders Package — Text extraction from different document formats.

Architecture:
  loaders/
    __init__.py          ← This file. Clean exports for all loaders.
    pdf_loader.py        ← HYBRID extraction: PDF text layer + OCR of embedded images
    ocr_loader.py        ← EasyOCR singleton reader + standalone full-page OCR
    markdown_loader.py   ← Markdown → plain text conversion

Usage:
    from apps.ingestion.loaders import extract_text_from_pdf      # Hybrid PDF extraction
    from apps.ingestion.loaders import extract_text_with_ocr       # Standalone full-page OCR
    from apps.ingestion.loaders import extract_text_from_markdown  # Markdown extraction
    from apps.ingestion.loaders import get_ocr_reader              # Access OCR singleton
"""

from .pdf_loader import extract_text_from_pdf
from .ocr_loader import extract_text_with_ocr, get_ocr_reader
from .markdown_loader import extract_text_from_markdown

__all__ = [
    'extract_text_from_pdf',
    'extract_text_with_ocr',
    'extract_text_from_markdown',
    'get_ocr_reader',
]
