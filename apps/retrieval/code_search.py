"""
Metadata-aware search helpers for indexed code chunks.
"""

from __future__ import annotations

from apps.ingestion.github_metadata import extract_github_result_fields
from apps.ingestion.models import Chunk


class CodeSearchEngine:
    DB_HINTS = ['db', 'database', 'postgres', 'mysql', 'redis', 'sqlalchemy', 'django.db']

    def definition_search(self, name: str, top_k: int = 10) -> list[dict]:
        symbol = (name or '').strip()
        if not symbol:
            return []
        queryset = Chunk.objects.filter(
            document__source_type='github',
            metadata__file_type='code',
            metadata__function_name=symbol,
        ).select_related('document')[:top_k]
        return [self._chunk_to_result(chunk, exact_match_boost=1.0) for chunk in queryset]

    def file_search(self, query: str, top_k: int = 10) -> list[dict]:
        text = (query or '').strip()
        if not text:
            return []
        queryset = Chunk.objects.filter(
            document__source_type='github',
            metadata__file_type='code',
            metadata__file_path__icontains=text,
        ).select_related('document')[:top_k]
        return [self._chunk_to_result(chunk, exact_match_boost=0.8) for chunk in queryset]

    def structure_search(self, query: str, top_k: int = 10) -> list[dict]:
        text = (query or '').lower()
        terms = [hint for hint in self.DB_HINTS if hint in text]
        queryset = Chunk.objects.filter(
            document__source_type='github',
            metadata__file_type='code',
        ).select_related('document')
        matches = []
        for chunk in queryset:
            calls = ' '.join(chunk.metadata.get('called_functions', []))
            imports = ' '.join(chunk.metadata.get('imported_names', []))
            if terms and any(term in f"{calls} {imports}".lower() for term in terms):
                matches.append(self._chunk_to_result(chunk, exact_match_boost=0.7))
            if len(matches) >= top_k:
                break
        return matches

    @staticmethod
    def _chunk_to_result(chunk: Chunk, exact_match_boost: float = 0.0) -> dict:
        metadata = chunk.metadata or {}
        result = {
            'chunk_id': str(chunk.id),
            'chunk_text': chunk.chunk_text,
            'document_id': str(chunk.document_id),
            'document_title': chunk.document.title,
            'team_owner': chunk.document.team_owner,
            'doc_category': chunk.document.doc_category,
            'source_type': chunk.document.source_type,
            'chunk_index': chunk.chunk_index,
            'qdrant_point_id': chunk.qdrant_point_id,
            'page_primary': chunk.page_primary,
            'page_numbers': chunk.page_numbers,
            'section_heading': chunk.section_heading,
            'metadata': metadata,
            'code_search_score': exact_match_boost,
            'code_type': metadata.get('code_type'),
            'language': metadata.get('language'),
            'function_name': metadata.get('function_name'),
        }
        result.update(
            extract_github_result_fields(
                source_type=chunk.document.source_type,
                document_title=chunk.document.title,
                metadata=metadata,
                source_url=chunk.document.source_url,
            )
        )
        return result
