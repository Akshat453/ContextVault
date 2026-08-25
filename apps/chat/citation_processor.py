"""
CitationProcessor — Extracts and formats source citations from GPT answers.

==========================================================================
HOW CITATION EXTRACTION WORKS
==========================================================================
The PromptBuilder numbers chunks as [1], [2], [3], etc.
The system prompt instructs GPT to cite using these numbers.

GPT produces an answer like:
  "To rollback a deployment, run kubectl rollout undo [1].
   Check the pod status afterward [2]. If issues persist,
   consult the troubleshooting guide [1][3]."

This processor:
  1. Uses regex to find all [N] patterns in the answer
  2. Maps each number back to the original chunk
  3. Builds a structured citations dict
  4. Appends a "Sources:" section at the end

==========================================================================
REGEX PATTERN: r'\[(\d+)\]'
==========================================================================
  \[     → literal [ character (escaped because [ is special in regex)
  (\d+)  → capture group: one or more digits (1, 2, 15, etc.)
  \]     → literal ] character

  Matches: [1], [2], [15]
  Does NOT match: [a], [], [1a], [[1]]

  re.findall() returns just the captured group: ['1', '2', '15']
  Not the full match '[1]', '[2]', '[15]'

==========================================================================
WHY ONLY INCLUDE CITED SOURCES (NOT ALL CHUNKS)?
==========================================================================
If we sent 5 chunks to GPT but it only cited [1] and [3]:
  - Chunks 2, 4, 5 weren't useful for this specific question
  - Including them as "sources" would be misleading
  - The user should see ONLY the documents that contributed to the answer
  - This builds trust: "Here's exactly where this answer came from"
"""

import logging
import re
from collections import OrderedDict

from apps.ingestion.github_metadata import extract_github_result_fields

logger = logging.getLogger(__name__)


