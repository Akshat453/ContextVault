from django.urls import path
from .views import OrganizationSetupStatusView, OrganizationSetupView
from .webhooks.github_webhook import GitHubWebhookView

app_name = 'ingestion'

urlpatterns = [
    path('setup/', OrganizationSetupView.as_view(), name='org-setup'),
    path('setup/status/<uuid:job_id>/', OrganizationSetupStatusView.as_view(), name='org-setup-status'),
    path('webhooks/github/', GitHubWebhookView.as_view(), name='github-webhook'),
]
