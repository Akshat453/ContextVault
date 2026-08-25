"""
Root URL Configuration.

All API endpoints are namespaced under /api/ to keep a clean separation
between the API and any future frontend routes.
"""
from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static

urlpatterns = [
    # Django admin panel
    path('admin/', admin.site.urls),

    # API routes — each app registers its own URLs
    path('api/auth/', include('apps.accounts.auth_urls')),
    path('api/users/', include('apps.accounts.user_urls')),
    path('api/', include('apps.core.urls')),           # /api/health/
    path('api/documents/', include('apps.documents.urls')),  # /api/documents/
    path('api/ingestion/', include('apps.ingestion.urls')),  # /api/ingestion/
    path('api/org/config/', include('apps.org_config.urls')), # /api/org/config/
    path('api/org/', include('apps.ingestion.org_urls')),    # /api/org/setup/
    path('api/retrieval/', include('apps.retrieval.urls')),  # /api/retrieval/
    path('api/chat/', include('apps.chat.urls')),            # /api/chat/
    path('api/analytics/', include('apps.analytics.urls')),  # /api/analytics/
]

# Serve uploaded media files in development
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
