"""
Feedback Model — Captures user ratings on AI-generated answers.

WHY collect feedback?
  1. Quality measurement: "What % of answers are helpful?" is your #1 metric.
  2. Fine-tuning signals: Unhelpful answers reveal where your chunking strategy,
     retrieval, or prompt engineering needs improvement.
  3. Stakeholder reporting: "85% of answers rated helpful" is a powerful stat
     for your internship presentation.

Design decisions:
  - Binary rating (helpful/not_helpful) instead of 1-5 stars because:
    a) Users are more likely to click a simple thumbs-up/down than pick a number
    b) Binary ratings have much higher response rates in practice
    c) The data is easier to analyze and report on
  - Optional comment field for users who want to explain WHY it was bad

Relationships:
  SearchLog --< Feedback (OneToOne: each search gets at most one rating)
"""
import uuid

from django.conf import settings
from django.db import models


class Feedback(models.Model):
    """
    A user's rating on a specific search result.

    Each SearchLog can have at most one Feedback (enforced by OneToOneField).
    """

    class Rating(models.TextChoices):
        """Binary rating — simple and effective."""
        HELPFUL = 'helpful', 'Helpful'
        NOT_HELPFUL = 'not_helpful', 'Not Helpful'

    # =========================================================================
    # FIELDS
    # =========================================================================

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
        help_text="Unique identifier for this feedback"
    )

    # --- Link to the search that was rated ---
    search_log = models.OneToOneField(
        'retrieval.SearchLog',
        on_delete=models.CASCADE,
        related_name='feedback',
        help_text="The search result this feedback is about"
    )
    # WHY OneToOneField instead of ForeignKey?
    # Each search should have at most ONE rating. OneToOneField enforces this
    # at the database level — PostgreSQL will reject a second feedback for
    # the same search_log.
    #
    # WHY CASCADE? If a search log is deleted, its feedback is meaningless.
    #
    # WHY related_name='feedback'? So you can write:
    #   search_log.feedback  → get the feedback for a search (or None)
    #   search_log.feedback.rating  → 'helpful' or 'not_helpful'

    rating = models.CharField(
        max_length=20,
        choices=Rating.choices,
        help_text="Whether the user found the answer helpful or not"
    )

    comment = models.TextField(
        blank=True,
        default='',
        help_text="Optional free-text explanation of the rating "
                  "(e.g., 'The answer was about the wrong service')"
    )
    # WHY optional? Most users won't write a comment — forcing it would
    # drastically reduce feedback submission rates. The rating alone is
    # valuable; the comment is a bonus.

    created_at = models.DateTimeField(
        auto_now_add=True,
        help_text="When the feedback was submitted"
    )

    class Meta:
        db_table = 'feedback'
        ordering = ['-created_at']
        verbose_name = 'Feedback'
        verbose_name_plural = 'Feedback'  # "Feedback" is already plural

    def __str__(self):
        """Example: "👍 Helpful — How do I deploy to staging?" """
        icon = '👍' if self.rating == self.Rating.HELPFUL else '👎'
        query_preview = str(self.search_log.query_text)[:50]
        return f"{icon} {self.get_rating_display()} — {query_preview}"


class UserSearchQuota(models.Model):
    """
    Tracks per-user daily search usage for authenticated requests.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name='search_quotas',
    )
    session_id = models.CharField(max_length=128, blank=True, default='')
    quota_date = models.DateField(db_index=True)
    search_count = models.PositiveIntegerField(default=0)
    reset_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'user_search_quotas'
        ordering = ['-quota_date', '-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'quota_date'],
                condition=models.Q(user__isnull=False),
                name='uniq_user_search_quota_per_day',
            )
        ]

    def __str__(self):
        owner = self.user_id or self.session_id or 'anonymous'
        return f"{owner} — {self.quota_date} ({self.search_count} searches)"
