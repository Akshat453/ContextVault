"""
SearchLog Model — Records every search query and its AI-generated response.

WHY log every search?
  1. Analytics: "What are engineers searching for most?" reveals knowledge gaps.
  2. Quality tracking: Low confidence_score searches reveal where the system struggles.
  3. Debugging: If a user reports a bad answer, you can look up exactly what
     chunks were retrieved and what the LLM saw.
  4. Feedback loop: The Feedback model links to SearchLog, so you can correlate
     user ratings with specific queries and retrieved chunks.

The `retrieved_chunk_ids` and `citation_sources` are JSONFields because:
  - Each search returns a variable number of chunks (usually 3-5)
  - JSON is the simplest way to store a list of IDs without a junction table
  - You'll rarely query *by* these fields, you'll mostly read them for display

Relationships:
  SearchLog --< Feedback (one search can have one feedback rating)
"""
import uuid
from django.db import models


class SearchLog(models.Model):
    """
    A record of a single search query, the AI response, and retrieval metadata.

    Created every time an engineer asks a question through the search/chat API.
    """

    # =========================================================================
    # FIELDS
    # =========================================================================

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
        help_text="Unique identifier for this search event"
    )

    # --- Query ---
    query_text = models.TextField(
        help_text="The natural language question the engineer asked "
                  "(e.g., 'How do I deploy to staging?')"
    )
    # WHY TextField? Questions can be long, especially follow-up questions
    # with context. No point limiting length artificially.

    # --- Response ---
    response_text = models.TextField(
        blank=True,
        default='',
        help_text="The AI-generated answer returned to the user"
    )
    # WHY blank=True? The response is empty initially when the search is
    # logged, then filled in after the LLM generates the answer.

    confidence_score = models.FloatField(
        default=0.0,
        help_text="How confident the system is in the answer (0.0 to 1.0). "
                  "Based on the similarity scores from Qdrant retrieval. "
                  "Low scores mean the question might not be covered by any document."
    )
    # WHY FloatField? Similarity scores from Qdrant are floating point numbers.
    # Range: 0.0 (no relevant documents found) to 1.0 (perfect match).
    # In practice, scores above 0.7 are good, below 0.4 are unreliable.

    response_time_ms = models.PositiveIntegerField(
        default=0,
        help_text="Total time to generate the response, in milliseconds. "
                  "Includes: embedding query + Qdrant search + LLM generation."
    )
    # WHY track response time?
    # 1. SLA monitoring: "Are we answering within 3 seconds?"
    # 2. Performance debugging: If response_time_ms suddenly spikes, something
    #    is wrong (Qdrant overloaded? OpenAI API slow?).
    # 3. Analytics dashboard: "Average response time this week."

    # --- Retrieval Metadata (JSON) ---
    retrieved_chunk_ids = models.JSONField(
        default=list,
        blank=True,
        help_text="List of Chunk UUIDs that were retrieved from Qdrant for this query. "
                  "Example: ['uuid-1', 'uuid-2', 'uuid-3']"
    )
    # WHY JSONField instead of a ManyToManyField?
    # 1. Simpler: No junction table, no extra queries
    # 2. We store the IDs as a snapshot — even if chunks are deleted later,
    #    we still know what was retrieved at the time of the search
    # 3. We rarely need to JOIN on this — it's mostly for debugging display
    #
    # WHY default=list (not default=[])? Using a mutable default like []
    # is a Python bug — all instances would share the SAME list object.
    # default=list creates a NEW empty list for each instance.

    citation_sources = models.JSONField(
        default=list,
        blank=True,
        help_text="List of source documents cited in the answer. "
                  "Example: [{'doc_id': 'uuid', 'title': 'K8s Runbook', 'chunk_index': 3}]"
    )
    # WHY separate from retrieved_chunk_ids? Citations are what the USER sees.
    # Retrieved chunks are what the SYSTEM used internally. They overlap but
    # aren't identical — the LLM might cite 3 documents even though 5 chunks
    # were retrieved (multiple chunks from the same doc).

    top_reranker_score = models.FloatField(
        default=0.0,
        blank=True,
        null=True,
        help_text="The score of the highest-ranked chunk after cross-encoder reranking."
    )
    cache_hit = models.BooleanField(
        default=False,
        help_text="Whether this search was served from the query-result cache.",
    )


    # --- Timestamp ---
    created_at = models.DateTimeField(
        auto_now_add=True,
        db_index=True,
        help_text="When this search was performed"
    )
    # WHY db_index on created_at? Analytics queries like "searches in the last
    # 7 days" need to filter by date. An index makes this fast.

    class Meta:
        db_table = 'search_logs'
        ordering = ['-created_at']  # Most recent searches first
        verbose_name = 'Search Log'
        verbose_name_plural = 'Search Logs'

    def __str__(self):
        """Example: "How do I deploy to staging? (confidence: 0.85, 1200ms)" """
        truncated = self.query_text[:60] + '...' if len(self.query_text) > 60 else self.query_text
        return f"{truncated} (confidence: {self.confidence_score:.2f}, {self.response_time_ms}ms)"
