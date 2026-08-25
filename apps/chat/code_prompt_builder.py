"""
Code-aware prompt builder that extends the base prompt format.
"""

from __future__ import annotations

from .prompt_builder import PromptBuilder


CODE_SYSTEM_ADDITION = """When answering questions about code:
- Always mention the file path and line numbers when available.
- Show a short code snippet if it helps and stays concise.
- Mention important called functions or dependencies when present.
- Provide the GitHub link if available in the context."""


class CodePromptBuilder(PromptBuilder):
    def build_prompt(self, query: str, chunks: list[dict]) -> list[dict]:
        messages = super().build_prompt(query, chunks)
        if any(
            (
                chunk.get('source_type') == 'github'
                and (chunk.get('file_type') == 'code' or chunk.get('metadata', {}).get('file_type') == 'code')
            )
            or chunk.get('metadata', {}).get('code_type')
            for chunk in chunks
        ):
            messages[0]['content'] = f"{messages[0]['content']}\n\n{CODE_SYSTEM_ADDITION}"

            context_parts = []
            for i, chunk in enumerate(chunks, start=1):
                metadata = chunk.get('metadata', {})
                is_code_chunk = (
                    chunk.get('source_type') == 'github'
                    and (chunk.get('file_type') == 'code' or metadata.get('file_type') == 'code')
                ) or metadata.get('code_type')
                if is_code_chunk:
                    code_preview = metadata.get('code_preview') or chunk.get('chunk_text', '')[:200]
                    context_parts.append(
                        f"[{i}] Function: {metadata.get('function_name') or metadata.get('code_type') or 'code'} | "
                        f"File: {chunk.get('file_path') or metadata.get('file_path', 'unknown')} "
                        f"(L{chunk.get('start_line') or metadata.get('start_line') or '?'}-"
                        f"{chunk.get('end_line') or metadata.get('end_line') or '?'})\n"
                        f"    GitHub: {chunk.get('github_url') or metadata.get('github_url', '')}\n"
                        f"    Purpose: {metadata.get('docstring') or 'No description provided'}\n"
                        f"    Code preview: {code_preview}"
                    )
            if context_parts:
                messages[1]['content'] += "\n\nCODE CHUNKS:\n" + "\n\n".join(context_parts)
        return messages
