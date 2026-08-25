"""
DocumentChunker — Splits extracted text into smaller chunks for RAG retrieval.

==========================================================================
WHY CHUNK TEXT AT ALL?
==========================================================================
  1. LLM token limits: GPT-4o-mini's context window is ~128K tokens, but
     you don't want to stuff the entire 50-page runbook in the prompt.
     Smaller chunks = more precise answers.

  2. Embedding quality: The embedding model (MiniLM) was trained on
     passages of ~100-500 tokens. Feeding it a 10,000-word document
     produces a mediocre "average" embedding. Short chunks → sharp embeddings.

  3. Retrieval precision: If someone asks "How to rollback a Kubernetes
     deployment?", you want to retrieve the 500-char paragraph about
     rollbacks, not the entire 30-page document.

==========================================================================
HOW RecursiveCharacterTextSplitter WORKS INTERNALLY
==========================================================================
It splits text using a HIERARCHY of separators, trying the "biggest"
natural boundary first, and falling back to smaller ones:

  1. "\\n\\n"  → Split on paragraph breaks (double newline)
  2. "\\n"    → Split on line breaks
  3. " "     → Split on spaces (word boundaries)
  4. ""      → Split on individual characters (last resort)

The algorithm:
  a) Try splitting on "\\n\\n" first. If any resulting piece is still
     larger than chunk_size, move to step b.
  b) Take that oversized piece and try splitting on "\\n".
     If still too large, move to step c.
  c) Split on " " (spaces). If still too large, move to step d.
  d) Split on individual characters (guaranteed to work).

WHY this is smart: It preserves natural document structure.
A paragraph is the best semantic unit → a sentence is second best →
a word boundary is third best → character split is the last resort.

==========================================================================
CHUNK SIZE = 500 CHARACTERS, OVERLAP = 100 CHARACTERS
==========================================================================
Why 500?
  - ~100-125 tokens (at ~4 chars/token for English)
  - Fits well within MiniLM's sweet spot (trained on passages up to 512 tokens)
  - Large enough to contain a meaningful idea
  - Small enough that retrieval is precise

Why 100 overlap?
  - 20% of chunk_size is a common best practice
  - Without overlap, a sentence split across two chunks loses context:
      Chunk 1: "...to deploy, first run kubectl apply -f"
      Chunk 2: "deployment.yaml and then check pod status..."
  - With overlap, chunk 2 starts earlier and captures the full sentence:
      Chunk 2: "first run kubectl apply -f deployment.yaml and then..."

==========================================================================
CONCRETE EXAMPLE
==========================================================================
Input text (3 paragraphs, ~600 chars):

    "Kubernetes uses pods as the smallest deployable unit.
     Each pod runs one or more containers sharing network.

     To deploy, create a deployment.yaml manifest file.
     Run kubectl apply -f deployment.yaml to apply it.

     Monitor with kubectl get pods. If CrashLoopBackOff,
     check logs with kubectl logs pod-name."

With chunk_size=300, chunk_overlap=60:

  Chunk 0 (chars 0-300):
    "Kubernetes uses pods as the smallest deployable unit.
     Each pod runs one or more containers sharing network.

     To deploy, create a deployment.yaml manifest file.
     Run kubectl apply -f deployment.yaml to apply it."

  Chunk 1 (chars 240-600):  ← starts 60 chars before chunk 0 ended
    "Run kubectl apply -f deployment.yaml to apply it.

     Monitor with kubectl get pods. If CrashLoopBackOff,
     check logs with kubectl logs pod-name."

Notice: "Run kubectl apply..." appears in BOTH chunks. This is the
overlap — it ensures that no sentence is cut in half.
"""

import logging
import re

from django.conf import settings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from apps.ingestion.github_metadata import normalize_github_metadata
from apps.ingestion.loaders.code_extractor import CodeExtractor

logger = logging.getLogger(__name__)


