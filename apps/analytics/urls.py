from django.urls import path
from .views import (
    AnalyticsSummaryView,
    SearchVolumeView,
    TopQueriesView,
    DocumentCoverageView,
    ConfidenceTrendView
)

app_name = 'analytics'

urlpatterns = [
    path('summary/', AnalyticsSummaryView.as_view(), name='summary'),
    path('search-volume/', SearchVolumeView.as_view(), name='search-volume'),
    path('top-queries/', TopQueriesView.as_view(), name='top-queries'),
    path('document-coverage/', DocumentCoverageView.as_view(), name='document-coverage'),
    path('confidence-trend/', ConfidenceTrendView.as_view(), name='confidence-trend'),
]
