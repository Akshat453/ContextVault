"""
SearchLog Admin — Register SearchLog model in Django admin panel.
"""
from django.contrib import admin
from .models import SearchLog


@admin.register(SearchLog)
class SearchLogAdmin(admin.ModelAdmin):
    """Custom admin view for SearchLog model."""

    list_display = [
        'query_preview',      # First 60 chars of the query
        'confidence_score',   # How confident the system was
        'response_time_ms',   # How long it took
        'num_chunks',         # How many chunks were retrieved
        'has_feedback',       # Whether the user rated this search
        'created_at',
    ]

    list_filter = [
        'created_at',
    ]

    search_fields = [
        'query_text',         # Search through past queries
        'response_text',      # Search through past responses
    ]

    readonly_fields = [
        'id',
        'query_text',
        'response_text',
        'confidence_score',
        'response_time_ms',
        'retrieved_chunk_ids',
        'citation_sources',
        'created_at',
    ]
    # WHY all readonly? Search logs are created by the system pipeline.
    # Manually editing a search log would corrupt the audit trail.

    # --- Custom display methods ---

    @admin.display(description='Query')
    def query_preview(self, obj):
        """Truncate long queries for the list view."""
        if len(obj.query_text) > 60:
            return obj.query_text[:60] + '...'
        return obj.query_text

    @admin.display(description='Chunks Retrieved')
    def num_chunks(self, obj):
        """Count of chunks retrieved for this query."""
        return len(obj.retrieved_chunk_ids) if obj.retrieved_chunk_ids else 0

    @admin.display(description='Rated?', boolean=True)
    def has_feedback(self, obj):
        """Show whether this search has been rated by the user."""
        return hasattr(obj, 'feedback') and obj.feedback is not None
