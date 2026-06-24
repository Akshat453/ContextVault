"""
Chunk Serializers — Convert Chunk model instances to/from JSON.

Two serializers:
  1. ChunkSerializer — Full representation with document title for display
  2. ChunkListSerializer — Lightweight version for list endpoints (no full text)
"""
from rest_framework import serializers
from .models import Chunk


class ChunkSerializer(serializers.ModelSerializer):
    """
    Full serializer for Chunk — includes the parent document's title.

    Used when displaying search results: the user needs to see which
    document each chunk came from, not just a UUID.
    """
    # Pull the document's title into the chunk response
    # WHY? Without this, the API would return document: "uuid-abc-123"
    # which is meaningless to the user. They need to see "Kubernetes Runbook".
    document_title = serializers.CharField(
        source='document.title',
        read_only=True
    )

    class Meta:
        model = Chunk
        fields = [
            'id',
            'document',          # UUID of parent document
            'document_title',    # Human-readable title of parent document
            'chunk_text',
            'chunk_index',
            'token_count',
            'qdrant_point_id',
            'created_at',
        ]
        read_only_fields = [
            'id',
            'created_at',
        ]


class ChunkListSerializer(serializers.ModelSerializer):
    """
    Lightweight serializer for listing chunks — omits full chunk_text.

    WHY a separate list serializer?
    If a document has 200 chunks, loading all their full text in a list
    endpoint wastes bandwidth. This serializer shows metadata only.
    The frontend can request the full text via the detail endpoint.
    """
    document_title = serializers.CharField(
        source='document.title',
        read_only=True
    )
    # Show a preview of the chunk text (first 100 chars)
    text_preview = serializers.SerializerMethodField()

    class Meta:
        model = Chunk
        fields = [
            'id',
            'document',
            'document_title',
            'text_preview',      # First 100 chars instead of full text
            'chunk_index',
            'token_count',
            'qdrant_point_id',
            'created_at',
        ]

    def get_text_preview(self, obj):
        """Return first 100 characters of chunk text with ellipsis."""
        if len(obj.chunk_text) > 100:
            return obj.chunk_text[:100] + '...'
        return obj.chunk_text
