from django.urls import path
from .views import OrganizationSetupStatusView, OrganizationSetupView

app_name = 'ingestion'

urlpatterns = [
    path('setup/', OrganizationSetupView.as_view(), name='org-setup'),
    path('setup/status/<uuid:job_id>/', OrganizationSetupStatusView.as_view(), name='org-setup-status'),
]
