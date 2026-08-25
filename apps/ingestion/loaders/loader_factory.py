"""
Loader Factory — Routes document loading to the correct loader based on source_type.

==========================================================================
WHAT IS THE FACTORY PATTERN?
==========================================================================
The factory pattern encapsulates object creation logic. Instead of the
pipeline doing:
    if source_type == 'pdf':
        result = extract_text_from_pdf(path)
    elif source_type == 'markdown':
        result = extract_text_from_markdown(path)
    elif ...

...the pipeline just calls:
    result = load_document(path, source_type)

WHY?
  1. The pipeline doesn't need to know WHICH loader exists
  2. Adding a new format (e.g., .docx) means editing THIS file only
  3. All loaders return the same dict structure → uniform interface
"""

import logging
import re
from pathlib import Path

from .pdf_loader import extract_text_from_pdf
from .markdown_loader import extract_text_from_markdown

logger = logging.getLogger(__name__)


def load_document(file_path: str, source_type: str, document_metadata: dict | None = None) -> dict:
    """
    Route document loading to the correct loader based on source_type.

    Args:
        file_path: Path to the document file.
        source_type: One of 'pdf', 'markdown', 'github', 'confluence', 'email'.

    Returns:
        Unified dict:
            - text (str): Extracted plain text
            - source_type (str): Echo of input source_type
            - extraction_method (str): Which loader was used
            - metadata (dict): Extra info from the loader
    """
    file_path_obj = Path(file_path)

    if source_type == 'pdf':
        logger.info(f"Loading PDF: {file_path_obj.name}")
        result = extract_text_from_pdf(file_path)
        return {
            'text': result['text'],
            'source_type': source_type,
            'extraction_method': 'pdf_hybrid',
            'metadata': {
                'page_count': result.get('page_count', 0),
                'pages': result.get('pages', []),
                'extraction_stats': result.get('extraction_stats', {}),
            },
        }

    elif source_type == 'markdown':
        logger.info(f"Loading Markdown: {file_path_obj.name}")
        result = extract_text_from_markdown(file_path)
        return {
            'text': result['text'],
            'source_type': source_type,
            'extraction_method': 'markdown',
            'metadata': {
                'char_count': result.get('char_count', 0),
                'headings': result.get('headings', []),
            },
        }

    elif source_type == 'github':
        logger.info(f"Loading GitHub file: {file_path_obj.name}")
        if not file_path_obj.exists():
            raise FileNotFoundError(f"File not found: {file_path}")
        text = file_path_obj.read_text(encoding='utf-8', errors='replace')
        headings = []
        for line_number, line in enumerate(text.splitlines(), start=1):
            heading_match = re.match(r'^(#{1,6})\s+(.+)$', line.strip())
            if heading_match:
                headings.append({
                    'level': len(heading_match.group(1)),
                    'title': heading_match.group(2).strip(),
                    'line_number': line_number,
                })
        return {
            'text': text,
            'source_type': source_type,
            'extraction_method': 'github_file',
            'metadata': {
                'char_count': len(text),
                'line_count': len(text.splitlines()) or 1,
                'headings': headings,
                'github': document_metadata or {},
            },
        }

    elif source_type in ('confluence', 'email'):
        # Confluence exports and emails are often HTML or plain text.
        # For now, read as plain text. Add HTML parsing later.
        logger.info(f"Loading as plain text: {file_path_obj.name}")
        if not file_path_obj.exists():
            raise FileNotFoundError(f"File not found: {file_path}")
        text = file_path_obj.read_text(encoding='utf-8', errors='replace')
        return {
            'text': text,
            'source_type': source_type,
            'extraction_method': 'plain_text',
            'metadata': {'char_count': len(text)},
        }

    else:
        raise ValueError(
            f"Unsupported source_type: '{source_type}'. "
            f"Supported: pdf, markdown, github, confluence, email"
        )
