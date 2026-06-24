from django.urls import path
from .views import SearchView, SearchHistoryView, SearchDetailView

app_name = 'retrieval'

urlpatterns = [
    path('', SearchView.as_view(), name='search'),
    path('history/', SearchHistoryView.as_view(), name='history'),
    path('<uuid:search_id>/', SearchDetailView.as_view(), name='detail'),
]
