"""
Feedback Serializers — Convert Feedback model instances to/from JSON.

Two serializers:
  1. FeedbackSerializer — Full representation for reading feedback data
  2. FeedbackCreateSerializer — Used when a user submits a rating
"""
from rest_framework import serializers
from .models import Feedback


class FeedbackSerializer(serializers.ModelSerializer):
    """
    Full serializer for Feedback — used for analytics views.

    Includes the human-readable rating label and the related query text
    so you can see feedback in context without an extra API call.
    """
    rating_display = serializers.CharField(
        source='get_rating_display',
        read_only=True
    )
    # Pull in the query text so analytics views can show:
    # "👎 Not Helpful — How do I deploy to staging?"
    query_text = serializers.CharField(
        source='search_log.query_text',
        read_only=True
    )

    class Meta:
        model = Feedback
        fields = [
            'id',
            'search_log',
            'rating',
            'rating_display',
            'comment',
            'query_text',
            'created_at',
        ]
        read_only_fields = ['id', 'created_at']


class FeedbackCreateSerializer(serializers.ModelSerializer):
    """
    Serializer for submitting new feedback.

    The user provides:
      - search_log: UUID of the search they're rating
      - rating: 'helpful' or 'not_helpful'
      - comment: optional explanation

    Validation:
      - DRF automatically validates that search_log is a valid UUID
        pointing to an existing SearchLog record.
      - DRF validates that rating is one of the valid choices.
      - The OneToOneField constraint prevents duplicate feedback
        (Django raises IntegrityError → DRF returns 400).
    """
    class Meta:
        model = Feedback
        fields = [
            'search_log',
            'rating',
            'comment',
        ]
