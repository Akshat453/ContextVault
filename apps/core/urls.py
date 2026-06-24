from django.urls import path, include
from . import views
from apps.retrieval.views import FeedbackView

app_name = 'core'

urlpatterns = [
    # Health checks
    path('health/', views.health_check, name='health-check'),
    
    # Exposing search and feedback under /api/search/ and /api/feedback/
    path('search/', include('apps.retrieval.urls')),
    path('feedback/', FeedbackView.as_view(), name='feedback'),
    
    # Exposing analytics dashboard endpoints under /api/analytics/
    path('analytics/', include('apps.analytics.urls')),
]
