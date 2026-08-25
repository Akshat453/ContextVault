"""
Chunk Model — The bridge between PostgreSQL and Qdrant.

When a document is ingested, it gets split into smaller "chunks" of text
(typically 512 characters each). Each chunk is:
  1. Stored here in PostgreSQL (the text and metadata)
  2. Embedded into a 384-dimensional vector
  3. Stored in Qdrant (the vector, with this chunk's ID as metadata)

WHY chunks instead of whole documents?
  - LLMs have token limits. You can't send a 50-page PDF to GPT-4o-mini.
  - Smaller pieces = more precise retrieval. If someone asks about "Kubernetes
    pod eviction," you want the 512-char paragraph about eviction, not the
    entire 30-page runbook.
  - The embedding model (MiniLM) was trained on passages, not full documents.

The `qdrant_point_id` field is the critical link: when Qdrant returns search
results, it gives you point IDs. You use those IDs to look up the actual
text in this table.

Relationships:
  Document --< Chunk (many chunks belong to one document)
"""
import uuid
from django.db import models
from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.search import SearchVectorField


class Chunk(models.Model):
    """
    A single text chunk extracted from a Document.

    Flow: Document → split into Chunks → each Chunk embedded → stored in Qdrant
    """

    # =========================================================================
    # FIELDS
    # =========================================================================

    # --- Primary Key ---
    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
        help_text="Unique identifier for this chunk"
    )

    # --- Relationship to Parent Document ---
    document = models.ForeignKey(
        'documents.Document',
        on_delete=models.CASCADE,
        related_name='chunks',
        help_text="The document this chunk was extracted from"
    )
    # WHY ForeignKey? Each chunk belongs to exactly one document.
    # WHY CASCADE? If you delete a document, all its chunks should be deleted too.
    #   You don't want orphan chunks floating around in PostgreSQL.
    # WHY related_name='chunks'? So you can write:
    #   document.chunks.all()  → get all chunks for a document
    #   document.chunks.count() → count them

    # --- Chunk Content ---
    chunk_text = models.TextField(
        help_text="The actual text content of this chunk"
    )
    # WHY TextField not CharField? Chunk text can be up to 512+ characters.
    # TextField has no max_length limit in PostgreSQL (both map to 'text' type
    # internally, but Django enforces max_length on CharField in validation).

    chunk_index = models.PositiveIntegerField(
        help_text="Position of this chunk within the document (0-based). "
                  "Chunk 0 is the first chunk, chunk 1 is the second, etc."
    )
    # WHY track order? When building the LLM prompt, you might want to show
    # chunks in their original order, or show "nearby" chunks for context.

    token_count = models.PositiveIntegerField(
        default=0,
        help_text="Number of tokens in this chunk (approximate). "
                  "Useful for staying within LLM token limits."
    )
    # WHY track tokens? GPT-4o-mini has a context window limit. When you
    # assemble the prompt (system message + retrieved chunks + user question),
    # you need to know if you're about to exceed the limit. Token counts
    # let you greedily add chunks until you approach the max.

    # --- Vector DB Link ---
    qdrant_point_id = models.CharField(
        max_length=100,
        blank=True,
        default='',
        db_index=True,
        help_text="The point ID in Qdrant where this chunk's embedding is stored. "
                  "Empty if embedding hasn't been created yet."
    )
    # WHY is this the most important field in the model?
    # When a user searches: query → embed → search Qdrant → get point_ids →
    # look up chunk text HERE using qdrant_point_id → build LLM prompt.
    #
    # WHY CharField not UUIDField? Qdrant uses string-based point IDs.
    # We store the same ID here so we can do:
    #   Chunk.objects.filter(qdrant_point_id__in=search_result_ids)
    #
    # WHY db_index? This is looked up on every single search query.
    # Without an index, PostgreSQL does a full table scan on thousands of chunks.

    # --- Timestamp ---
    created_at = models.DateTimeField(
        auto_now_add=True,
        help_text="When this chunk was created during ingestion"
    )

    # --- Page & Positional Metadata ---
    page_numbers = models.JSONField(
        default=list,
        blank=True,
        help_text="List of page numbers this chunk spans"
    )
    page_primary = models.IntegerField(
        null=True,
        blank=True,
        help_text="The page number where the majority of this chunk's text lives"
    )
    section_heading = models.CharField(
        max_length=300,
        null=True,
        blank=True,
        help_text="Nearest preceding section heading"
    )
    char_start = models.IntegerField(
        null=True,
        blank=True,
        help_text="Character start index in the full document text"
    )
    char_end = models.IntegerField(
        null=True,
        blank=True,
        help_text="Character end index in the full document text"
    )

    metadata = models.JSONField(
        default=dict,
        blank=True,
        help_text="Extra chunk metadata such as code symbol details, file paths, or connector-specific attributes."
    )

    # --- Full-Text Search Vector (for BM25) ---
    search_vector = SearchVectorField(
        null=True,
        blank=True,
        help_text="Pre-computed tsvector for PostgreSQL full-text search. "
                  "Populated during ingestion via to_tsvector('english', chunk_text). "
                  "A GIN index on this field makes BM25 search O(log n) instead of O(n)."
    )
    # WHY store the tsvector vs computing it on-the-fly?
    #   Without stored field: PostgreSQL must tokenize EVERY row on each query → O(n)
    #   With stored field + GIN index: PostgreSQL does an index lookup → O(log n)
    #
    # GIN index is like a book's back-of-the-book index:
    #   Word "transaction" → appears in chunks [5, 12, 47, 89]
    #   Word "ACID" → appears in chunks [12, 13]
    #   Query 'transaction & ACID' → set intersection → chunk 12 → instant lookup

    class Meta:
        db_table = 'chunks'
        # Order by document first, then by position within the document
        ordering = ['document', 'chunk_index']
        verbose_name = 'Document Chunk'
        verbose_name_plural = 'Document Chunks'
        # Ensure no duplicate chunk positions within the same document
        unique_together = ['document', 'chunk_index']
        # WHY unique_together? Prevents a bug where ingestion runs twice
        # and creates duplicate chunks for the same document position.
        indexes = [
            GinIndex(
                fields=['search_vector'],
                name='chunk_search_vector_gin',
            ),
        ]

    def __str__(self):
        """Example: "Chunk 3 of Kubernetes Runbook (142 tokens)" """
        return f"Chunk {self.chunk_index} of {self.document.title} ({self.token_count} tokens)"