class CitationProcessor:
    """
    Extracts citation markers from GPT answers and maps them to source chunks.

    Usage:
        processor = CitationProcessor()
        result = processor.extract_citations(answer_text, chunks)
        formatted = processor.format_answer_with_sources(answer_text, result)
    """

    @staticmethod
    def extract_citations(answer_text: str, chunks: list[dict]) -> dict:
        """
        Find all [N] citation markers in the answer and map to source chunks.

        Args:
            answer_text: The GPT-generated answer text.
            chunks: The list of chunks that were sent to GPT (1-indexed).
                    chunks[0] corresponds to [1], chunks[1] to [2], etc.

        Returns:
            {
                "citations": {
                    "1": {
                        "document_title": "Incident Runbook",
                        "team_owner": "SRE",
                        "doc_category": "runbook",
                        "chunk_preview": "First 150 chars...",
                        "document_id": "uuid-string"
                    },
                    "3": { ... }
                },
                "sources": [
                    {
                        "document_title": "Incident Runbook",
                        "document_id": "uuid",
                        "team_owner": "SRE",
                        "doc_category": "runbook"
                    }
                ],
                "citation_count": 2
            }
        """
        if not answer_text or not chunks:
            return {
                'citations': {},
                'sources': [],
                'citation_count': 0,
            }

        # -----------------------------------------------------------------
        # STEP 1: Find all [N] markers using regex
        # -----------------------------------------------------------------
        raw_matches = re.findall(r'\[(\d+)\]', answer_text)

        # Deduplicate while preserving order (if [1] appears 3 times, count once)
        seen = set()
        unique_numbers = []
        for num in raw_matches:
            if num not in seen:
                seen.add(num)
                unique_numbers.append(num)

        # -----------------------------------------------------------------
        # STEP 2: Map each number to its chunk
        # -----------------------------------------------------------------
        citations = {}
        for num_str in unique_numbers:
            idx = int(num_str) - 1  # Convert 1-indexed to 0-indexed
            if 0 <= idx < len(chunks):
                chunk = chunks[idx]
                chunk_text = chunk.get('chunk_text', '')
                preview = chunk_text[:150]
                if len(chunk_text) > 150:
                    preview += '...'

                page_primary = chunk.get('page_primary')
                page_numbers = chunk.get('page_numbers', [])
                section_heading = chunk.get('section_heading')
                doc_id = chunk.get('document_id', '')
                chunk_id = chunk.get('chunk_id') or chunk.get('id')
                source_type = chunk.get('source_type', '')

                viewer_url = None
                if source_type == 'pdf' and page_primary:
                    viewer_url = f"/documents/{doc_id}?page={page_primary}&highlight={chunk_id or ''}"
                elif source_type == 'pdf' and section_heading:
                    viewer_url = f"/documents/{doc_id}?section={section_heading}&highlight={chunk_id or ''}"

                citation = {
                    'document_title': chunk.get('document_title', 'Unknown'),
                    'team_owner': chunk.get('team_owner', 'Unknown'),
                    'doc_category': chunk.get('doc_category', 'Unknown'),
                    'chunk_preview': preview,
                    'citation_excerpt': chunk_text,
                    'document_id': doc_id,
                    'chunk_id': chunk_id,
                    'chunk_index': chunk.get('chunk_index'),
                    'char_start': chunk.get('char_start'),
                    'char_end': chunk.get('char_end'),
                    'page_primary': page_primary,
                    'page_numbers': page_numbers,
                    'section_heading': section_heading,
                    'source_type': source_type,
                    'viewer_url': viewer_url,
                    'code_type': chunk.get('code_type') or chunk.get('metadata', {}).get('code_type'),
                    'language': chunk.get('language') or chunk.get('metadata', {}).get('language'),
                    'function_name': chunk.get('function_name') or chunk.get('metadata', {}).get('function_name'),
                    'chunk_preview': preview,
                }
                citation.update(
                    extract_github_result_fields(
                        source_type=source_type,
                        document_title=citation['document_title'],
                        metadata=chunk.get('metadata') or {
                            'repo_name': chunk.get('repo_name'),
                            'branch': chunk.get('branch'),
                            'file_path': chunk.get('file_path'),
                            'file_name': chunk.get('file_name'),
                            'file_extension': chunk.get('file_extension'),
                            'file_type': chunk.get('file_type'),
                            'github_url': chunk.get('github_url'),
                            'start_line': chunk.get('start_line'),
                            'end_line': chunk.get('end_line'),
                        },
                        source_url=chunk.get('github_url'),
                    )
                )
                citations[num_str] = citation

        # -----------------------------------------------------------------
        # STEP 3: Build unique sources list (deduplicated by document_id)
        # -----------------------------------------------------------------
        # Multiple chunks might come from the same document.
        # We want unique documents in the sources list.
        seen_docs = OrderedDict()
        for num_str, citation in citations.items():
            doc_id = citation['document_id']
            if doc_id and doc_id not in seen_docs:
                seen_docs[doc_id] = {
                    'document_title': citation['document_title'],
                    'document_id': doc_id,
                    'team_owner': citation['team_owner'],
                    'doc_category': citation['doc_category'],
                    'source_type': citation.get('source_type', ''),
                    'repo_name': citation.get('repo_name'),
                    'file_path': citation.get('file_path'),
                    'file_type': citation.get('file_type'),
                    'github_url': citation.get('github_url'),
                }

        sources = list(seen_docs.values())

        logger.info(
            f"Citations extracted: {len(citations)} citations "
            f"from {len(sources)} unique source documents"
        )

        return {
            'citations': citations,
            'sources': sources,
            'citation_count': len(citations),
        }

    @staticmethod
    def format_answer_with_sources(
        answer_text: str,
        citation_result: dict,
    ) -> str:
        """
        Append a "Sources:" section to the answer text.

        This creates a self-contained answer that includes both the
        text AND the source references — ready for display in a UI
        or terminal.

        Args:
            answer_text: The GPT-generated answer.
            citation_result: Output from extract_citations().

        Returns:
            Formatted string like:
            "The answer text [1][2]...

            ---
            Sources:
            [1] incident_runbook.md — SRE Team (Runbook)
            [2] deploy_guide.md — Platform Team (Wiki)"
        """
        citations = citation_result.get('citations', {})

        if not citations:
            return answer_text

        # Build the sources section
        source_lines = []
        for num_str, citation in citations.items():
            title = citation['document_title']
            team = citation['team_owner']
            category = citation['doc_category']
            source_lines.append(
                f"[{num_str}] {title} — {team} ({category})"
            )

        sources_section = "\n".join(source_lines)

        formatted = (
            f"{answer_text}\n\n"
            f"---\n"
            f"Sources:\n"
            f"{sources_section}"
        )

        return formatted
