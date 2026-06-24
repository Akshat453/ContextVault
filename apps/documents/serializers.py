"""
Document Serializers — Convert Document model instances to/from JSON.

WHY serializers?
  Django models are Python objects. APIs send JSON. Serializers are the bridge:
  - Serialization: Document object → JSON (for API responses)
  - Deserialization: JSON request body → validated data → Document object

  ModelSerializer auto-generates fields from the model, so you don't
  manually define each field. You just list which fields to include/exclude.
"""
from rest_framework import serializers
from .models import Document


class DocumentSerializer(serializers.ModelSerializer):
    """
    Full serializer for Document — used for detail views and list views.

    Includes all fields. Read-only fields (id, timestamps, chunk_count)
    are auto-set by Django and should not be editable via the API.
    """
    # --- Computed / display fields ---
    # get_<field>_display() is a Django method that returns the human-readable
    # label for a choices field. We expose these so the frontend doesn't need
    # to maintain its own mapping of 'pdf' → 'PDF Document'.
    source_type_display = serializers.CharField(
        source='get_source_type_display',
        read_only=True
    )
    doc_category_display = serializers.CharField(
        source='get_doc_category_display',
        read_only=True
    )
    status_display = serializers.CharField(
        source='get_status_display',
        read_only=True
    )

    class Meta:
        model = Document
        fields = [
            # Primary key
            'id',
            # Document metadata
            'title',
            'source_type',
            'source_type_display',  # Human-readable label
            'file_path',
            'source_url',
            'external_id',
            'checksum',
            'metadata',
            'source_last_modified_at',
            'last_indexed_at',
            'team_owner',
            'doc_category',
            'doc_category_display',  # Human-readable label
            # Processing status
            'status',
            'status_display',        # Human-readable label
            'chunk_count',
            'error_message',
            # Timestamps
            'created_at',
            'updated_at',
        ]
        read_only_fields = [
            'id',             # Auto-generated UUID
            'chunk_count',    # Set by ingestion pipeline, not by user
            'status',         # Changed by system, not by user directly
            'error_message',  # Set by system on failure
            'created_at',     # Auto-set on creation
            'updated_at',     # Auto-set on save
        ]
        # WHY are these read_only?
        # Users upload documents and provide metadata (title, source_type, etc.).
        # The SYSTEM manages status, chunk_count, and error_message during
        # the ingestion pipeline. Users should not be able to manually set
        # status='indexed' without actually running ingestion.


class DocumentCreateSerializer(serializers.ModelSerializer):
    """
    Minimal serializer for creating a new Document.

    Only accepts the fields a user provides during upload.
    Everything else (status, chunk_count) is set by the system.
    """
    class Meta:
        model = Document
        fields = [
            'title',
            'source_type',
            'file_path',
            'source_url',
            'external_id',
            'checksum',
            'metadata',
            'source_last_modified_at',
            'team_owner',
            'doc_category',
        ]
    # WHY a separate create serializer?
    # The full DocumentSerializer has read_only fields that would be ignored
    # on creation anyway, but having a dedicated serializer makes the API
    # documentation clearer: "Here are EXACTLY the fields you need to provide."
