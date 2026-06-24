"""
Document URL Configuration.

Maps URL patterns to views:
  POST   /api/documents/upload/         → DocumentUploadView
  GET    /api/documents/                → DocumentListView
  GET    /api/documents/{uuid}/         → DocumentDetailView
  DELETE /api/documents/{uuid}/delete/  → DocumentDeleteView

These URLs are included in config/urls.py under prefix /api/documents/.
"""

from django.urls import path
from .views import (
    DocumentUploadView,
    DocumentListView,
    DocumentDetailView,
    DocumentDeleteView,
    DocumentPageView,
    DocumentSectionView,
)

app_name = 'documents'

urlpatterns = [
    # Upload a new document (POST with multipart file)
    path('upload/', DocumentUploadView.as_view(), name='upload'),

    # List all documents (GET with optional query filters)
    path('', DocumentListView.as_view(), name='list'),

    # Get details of a single document (GET)
    # <uuid:document_id> ensures Django validates UUID format in the URL
    path('<uuid:document_id>/', DocumentDetailView.as_view(), name='detail'),

    # Delete a document (DELETE) — separate path to avoid URL collision
    path('<uuid:document_id>/delete/', DocumentDeleteView.as_view(), name='delete'),

    # Retrieve specific page of a document (GET)
    path('<uuid:document_id>/page/<int:page_number>/', DocumentPageView.as_view(), name='page_view'),

    # Retrieve chunks under a specific section heading (GET)
    path('<uuid:document_id>/section/<path:heading_slug>/', DocumentSectionView.as_view(), name='section_view'),
]
