from django.urls import path

from .views import MeView, RotateApiKeyView, UserDetailView, UserListCreateView


urlpatterns = [
    path('me/', MeView.as_view(), name='users-me'),
    path('', UserListCreateView.as_view(), name='users-list-create'),
    path('<int:user_id>/', UserDetailView.as_view(), name='users-detail'),
    path('<int:user_id>/rotate-api-key/', RotateApiKeyView.as_view(), name='users-rotate-api-key'),
]
