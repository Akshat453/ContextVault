"""
Chunk Admin — Register Chunk model in Django admin panel.
"""
from django.contrib import admin
from .models import Chunk, OnboardingJob, GitHubOrgSyncConfig, CodebaseSyncLog


@admin.register(Chunk)
class ChunkAdmin(admin.ModelAdmin):
    """Custom admin view for Chunk model."""

    list_display = [
        'short_id',         # First 8 chars of UUID (full UUID is too wide)
        'document_title',   # Which document this chunk belongs to
        'chunk_index',      # Position within the document
        'token_count',      # How many tokens
        'has_embedding',    # Whether it's been embedded in Qdrant
        'created_at',
    ]

    list_filter = [
        'created_at',
    ]

    search_fields = [
        'chunk_text',          # Search within chunk content
        'document__title',     # Search by parent document's title
    ]
    # WHY document__title (double underscore)?
    # Django's ORM traverses relationships with __. This searches the
    # title field of the related Document model.

    readonly_fields = [
        'id',
        'qdrant_point_id',    # Set by embedding pipeline
        'created_at',
        'metadata',
    ]

    # --- Custom display methods ---
    # These are methods that return computed values for list_display columns.

    @admin.display(description='ID')
    def short_id(self, obj):
        """Show first 8 chars of UUID to save column width."""
        return str(obj.id)[:8]

    @admin.display(description='Document')
    def document_title(self, obj):
        """Show parent document's title instead of UUID."""
        return obj.document.title

    @admin.display(description='In Qdrant?', boolean=True)
    def has_embedding(self, obj):
        """
        Show a green ✓ or red ✗ indicating if this chunk has been embedded.

        boolean=True tells Django admin to render True/False as icons.
        A chunk has an embedding if qdrant_point_id is not empty.
        """
        return bool(obj.qdrant_point_id)


@admin.register(OnboardingJob)
class OnboardingJobAdmin(admin.ModelAdmin):
    list_display = [
        'org_name',
        'status',
        'total_documents',
        'indexed',
        'failed',
        'skipped',
        'created_at',
    ]
    list_filter = ['status', 'created_at']
    search_fields = ['org_name']
    readonly_fields = ['id', 'created_at', 'updated_at', 'started_at', 'finished_at']


@admin.register(GitHubOrgSyncConfig)
class GitHubOrgSyncConfigAdmin(admin.ModelAdmin):
    list_display = ['org_name', 'app_id', 'installation_id', 'status', 'updated_at']
    list_filter = ['status', 'updated_at']
    search_fields = ['org_name', 'app_id', 'installation_id']
    readonly_fields = ['id', 'created_at', 'updated_at']


@admin.register(CodebaseSyncLog)
class CodebaseSyncLogAdmin(admin.ModelAdmin):
    list_display = [
        'org_name',
        'repo_name',
        'branch',
        'status',
        'total_files_indexed',
        'total_chunks_indexed',
        'last_sync_at',
    ]
    list_filter = ['status', 'branch', 'last_sync_at']
    search_fields = ['org_name', 'repo_name', 'branch']
    readonly_fields = ['id', 'created_at', 'updated_at']
