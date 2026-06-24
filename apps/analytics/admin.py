"""
Feedback Admin — Register Feedback model in Django admin panel.
"""
# pyrefly: ignore [missing-import]
from django.contrib import admin
from .models import Feedback


@admin.register(Feedback)
class FeedbackAdmin(admin.ModelAdmin):
    """Custom admin view for Feedback model."""

    list_display = [
        'rating_icon',        # 👍 or 👎 visual indicator
        'rating',             # helpful / not_helpful
        'query_preview',      # What query was this feedback for?
        'has_comment',        # Did the user leave a comment?
        'created_at',
    ]

    list_filter = [
        'rating',             # Filter: show only "not_helpful" feedback
        'created_at',
    ]

    search_fields = [
        'comment',                    # Search feedback comments
        'search_log__query_text',     # Search by the original query
    ]

    readonly_fields = [
        'id',
        'search_log',
        'created_at',
    ]

    # --- Custom display methods ---

    @admin.display(description='')
    def rating_icon(self, obj):
        """Show a visual icon for the rating."""
        return '👍' if obj.rating == Feedback.Rating.HELPFUL else '👎'

    @admin.display(description='Query')
    def query_preview(self, obj):
        """Show the query that was rated."""
        query = obj.search_log.query_text
        return query[:50] + '...' if len(query) > 50 else query

    @admin.display(description='Comment?', boolean=True)
    def has_comment(self, obj):
        """Show whether the user left a comment with their rating."""
        return bool(obj.comment)