class OnboardingJob(models.Model):
    """
    Tracks long-running organization onboarding imports triggered via the API.
    """

    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        IN_PROGRESS = 'in_progress', 'In Progress'
        COMPLETED = 'completed', 'Completed'
        FAILED = 'failed', 'Failed'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org_name = models.CharField(max_length=255)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    payload = models.JSONField(default=dict, blank=True)
    total_documents = models.PositiveIntegerField(default=0)
    indexed = models.PositiveIntegerField(default=0)
    failed = models.PositiveIntegerField(default=0)
    skipped = models.PositiveIntegerField(default=0)
    error_message = models.TextField(blank=True, default='')
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'onboarding_jobs'
        ordering = ['-created_at']
        verbose_name = 'Onboarding Job'
        verbose_name_plural = 'Onboarding Jobs'

    def __str__(self):
        return f"{self.org_name} ({self.status})"


class GitHubOrgSyncConfig(models.Model):
    """
    Stores GitHub App organization sync settings separately from org prompt config.
    """

    class Status(models.TextChoices):
        ACTIVE = 'active', 'Active'
        DISABLED = 'disabled', 'Disabled'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org_name = models.CharField(max_length=255, db_index=True)
    app_id = models.CharField(max_length=100)
    installation_id = models.CharField(max_length=100)
    private_key_path = models.CharField(max_length=1000)
    webhook_secret = models.CharField(max_length=255, blank=True, default='')
    repo_allowlist = models.JSONField(default=list, blank=True)
    repo_denylist = models.JSONField(default=list, blank=True)
    default_branch = models.CharField(max_length=255, default='main')
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
        db_index=True,
    )
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'github_org_sync_configs'
        ordering = ['org_name', '-created_at']
        verbose_name = 'GitHub Org Sync Config'
        verbose_name_plural = 'GitHub Org Sync Configs'

    def __str__(self):
        return f"{self.org_name} ({self.status})"


class CodebaseSyncLog(models.Model):
    """
    Tracks repository-level GitHub codebase sync runs for incremental indexing.
    """

    class Status(models.TextChoices):
        SUCCESS = 'success', 'Success'
        PARTIAL = 'partial', 'Partial'
        FAILED = 'failed', 'Failed'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org_name = models.CharField(max_length=255, db_index=True)
    repo_name = models.CharField(max_length=255, db_index=True)
    branch = models.CharField(max_length=255, default='main')
    last_sync_at = models.DateTimeField(null=True, blank=True, db_index=True)
    total_files_indexed = models.PositiveIntegerField(default=0)
    total_chunks_indexed = models.PositiveIntegerField(default=0)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.SUCCESS,
        db_index=True,
    )
    error_log = models.JSONField(default=list, blank=True)
    deleted_files = models.JSONField(default=list, blank=True)
    summary = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'codebase_sync_logs'
        ordering = ['-updated_at']
        verbose_name = 'Codebase Sync Log'
        verbose_name_plural = 'Codebase Sync Logs'
        unique_together = ['org_name', 'repo_name', 'branch']

    def __str__(self):
        return f"{self.org_name}/{self.repo_name}@{self.branch} ({self.status})"


class CodebaseSyncRun(models.Model):
    """
    Tracks an organisation-wide codebase sync request initiated via the API.
    """

    class Status(models.TextChoices):
        QUEUED = 'queued', 'Queued'
        IN_PROGRESS = 'in_progress', 'In Progress'
        SUCCESS = 'success', 'Success'
        PARTIAL = 'partial', 'Partial'
        FAILED = 'failed', 'Failed'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    task_id = models.CharField(max_length=255, unique=True, blank=True, null=True, db_index=True)
    org_name = models.CharField(max_length=255, db_index=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.QUEUED,
        db_index=True,
    )
    incremental = models.BooleanField(default=True)
    progress_current = models.PositiveIntegerField(default=0)
    progress_total = models.PositiveIntegerField(default=0)
    repos_synced = models.PositiveIntegerField(default=0)
    files_processed = models.PositiveIntegerField(default=0)
    chunks_created = models.PositiveIntegerField(default=0)
    chunks_deleted = models.PositiveIntegerField(default=0)
    error_message = models.TextField(blank=True, default='')
    summary = models.JSONField(default=dict, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'codebase_sync_runs'
        ordering = ['-created_at']
        verbose_name = 'Codebase Sync Run'
        verbose_name_plural = 'Codebase Sync Runs'

    def __str__(self):
        return f"{self.org_name} ({self.status})"
