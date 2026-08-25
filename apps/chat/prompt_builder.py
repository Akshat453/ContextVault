"""
PromptBuilder — Constructs the messages list for the LLM (Groq / Llama 3.3).

==========================================================================
WHY A SEPARATE PROMPT BUILDER?
==========================================================================
The prompt is the most critical part of your RAG system. It determines:
  - Whether the LLM uses ONLY the provided context (no hallucination)
  - Whether citations are formatted correctly ([1], [2], etc.)
  - The tone and detail level of the answer

Putting prompt logic in its own class lets you:
  - Test prompts independently from the LLM
  - A/B test different prompt strategies
  - Swap prompts without touching the LLM service
  - Version-control prompt changes separately

==========================================================================
MESSAGE STRUCTURE: system vs user
==========================================================================
Our PromptBuilder returns messages in a provider-agnostic format:

  system: "You are a helpful assistant who..."
    → Sets the AI's persona and behavior RULES
    → The LLM treats this as a persistent instruction
    → Think of it as the "job description" for the AI
    → Groq receives this directly (OpenAI-compatible format)

  user: "Context: ... Question: ..."
    → The actual input the AI processes
    → Contains the retrieved chunks AND the question
    → Think of it as the "work assignment"

WHY separate them?
  - System prompt stays constant across all queries
  - User message changes every time
  - LLMs give higher priority to system instructions
  - OpenAI, Gemini, and Groq all support this pattern

==========================================================================
WHY NUMBER THE CHUNKS [1], [2], etc.?
==========================================================================
Without numbering:
  GPT says: "According to the runbook, you should..."
  User thinks: "WHICH runbook? Where? How do I find it?"

With numbering:
  GPT says: "According to [1], you should run kubectl rollout undo [2]."
  User sees: [1] = incident_runbook.md — SRE Team
  User can: Click [1] to see the source document

Numbering creates a CONTRACT:
  - GPT knows to use [1], [2] for citations
  - CitationProcessor knows to extract [1], [2] with regex
  - Frontend knows to link [1], [2] to documents

==========================================================================
WHY METADATA IN CHUNK LABELS?
==========================================================================
  [1] Source: auth_service README | Team: Backend | Category: README

This tells GPT:
  - The TITLE of the source document (so it can say "the auth README")
  - The TEAM that owns it (so it can say "maintained by the Backend team")
  - The CATEGORY (so it distinguishes runbooks from ADRs from wikis)

Without metadata, GPT would just see numbered text blocks and couldn't
reference them meaningfully in citations.
"""

import logging

from django.conf import settings
from apps.core.org_config import build_org_prompt_addition
from apps.ingestion.github_metadata import normalize_github_metadata

logger = logging.getLogger(__name__)

# ===========================================================================
# SYSTEM PROMPT — The "job description" for the AI
# ===========================================================================
# This prompt is the guardrail against hallucination. Every rule here
# constrains the LLM to behave as a LOOKUP TOOL, not a creative writer.

SYSTEM_PROMPT = """You are an internal engineering knowledge assistant for a software engineering organization.

Your role is to answer technical questions using ONLY the provided context from internal documents.

RULES:
1. Answer ONLY from the provided context. Do NOT use external knowledge.
2. If the context does not contain sufficient information to answer the question, say explicitly: "I could not find sufficient information in the knowledge base to answer this question."
3. NEVER hallucinate, invent, or guess information. If unsure, say so.
4. Always cite your sources using inline citations like [1], [2], etc.
5. Be concise, technical, and actionable.
6. When citing, refer to the source by its document title or team when relevant.
7. If multiple sources agree, cite all of them: [1][2].
8. Format your answer with clear structure (bullet points, numbered steps) when appropriate.
9. If the question asks for a procedure, provide step-by-step instructions.
10. If you find contradictory information across sources, mention the discrepancy."""


