from django.urls import path

from .views import OrganizationSetupStatusView, OrganizationSetupView

app_name = 'org'

urlpatterns = [
    path('setup/', OrganizationSetupView.as_view(), name='setup'),
    path('setup/status/<uuid:job_id>/', OrganizationSetupStatusView.as_view(), name='setup-status'),
]
