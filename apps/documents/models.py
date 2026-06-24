"""
Document Model — The foundation of the entire RAG pipeline.

Every file uploaded to the platform becomes a Document record. This model
tracks the lifecycle of a document from upload ("queued") through text
extraction and chunking ("processing") to being searchable ("indexed").

WHY this model matters:
  - It's the single source of truth for "what documents exist in our system."
  - The `status` field lets the UI show a progress indicator during ingestion.
  - The `error_message` field helps you debug why a document failed to process.
  - The `chunk_count` field lets you verify ingestion without querying Qdrant.

Relationships:
  Document --< Chunk (one document has many chunks, defined in ingestion app)
"""
import uuid
from django.db import models


class Document(models.Model):
    """
    Represents a single uploaded document (PDF, Markdown, GitHub README, etc.).

    Lifecycle: queued → processing → indexed (or failed)
    """

    # =========================================================================
    # CHOICES — Defined as class-level tuples
    # =========================================================================
    # WHY tuples-of-tuples? Django stores the first value in the database
    # (e.g., 'pdf') but displays the second value in admin (e.g., 'PDF Document').

    class SourceType(models.TextChoices):
        """Where the document originally came from."""
        PDF = 'pdf', 'PDF Document'
        MARKDOWN = 'markdown', 'Markdown File'
        GITHUB = 'github', 'GitHub README / Wiki'
        CONFLUENCE = 'confluence', 'Confluence Page'
        EMAIL = 'email', 'Email Thread'

    class DocCategory(models.TextChoices):
        """
        What kind of engineering document this is.

        WHY categorize? So engineers can filter searches like:
        "Show me only runbooks about Kubernetes" or "Find ADRs about auth."
        """
        ADR = 'adr', 'Architecture Decision Record'
        RUNBOOK = 'runbook', 'Runbook / SOP'
        POSTMORTEM = 'postmortem', 'Incident Postmortem'
        WIKI = 'wiki', 'Wiki / Knowledge Base'
        README = 'readme', 'README / Getting Started'

    class ProcessingStatus(models.TextChoices):
        """
        Tracks where a document is in the ingestion pipeline.

        Flow: queued → processing → indexed
                                  → failed (if something went wrong)
        """
        QUEUED = 'queued', 'Queued for Processing'
        PROCESSING = 'processing', 'Currently Processing'
        INDEXED = 'indexed', 'Successfully Indexed'
        FAILED = 'failed', 'Processing Failed'

    # =========================================================================
    # FIELDS
    # =========================================================================

    # --- Primary Key ---
    # WHY UUID instead of auto-increment integer?
    # 1. UUIDs are globally unique — safe to use across microservices
    # 2. They don't expose how many documents exist (security)
    # 3. They're safe for use in URLs without sequential guessing
    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
        help_text="Unique identifier for this document"
    )

    # --- Document Metadata ---
    title = models.CharField(
        max_length=500,
        help_text="Human-readable title of the document (e.g., 'Kubernetes Deployment Runbook')"
    )
    # WHY CharField(500) not TextField? CharField has max_length validation
    # at the form/serializer level. Titles shouldn't be unlimited length.

    source_type = models.CharField(
        max_length=20,
        choices=SourceType.choices,
        default=SourceType.PDF,
        db_index=True,  # Index for fast filtering by source type
        help_text="Where this document came from (pdf, github, etc.)"
    )
    # WHY db_index=True? Engineers will filter by source_type frequently.
    # An index lets PostgreSQL find matching rows in O(log n) instead of O(n).

    file_path = models.CharField(
        max_length=1000,
        help_text="Path to the uploaded file on disk (relative to MEDIA_ROOT)"
    )
    # WHY CharField not FileField? FileField adds upload handling magic we'll
    # control ourselves. CharField gives us flexibility for GitHub URLs too.

    team_owner = models.CharField(
        max_length=200,
        blank=True,
        default='',
        db_index=True,
        help_text="Which team owns this document (e.g., 'Platform', 'SRE', 'Backend')"
    )
    # WHY blank=True? Not all documents have a clear team owner.
    # blank=True means the field is optional in forms/serializers.

    doc_category = models.CharField(
        max_length=20,
        choices=DocCategory.choices,
        default=DocCategory.WIKI,
        db_index=True,
        help_text="Type of engineering document (ADR, runbook, postmortem, etc.)"
    )

    # --- Processing Status ---
    status = models.CharField(
        max_length=20,
        choices=ProcessingStatus.choices,
        default=ProcessingStatus.QUEUED,
        db_index=True,
        help_text="Current state in the ingestion pipeline"
    )

    chunk_count = models.PositiveIntegerField(
        default=0,
        help_text="Number of chunks created from this document after splitting"
    )
    # WHY track this? Quick sanity check: if a 50-page PDF has chunk_count=0,
    # something went wrong. Also useful for analytics ("avg chunks per doc").

    error_message = models.TextField(
        blank=True,
        default='',
        help_text="Error details if status is 'failed' (e.g., 'OCR timeout on page 5')"
    )
    # WHY TextField not CharField? Error tracebacks can be very long.
    # blank=True so it's empty for successfully processed documents.

    source_url = models.CharField(
        max_length=1000,
        blank=True,
        default='',
        help_text="Canonical URL for the source document (GitHub, Confluence, etc.)"
    )

    external_id = models.CharField(
        max_length=500,
        blank=True,
        default='',
        db_index=True,
        help_text="Stable external identifier such as repo:path or Confluence page ID"
    )

    checksum = models.CharField(
        max_length=64,
        blank=True,
        default='',
        db_index=True,
        help_text="Deterministic checksum used for idempotent imports and skip-existing logic"
    )

    metadata = models.JSONField(
        blank=True,
        default=dict,
        help_text="Connector-specific metadata used for citations and incremental sync"
    )

    source_last_modified_at = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
        help_text="Timestamp reported by the upstream source for the latest content change"
    )

    last_indexed_at = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
        help_text="When the ingestion pipeline last successfully indexed this document"
    )

    # --- Timestamps ---
    created_at = models.DateTimeField(
        auto_now_add=True,
        help_text="When this document was uploaded"
    )
    # auto_now_add=True: Django sets this to "now" when the record is first created.
    # It NEVER changes after that.

    updated_at = models.DateTimeField(
        auto_now=True,
        help_text="When this record was last modified"
    )
    # auto_now=True: Django updates this to "now" every time you call .save().
    # Useful for tracking when status changed from 'processing' to 'indexed'.

    class Meta:
        # Table name in PostgreSQL
        db_table = 'documents'
        # Default ordering: newest documents first
        ordering = ['-created_at']
        # Show meaningful names in admin
        verbose_name = 'Document'
        verbose_name_plural = 'Documents'

    def __str__(self):
        """
        String representation shown in admin panel and shell.
        Example: "Kubernetes Deployment Runbook (pdf, indexed)"
        """
        return f"{self.title} ({self.source_type}, {self.status})"