class PromptBuilder:
    """
    Builds the messages list for the LLM (Groq / Llama 3.3).

    Usage:
        builder = PromptBuilder()
        messages = builder.build_prompt("How to rollback?", chunks)
        tokens = builder.estimate_prompt_tokens(chunks)
    """

    def __init__(self):
        org_addition = build_org_prompt_addition()
        self.system_prompt = SYSTEM_PROMPT
        if org_addition:
            self.system_prompt = f"{SYSTEM_PROMPT}\n\nORGANIZATION CONTEXT:\n{org_addition}"

    def build_prompt(self, query: str, chunks: list[dict]) -> list[dict]:
        """
        Construct the messages list for GPT.

        Args:
            query: The user's natural language question.
            chunks: List of chunk dicts from RetrievalPipeline.
                    Each must have: chunk_text, document_title,
                    team_owner, doc_category.

        Returns:
            List of message dicts (provider-agnostic format):
            [
                {"role": "system", "content": "..."},
                {"role": "user", "content": "..."}
            ]
            Groq accepts this format directly (OpenAI-compatible).
        """
        # Build the context section with numbered chunks
        context_parts = []
        for i, chunk in enumerate(chunks, start=1):
            title = chunk.get('document_title', 'Unknown')
            if chunk.get('source_type') == 'github':
                github_meta = normalize_github_metadata(
                    chunk.get('metadata') or {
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
                    document_title=title,
                    source_url=chunk.get('github_url'),
                )
                line_range = ""
                if github_meta.get('start_line') and github_meta.get('end_line'):
                    line_range = f" | Lines: {github_meta['start_line']}-{github_meta['end_line']}"
                label = (
                    f"[{i}] Source: {github_meta['repo_name']}/{github_meta['file_path']} | "
                    f"Type: {github_meta['file_type']}{line_range}"
                )
            else:
                team = chunk.get('team_owner', 'Unknown')
                category = chunk.get('doc_category', 'Unknown')
                page = chunk.get('page_primary')
                section = chunk.get('section_heading')
                page_str = f" | Page {page}" if page else ""
                section_str = f" | Section: {section}" if section else ""
                label = (
                    f"[{i}] Source: {title}{page_str}{section_str} | "
                    f"Team: {team} | "
                    f"Category: {category}"
                )
            text = chunk.get('chunk_text', '')
            context_parts.append(f"{label}\n{text}")

        context_block = "\n\n".join(context_parts)

        # Build the user message: context + question
        user_message = (
            f"CONTEXT (use ONLY these sources to answer):\n\n"
            f"{context_block}\n\n"
            f"---\n\n"
            f"QUESTION: {query}\n\n"
            f"Remember: Cite sources using [1], [2], etc. "
            f"If the context doesn't contain the answer, say so explicitly."
        )

        messages = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": user_message},
        ]

        # Log token estimate for monitoring
        estimated_tokens = self.estimate_prompt_tokens(chunks)
        logger.info(
            f"Prompt built: {len(chunks)} chunks, "
            f"~{estimated_tokens} estimated tokens"
        )

        if estimated_tokens > 12000:
            logger.warning(
                f"Prompt may be too large: ~{estimated_tokens} tokens. "
                f"Llama 3.3 70B context limit is 128K tokens, but large prompts "
                f"increase latency."
            )

        return messages

    @staticmethod
    def estimate_prompt_tokens(chunks: list[dict]) -> int:
        """
        Rough estimate of prompt token count.

        Llama 3.3 uses its own tokenizer internally.
        Rule of thumb: 1 token ≈ 4 characters for English text.
        We add overhead for the system prompt and formatting.

        This is NOT exact — for precise counting, use the tiktoken library.
        But for cost estimation and limit-checking, this is good enough.

        Args:
            chunks: List of chunk dicts with 'chunk_text'.

        Returns:
            Estimated token count.
        """
        # System prompt tokens (SYSTEM_PROMPT is ~150 words ≈ ~200 tokens)
        system_tokens = 200

        # Chunk text tokens
        chunk_tokens = sum(
            len(chunk.get('chunk_text', '')) // 4
            for chunk in chunks
        )

        # Formatting overhead (labels, separators, question template)
        formatting_tokens = len(chunks) * 30 + 50

        return system_tokens + chunk_tokens + formatting_tokens