class DocumentChunker:
    """
    Splits plain text into overlapping chunks for embedding and retrieval.

    Usage:
        chunker = DocumentChunker()
        chunks = chunker.chunk_text("long document text...", document_id="uuid")
    """

    def __init__(
        self,
        chunk_size: int | None = None,
        chunk_overlap: int | None = None,
    ):
        """
        Initialize the chunker with configurable size and overlap.

        Args:
            chunk_size: Maximum characters per chunk.
                        Defaults to settings.CHUNK_SIZE (800).
            chunk_overlap: Characters of overlap between consecutive chunks.
                           Defaults to settings.CHUNK_OVERLAP (150).

        WHY 800 characters instead of 500?
          - 800 chars ≈ 200 tokens — still well within MiniLM's 512-token sweet spot.
          - Dense technical text (DBMS notes, runbooks) often has a single concept
            spanning 500-700 characters. With chunk_size=500, that concept gets
            split across 2 chunks, and NEITHER chunk is semantically strong enough
            to match a paraphrased question.
          - Example: "ACID properties" discussion = Atomicity (150 chars) +
            Consistency (120 chars) + Isolation (130 chars) + Durability (100 chars)
            = ~500 chars. With chunk_size=500, Durability ends up in the next chunk,
            making neither chunk a strong match for "What does ACID stand for?"
          - With chunk_size=800, the entire ACID section fits in one chunk → strong
            semantic signal → better retrieval.

        WHY 150 overlap instead of 100?
          - ~19% of chunk_size (common best practice is 15-25%).
          - Larger overlap ensures sentences split at chunk boundaries are fully
            captured in the next chunk, preserving context continuity.
        """
        self.chunk_size = chunk_size or getattr(settings, 'CHUNK_SIZE', 800)
        self.chunk_overlap = chunk_overlap or getattr(settings, 'CHUNK_OVERLAP', 150)

        # Initialize LangChain's text splitter.
        # We create it once in __init__ and reuse it — the splitter is
        # stateless, so one instance can process many documents.
        self.splitter = RecursiveCharacterTextSplitter(
            chunk_size=self.chunk_size,
            chunk_overlap=self.chunk_overlap,
            length_function=len,  # Count characters, not tokens
            # The separator hierarchy — order matters!
            # The splitter tries the FIRST separator. If a resulting piece is
            # still too large, it moves to the next separator, and so on.
            #
            # WHY this specific order:
            #   1. "\n\n\n" — Major section breaks (3+ newlines in PDFs)
            #   2. "\n\n"  — Paragraph breaks — the best semantic boundary.
            #                 A paragraph typically contains one complete idea.
            #   3. "\n"    — Line breaks — sentence or list item boundaries.
            #   4. ". "    — Sentence boundaries (period + space).
            #                 Better than splitting mid-sentence.
            #   5. " "     — Word boundaries (last resort before char split).
            #   6. ""      — Individual characters (guaranteed to work).
            separators=["\n\n\n", "\n\n", "\n", ". ", " ", ""],
        )

        logger.info(
            f"DocumentChunker initialized: "
            f"chunk_size={self.chunk_size}, chunk_overlap={self.chunk_overlap}"
        )
        self.code_extractor = CodeExtractor()

    def estimate_tokens(self, text: str) -> int:
        """
        Rough estimate of token count from character count.

        The rule of thumb for English text:
            1 token ≈ 4 characters  →  tokens ≈ len(text) / 4

        Or equivalently:
            1 token ≈ 0.75 words  →  tokens ≈ word_count * 1.3

        WHY this works:
          - GPT tokenizers split on word boundaries and subwords
          - Common words like "the", "is", "and" are 1 token each
          - Longer words like "deployment" might be 2 tokens
          - On average, English text runs ~4 characters per token

        For exact counts you'd use tiktoken, but this estimate is
        sufficient for our use case (tracking approximate token usage).
        """
        # Using character-based estimation (more reliable than word-based)
        return max(1, len(text) // 4)

    def validate_chunks(self, chunks: list[dict]) -> list[dict]:
        """
        Validate chunk quality and warn about problematic chunks.

        Checks:
          - Too small (< 50 chars): Likely a fragment with no semantic value.
            These produce weak embeddings that match everything vaguely.
          - Too large (> 1200 chars): May exceed the embedding model's sweet
            spot. MiniLM was trained on passages up to 512 tokens (~2000 chars),
            but quality degrades beyond ~300 tokens (~1200 chars) because the
            embedding becomes a diluted "average" of too many ideas.

        Args:
            chunks: List of chunk dicts with 'chunk_text' key.

        Returns:
            The same list, filtered to remove very small fragments.
            Large chunks are kept but warned about.
        """
        valid = []
        too_small = 0
        too_large = 0

        for chunk in chunks:
            text = chunk.get('chunk_text', '')
            if len(text) < 50:
                too_small += 1
                logger.warning(
                    f"Chunk {chunk.get('chunk_index', '?')} too small "
                    f"({len(text)} chars): \"{text[:40]}...\""
                )
                continue  # Skip fragments — they pollute the vector space
            if len(text) > 1200:
                too_large += 1
                logger.warning(
                    f"Chunk {chunk.get('chunk_index', '?')} very large "
                    f"({len(text)} chars) — embedding quality may degrade"
                )
            valid.append(chunk)

        if too_small > 0:
            logger.info(f"Validation: removed {too_small} tiny chunks (< 50 chars)")
        if too_large > 0:
            logger.info(f"Validation: {too_large} chunks exceed 1200 chars (kept but warned)")

        return valid

    def chunk_text(self, text: str, document_id: str, metadata: dict | None = None) -> list[dict]:
        """
        Split text into chunks and return structured metadata for each.

        Args:
            text: The full extracted text from a document.
            document_id: UUID of the Document in PostgreSQL.
            metadata: Optional dictionary containing extraction metadata like page mapping.

        Returns:
            List of dicts, one per chunk:
                {
                    "chunk_text": "The actual text content...",
                    "chunk_index": 0,  # Position in document (0-based)
                    "token_count": 125,  # Approximate token count
                    "document_id": "uuid-string"
                }

        WHY we track chunk_index:
          - Preserves reading order for citation display
          - Enables "show surrounding context" — retrieve chunk N,
            then also show chunks N-1 and N+1
          - Helps debug: "why did chunk 47 have garbage text?"
        """
        if not text or not text.strip():
            logger.warning(f"Empty text provided for document {document_id}")
            return []

        if metadata and metadata.get('source_type') == 'github':
            return self._chunk_github_text(text=text, document_id=document_id, metadata=metadata)

        # split_text() applies the recursive splitting algorithm
        # and returns a list of strings, each within chunk_size.
        raw_chunks = self.splitter.split_text(text)

        chunks = []
        last_index = 0
        for index, chunk_text in enumerate(raw_chunks):
            chunk_text_stripped = chunk_text.strip()
            if not chunk_text_stripped:
                continue

            # Find the position of this chunk in the original text
            char_start = text.find(chunk_text_stripped, last_index)
            if char_start == -1:
                char_start = last_index
            
            char_end = char_start + len(chunk_text_stripped)
            last_index = char_start + 1
            
            # Map to pages if we have page metadata
            page_numbers = []
            page_primary = None
            
            pages_data = None
            if metadata:
                if 'pages' in metadata:
                    pages_data = metadata['pages']
                elif 'metadata' in metadata and 'pages' in metadata['metadata']:
                    pages_data = metadata['metadata']['pages']
            
            if pages_data:
                page_overlaps = {}
                for page in pages_data:
                    p_start = page.get('char_start', 0)
                    p_end = page.get('char_end', 0)
                    p_num = page.get('page_number', 1)
                    
                    # Calculate overlap
                    overlap_start = max(char_start, p_start)
                    overlap_end = min(char_end, p_end)
                    if overlap_end > overlap_start:
                        overlap = overlap_end - overlap_start
                        page_overlaps[p_num] = overlap
                        page_numbers.append(p_num)
                
                if page_overlaps:
                    page_primary = max(page_overlaps.items(), key=lambda x: x[1])[0]

            # Section heading extraction
            section_heading = None
            if metadata and 'source_type' in metadata:
                from .utils.heading_extractor import HeadingExtractor
                if metadata['source_type'] == 'markdown':
                    headings = HeadingExtractor.extract_headings_markdown(text)
                else:
                    headings = HeadingExtractor.extract_headings_pdf(text)
                section_heading = HeadingExtractor.get_nearest_heading(headings, char_start)

            chunks.append({
                'chunk_text': chunk_text_stripped,
                'chunk_index': index,
                'token_count': self.estimate_tokens(chunk_text_stripped),
                'document_id': str(document_id),
                'char_start_in_doc': char_start,
                'char_end_in_doc': char_end,
                'page_numbers': page_numbers,
                'page_primary': page_primary,
                'section_heading': section_heading
            })

        # Validate chunks — remove tiny fragments, warn about oversized ones
        chunks = self.validate_chunks(chunks)

        # Re-index after validation (removing tiny chunks may create gaps)
        for i, chunk in enumerate(chunks):
            chunk['chunk_index'] = i

        logger.info(
            f"Document {str(document_id)[:8]}... chunked into {len(chunks)} chunks "
            f"(avg {sum(c['token_count'] for c in chunks) // max(len(chunks), 1)} tokens/chunk)"
        )

        return chunks

    def _chunk_github_text(self, text: str, document_id: str, metadata: dict) -> list[dict]:
        github_metadata = normalize_github_metadata(
            (metadata.get('metadata') or {}).get('github') or metadata.get('github') or metadata,
            document_title=metadata.get('title', ''),
            source_url=metadata.get('source_url'),
        )
        file_type = github_metadata['file_type']

        if file_type == 'code':
            chunks = self._chunk_github_code(
                text=text,
                document_id=document_id,
                github_metadata=github_metadata,
            )
        else:
            chunks = self._chunk_github_text_file(
                text=text,
                document_id=document_id,
                github_metadata=github_metadata,
            )

        chunks = self.validate_chunks(chunks)
        for index, chunk in enumerate(chunks):
            chunk['chunk_index'] = index
        return chunks

    def _chunk_github_code(self, text: str, document_id: str, github_metadata: dict) -> list[dict]:
        language = github_metadata.get('file_extension', '').lstrip('.')
        units = self.code_extractor.extract_by_language(
            content=text,
            file_path=github_metadata['file_path'],
            github_url=github_metadata.get('github_url') or '',
            language=language,
        )
        chunks = []
        if not units:
            return self._chunk_github_text_file(text, document_id, github_metadata)

        for index, unit in enumerate(units):
            line_start = unit.get('line_start') or 1
            line_end = unit.get('line_end') or line_start
            unit_metadata = {
                **github_metadata,
                'source_type': 'github',
                'start_line': line_start,
                'end_line': line_end,
                'line_start': line_start,
                'line_end': line_end,
                'language': unit.get('language') or language or 'code',
                'code_type': unit.get('type') or 'module',
                'function_name': unit.get('name', ''),
                'class_name': unit.get('name', '') if unit.get('type') == 'class' else '',
                'docstring': unit.get('docstring', ''),
                'called_functions': unit.get('metadata', {}).get('called_functions', []),
                'imported_names': unit.get('metadata', {}).get('imported_names', []),
                'base_classes': unit.get('metadata', {}).get('base_classes', []),
                'arguments': unit.get('metadata', {}).get('arguments', []),
                'code_preview': self.code_extractor._preview(unit.get('code', ''), limit=500),
            }
            chunks.append({
                'chunk_text': unit.get('text_representation') or unit.get('code', ''),
                'chunk_index': index,
                'token_count': self.estimate_tokens(unit.get('text_representation') or unit.get('code', '')),
                'document_id': str(document_id),
                'char_start_in_doc': None,
                'char_end_in_doc': None,
                'page_numbers': [],
                'page_primary': None,
                'section_heading': None,
                'metadata': unit_metadata,
            })
        return chunks

    def _chunk_github_text_file(self, text: str, document_id: str, github_metadata: dict) -> list[dict]:
        lines = text.splitlines() or ['']
        headings = self._extract_line_headings(lines)
        chunks = []
        start_line = 1
        buffer = []
        buffer_length = 0
        chunk_index = 0

        def flush(end_line: int):
            nonlocal buffer, buffer_length, start_line, chunk_index
            chunk_text = '\n'.join(buffer).strip()
            if not chunk_text:
                buffer = []
                buffer_length = 0
                start_line = end_line + 1
                return
            char_start = self._line_to_char_offset(lines, start_line)
            char_end = self._line_to_char_offset(lines, end_line + 1) - 1
            chunk_metadata = {
                **github_metadata,
                'source_type': 'github',
                'start_line': start_line,
                'end_line': end_line,
                'line_start': start_line,
                'line_end': end_line,
                'language': 'markdown' if github_metadata['file_type'] in {'readme', 'markdown'} else 'config',
                'code_type': None,
            }
            chunks.append({
                'chunk_text': chunk_text,
                'chunk_index': chunk_index,
                'token_count': self.estimate_tokens(chunk_text),
                'document_id': str(document_id),
                'char_start_in_doc': char_start,
                'char_end_in_doc': max(char_start, char_end),
                'page_numbers': [],
                'page_primary': None,
                'section_heading': self._nearest_line_heading(headings, start_line),
                'metadata': chunk_metadata,
            })
            chunk_index += 1
            buffer = []
            buffer_length = 0
            start_line = end_line + 1

        for line_number, line in enumerate(lines, start=1):
            if not buffer:
                start_line = line_number
            is_heading = bool(re.match(r'^(#{1,6})\s+.+$', line.strip()))
            projected_length = buffer_length + len(line) + 1
            if buffer and ((is_heading and buffer_length >= 200) or projected_length > self.chunk_size):
                flush(line_number - 1)
                start_line = line_number
            buffer.append(line)
            buffer_length += len(line) + 1

        if buffer:
            flush(len(lines))

        return chunks

    @staticmethod
    def _extract_line_headings(lines: list[str]) -> list[dict]:
        headings = []
        for line_number, line in enumerate(lines, start=1):
            match = re.match(r'^(#{1,6})\s+(.+)$', line.strip())
            if match:
                headings.append({
                    'line_number': line_number,
                    'title': match.group(2).strip(),
                })
        return headings

    @staticmethod
    def _nearest_line_heading(headings: list[dict], line_number: int) -> str | None:
        nearest = None
        for heading in headings:
            if heading['line_number'] <= line_number:
                nearest = heading['title']
            else:
                break
        return nearest

    @staticmethod
    def _line_to_char_offset(lines: list[str], line_number: int) -> int:
        if line_number <= 1:
            return 0
        prefix = '\n'.join(lines[: line_number - 1])
        return len(prefix) + 1
