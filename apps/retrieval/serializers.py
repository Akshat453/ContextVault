"""
SearchLog Serializers — Convert SearchLog model instances to/from JSON.

Two serializers:
  1. SearchLogSerializer — Full read-only representation for viewing search history
  2. SearchLogCreateSerializer — Used internally when the system logs a new search
"""
from rest_framework import serializers
from .models import SearchLog


class SearchLogSerializer(serializers.ModelSerializer):
    """
    Full serializer for SearchLog — used for analytics and search history views.

    All fields are read-only because search logs are created by the system,
    not by users directly. Users trigger searches via the /api/chat/ask/
    endpoint; the system creates the log automatically.
    """
    # Include feedback status so the frontend knows if this search was rated
    has_feedback = serializers.SerializerMethodField()

    class Meta:
        model = SearchLog
        fields = [
            'id',
            'query_text',
            'response_text',
            'confidence_score',
            'response_time_ms',
            'retrieved_chunk_ids',
            'citation_sources',
            'top_reranker_score',
            'has_feedback',
            'created_at',
        ]
        read_only_fields = fields  # Everything is read-only

    def get_has_feedback(self, obj):
        """
        Check if this search has been rated by the user.

        Returns True/False. The frontend uses this to show/hide
        the feedback buttons (no point showing thumbs-up if already rated).

        WHY hasattr check? If the related Feedback doesn't exist,
        accessing obj.feedback raises RelatedObjectDoesNotExist.
        hasattr returns False in that case.
        """
        return hasattr(obj, 'feedback') and obj.feedback is not None


class SearchLogCreateSerializer(serializers.ModelSerializer):
    """
    Serializer for creating a new SearchLog entry.

    Used internally by the chat/retrieval pipeline — not exposed directly
    to users. The pipeline creates a log entry with the query, then updates
    it with the response after the LLM generates an answer.
    """
    class Meta:
        model = SearchLog
        fields = [
            'query_text',
            'response_text',
            'confidence_score',
            'response_time_ms',
            'retrieved_chunk_ids',
            'citation_sources',
            'top_reranker_score',
        ]

