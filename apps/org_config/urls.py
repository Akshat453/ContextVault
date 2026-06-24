from django.urls import path
from .views import OrgConfigView, OrgConfigUploadView

urlpatterns = [
    path('', OrgConfigView.as_view(), name='org-config'),
    path('upload/', OrgConfigUploadView.as_view(), name='org-config-upload'),
]
