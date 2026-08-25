from django.urls import path

from .views import (
    CodebaseSyncStatusView,
    CodebaseSyncView,
    OrganizationSetupStatusView,
    OrganizationSetupView,
)

app_name = 'org'

urlpatterns = [
    path('setup/', OrganizationSetupView.as_view(), name='setup'),
    path('setup/status/<uuid:job_id>/', OrganizationSetupStatusView.as_view(), name='setup-status'),
    path('sync/', CodebaseSyncView.as_view(), name='sync'),
    path('sync/status/<str:task_id>/', CodebaseSyncStatusView.as_view(), name='sync-status'),
]
