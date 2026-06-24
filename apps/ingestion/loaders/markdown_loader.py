"""
Markdown Loader — Convert Markdown files to clean plain text.

==========================================================================
WHY STRIP MARKDOWN SYNTAX?
==========================================================================
Markdown files contain formatting syntax that adds noise to embeddings:
  - "## Deploy to Staging" and "Deploy to Staging" mean the same thing,
    but the ## prefix adds noise to the embedding vector.
  - Links like [Kubernetes docs](https://k8s.io) should become "Kubernetes docs"
    — the URL is not useful for semantic search.
  - Code blocks with ``` delimiters add meaningless characters.

The embedding model (MiniLM) was trained on clean prose, not Markdown syntax.
Stripping syntax gives better embedding quality → better search results.

==========================================================================
HOW THE STRIPPING WORKS
==========================================================================
We use Python's `markdown` library to convert Markdown → HTML, then
BeautifulSoup to strip HTML tags → plain text. This is more reliable
than regex-based stripping because:
  1. Markdown has many edge cases (nested formatting, escaped characters)
  2. The markdown library handles all the parsing rules correctly
  3. BeautifulSoup handles malformed HTML gracefully

Pipeline: .md file → markdown lib → HTML → BeautifulSoup → plain text

Alternative approach (regex) would fail on cases like:
  - Nested bold/italic: ***bold italic***
  - Links with parentheses: [text](url_(with_parens))
  - Code blocks containing markdown syntax
"""

import logging
import re
from pathlib import Path

import markdown
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)


def extract_text_from_markdown(file_path: str) -> dict:
    """
    Read a Markdown file and return clean plain text with syntax stripped.

    Args:
        file_path: Path to the .md file.
                   Example: "media/documents/deploy-guide.md"

    Returns:
        dict with keys:
            - text (str): Clean plain text with all Markdown syntax removed
            - raw_text (str): Original Markdown source (preserved for reference)
            - char_count (int): Number of characters in the cleaned text
            - line_count (int): Number of lines in the original file
            - headings (list[str]): Extracted headings for metadata/indexing

    Raises:
        FileNotFoundError: If the file doesn't exist
        ValueError: If the file is not a .md file
    """

    # -------------------------------------------------------------------------
    # STEP 1: Validate and read the file
    # -------------------------------------------------------------------------
    file_path = Path(file_path)
    if not file_path.exists():
        raise FileNotFoundError(f"Markdown file not found: {file_path}")

    if file_path.suffix.lower() not in ('.md', '.markdown', '.mdown', '.txt', '.rst'):
        raise ValueError(
            f"Expected a Markdown-like file (.md/.txt/.rst), got: {file_path.suffix}"
        )

    # Read the file with UTF-8 encoding.
    # WHY errors='replace'? Some files have non-UTF-8 characters (especially
    # copy-pasted content from PDFs). 'replace' substitutes them with the
    # Unicode replacement character (�) instead of crashing.
    raw_text = file_path.read_text(encoding='utf-8', errors='replace')

    logger.info(f"Reading Markdown: {file_path.name} ({len(raw_text)} chars)")

    # -------------------------------------------------------------------------
    # STEP 2: Extract headings BEFORE stripping syntax
    # -------------------------------------------------------------------------
    # WHY extract headings? They become metadata for the Document model.
    # When the LLM cites a document, showing the heading structure helps
    # the user understand what the document covers without reading it.
    #
    # This regex matches lines starting with 1-6 # characters:
    #   # Heading 1       → level 1
    #   ## Heading 2      → level 2
    #   ### Heading 3     → level 3
    headings = []
    for line in raw_text.split('\n'):
        heading_match = re.match(r'^(#{1,6})\s+(.+)$', line.strip())
        if heading_match:
            level = len(heading_match.group(1))  # Number of # characters
            title = heading_match.group(2).strip()
            headings.append({
                'level': level,
                'title': title,
            })

    # -------------------------------------------------------------------------
    # STEP 3: Convert Markdown → HTML → Plain text
    # -------------------------------------------------------------------------
    # Step 3a: Markdown → HTML
    # The markdown library parses the Markdown syntax and produces HTML.
    # Extensions we enable:
    #   - 'extra': Adds support for tables, footnotes, abbreviations
    #   - 'codehilite': Processes code blocks (we strip them later, but
    #                    this ensures they're properly identified)
    #   - 'toc': Table of contents processing
    html_content = markdown.markdown(
        raw_text,
        extensions=['extra', 'codehilite', 'toc'],
    )

    # Step 3b: HTML → Plain text using BeautifulSoup
    # BeautifulSoup parses the HTML and get_text() extracts only the visible
    # text content, stripping all HTML tags.
    #
    # separator='\n' inserts a newline between different HTML elements.
    # Without it, text from adjacent elements gets concatenated:
    #   <h1>Title</h1><p>Body</p> → "TitleBody" (bad)
    #   With separator: "Title\nBody" (good)
    soup = BeautifulSoup(html_content, 'html.parser')
    plain_text = soup.get_text(separator='\n')

    # -------------------------------------------------------------------------
    # STEP 4: Clean up the plain text
    # -------------------------------------------------------------------------
    # After HTML stripping, we may have:
    #   - Multiple consecutive blank lines (from block elements)
    #   - Leading/trailing whitespace on lines
    #   - Leftover special characters

    # Remove excessive blank lines (3+ newlines → 2 newlines)
    # WHY keep double newlines? They represent paragraph breaks.
    # Single newlines within a paragraph should stay.
    plain_text = re.sub(r'\n{3,}', '\n\n', plain_text)

    # Strip leading/trailing whitespace from each line
    lines = [line.strip() for line in plain_text.split('\n')]
    plain_text = '\n'.join(lines)

    # Remove leading/trailing whitespace from the entire text
    plain_text = plain_text.strip()

    # -------------------------------------------------------------------------
    # STEP 5: Build the result
    # -------------------------------------------------------------------------
    result = {
        'text': plain_text,
        'raw_text': raw_text,
        'char_count': len(plain_text),
        'line_count': len(raw_text.split('\n')),
        'headings': headings,
    }

    logger.info(
        f"Markdown extraction complete: {file_path.name} — "
        f"{result['char_count']} chars, {result['line_count']} lines, "
        f"{len(headings)} headings found"
    )

    return result
