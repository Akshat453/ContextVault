"""
Document Admin — Register Document model in Django admin panel.

WHY customize admin?
  The default admin shows a flat list of objects with just __str__().
  Custom admin configuration lets you:
  - See key fields in columns (list_display)
  - Filter by status, source type, category (list_filter)
  - Search by title or team (search_fields)
  - Prevent editing auto-managed fields (readonly_fields)
"""
from django.contrib import admin
from .models import Document


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    """Custom admin view for Document model."""

    # --- List View (the table showing all documents) ---
    list_display = [
        'title',           # Document name
        'source_type',     # pdf/markdown/github/etc.
        'doc_category',    # ADR/runbook/postmortem/etc.
        'team_owner',      # Which team owns it
        'status',          # queued/processing/indexed/failed
        'chunk_count',     # How many chunks were created
        'created_at',      # When it was uploaded
    ]
    # WHY these columns? They answer the key questions at a glance:
    # "What is it? Where's it from? Is it processed? When was it added?"

    # --- Sidebar Filters ---
    list_filter = [
        'status',          # Filter: show only "failed" documents
        'source_type',     # Filter: show only PDFs
        'doc_category',    # Filter: show only runbooks
        'team_owner',      # Filter: show only Backend team's docs
    ]

    # --- Search Bar ---
    search_fields = [
        'title',           # Search by document title
        'team_owner',      # Search by team name
        'external_id',
        'source_url',
    ]
    # WHY only these two? PostgreSQL search is exact substring matching
    # in admin. Searching file_path or error_message is rarely useful.

    # --- Detail View (when you click on a document) ---
    readonly_fields = [
        'id',              # UUID — auto-generated
        'status',          # Managed by ingestion pipeline
        'chunk_count',     # Set during ingestion
        'error_message',   # Set on processing failure
        'created_at',      # Auto-set
        'updated_at',      # Auto-set
    ]
    # WHY readonly? These fields are managed by the system (ingestion pipeline).
    # If an admin manually changes status to 'indexed' without running
    # ingestion, the system would be in an inconsistent state.

    # Organize fields into logical sections in the detail view
    fieldsets = (
        ('Document Info', {
            'fields': (
                'id', 'title', 'source_type', 'file_path', 'source_url',
                'external_id', 'checksum', 'team_owner', 'doc_category'
            )
        }),
        ('Connector Metadata', {
            'fields': ('metadata', 'source_last_modified_at', 'last_indexed_at')
        }),
        ('Processing Status', {
            'fields': ('status', 'chunk_count', 'error_message')
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',),  # Collapsible section to reduce clutter
        }),
    )
