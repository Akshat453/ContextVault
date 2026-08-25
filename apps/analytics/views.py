import datetime
import logging
from django.utils import timezone
from django.db.models import Count, Avg, Q
from django.db.models.functions import TruncDate
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_page
from rest_framework import status
from rest_framework.views import APIView
from rest_framework.response import Response

from apps.accounts.permissions import IsEditorOrAdminRole
from apps.core.cache_utils import ANALYTICS_CACHE_PREFIXES, get_search_cache_stats
from apps.retrieval.models import SearchLog
from apps.analytics.models import Feedback
from apps.documents.models import Document
from apps.ingestion.models import Chunk

logger = logging.getLogger(__name__)


@method_decorator(cache_page(60 * 5, key_prefix=ANALYTICS_CACHE_PREFIXES['summary']), name='dispatch')
class AnalyticsSummaryView(APIView):
    permission_classes = [IsEditorOrAdminRole]
    """
    GET /api/analytics/summary/

    Returns aggregate stats for both RAG search volumes, average confidence/latencies,
    feedback quality ratios, and indexing status. Caches responses for 5 minutes.
    """

    def get(self, request):
        now = timezone.now()
        today = now.date()
        week_ago = now - datetime.timedelta(days=7)

        # SearchLog aggregate statistics
        search_stats = SearchLog.objects.aggregate(
            total_searches=Count('id'),
            avg_confidence_score=Avg('confidence_score'),
            avg_response_time_ms=Avg('response_time_ms'),
            low_confidence_count=Count('id', filter=Q(confidence_score__lt=0.4))
        )

        total_searches = search_stats['total_searches'] or 0
        avg_confidence_score = search_stats['avg_confidence_score'] or 0.0
        avg_response_time_ms = search_stats['avg_response_time_ms'] or 0.0
        low_confidence_count = search_stats['low_confidence_count'] or 0

        # Time-based search logs
        searches_today = SearchLog.objects.filter(created_at__date=today).count()
        searches_this_week = SearchLog.objects.filter(created_at__gte=week_ago).count()

        # Feedback stats
        feedback_stats = Feedback.objects.aggregate(
            total_feedback=Count('id'),
            helpful_count=Count('id', filter=Q(rating='helpful')),
            not_helpful_count=Count('id', filter=Q(rating='not_helpful'))
        )

        total_feedback_given = feedback_stats['total_feedback'] or 0
        helpful_feedback_count = feedback_stats['helpful_count'] or 0
        not_helpful_feedback_count = feedback_stats['not_helpful_count'] or 0

        # Calculate percentages
        helpful_rate_percent = 0.0
        if total_feedback_given > 0:
            helpful_rate_percent = (helpful_feedback_count / total_feedback_given) * 100

        low_confidence_rate_percent = 0.0
        if total_searches > 0:
            low_confidence_rate_percent = (low_confidence_count / total_searches) * 100

        # Documents and chunks metrics
        total_documents_indexed = Document.objects.filter(status='indexed').count()
        total_chunks = Chunk.objects.count()
        cache_stats = get_search_cache_stats()

        data = {
            "total_searches": total_searches,
            "searches_today": searches_today,
            "searches_this_week": searches_this_week,
            "avg_confidence_score": round(avg_confidence_score, 4),
            "avg_response_time_ms": round(avg_response_time_ms, 2),
            "total_feedback_given": total_feedback_given,
            "helpful_feedback_count": helpful_feedback_count,
            "not_helpful_feedback_count": not_helpful_feedback_count,
            "helpful_rate_percent": round(helpful_rate_percent, 2),
            "total_documents_indexed": total_documents_indexed,
            "total_chunks": total_chunks,
            "low_confidence_rate_percent": round(low_confidence_rate_percent, 2),
            "search_cache_hits": cache_stats['hits'],
            "search_cache_misses": cache_stats['misses'],
            "search_cache_hit_rate_percent": cache_stats['hit_rate_percent'],
        }

        return Response(data, status=status.HTTP_200_OK)


@method_decorator(cache_page(60 * 5, key_prefix=ANALYTICS_CACHE_PREFIXES['search_volume']), name='dispatch')
class SearchVolumeView(APIView):
    permission_classes = [IsEditorOrAdminRole]
    """
    GET /api/analytics/search-volume/

    Returns daily search count for the last N days (default 30).
    Fills days with zero searches to prevent chart breaks. Caches responses for 5 minutes.
    """

    def get(self, request):
        days_param = request.query_params.get('days', 30)
        try:
            days = int(days_param)
            if days <= 0:
                days = 30
        except ValueError:
            days = 30

        today = timezone.now().date()
        start_date = today - datetime.timedelta(days=days - 1)

        # Aggregate daily count using TruncDate
        logs = (
            SearchLog.objects
            .filter(created_at__date__gte=start_date)
            .annotate(date=TruncDate('created_at'))
            .values('date')
            .annotate(count=Count('id'))
            .order_by('date')
        )

        log_map = {item['date']: item['count'] for item in logs if item['date']}

        # Loop to populate list and fill zero gaps
        data = []
        for i in range(days):
            current_date = start_date + datetime.timedelta(days=i)
            data.append({
                "date": current_date.isoformat(),
                "count": log_map.get(current_date, 0)
            })

        return Response(data, status=status.HTTP_200_OK)


@method_decorator(cache_page(60 * 5, key_prefix=ANALYTICS_CACHE_PREFIXES['top_queries']), name='dispatch')
class TopQueriesView(APIView):
    permission_classes = [IsEditorOrAdminRole]
    """
    GET /api/analytics/top-queries/

    Returns the top 10 most frequent search queries. Caches responses for 5 minutes.
    """

    def get(self, request):
        logs = (
            SearchLog.objects
            .values('query_text')
            .annotate(count=Count('id'), avg_confidence=Avg('confidence_score'))
            .order_by('-count')[:10]
        )

        data = []
        for item in logs:
            data.append({
                "query": item['query_text'],
                "count": item['count'],
                "avg_confidence": round(item['avg_confidence'] or 0.0, 4)
            })

        return Response(data, status=status.HTTP_200_OK)


@method_decorator(cache_page(60 * 5, key_prefix=ANALYTICS_CACHE_PREFIXES['document_coverage']), name='dispatch')
class DocumentCoverageView(APIView):
    permission_classes = [IsEditorOrAdminRole]
    """
    GET /api/analytics/document-coverage/

    Returns a grid matrix of documents owned by teams and split by category.
    Zero entries correspond to missing documentation categories (gaps).
    Caches responses for 5 minutes.
    """

    def get(self, request):
        category_keys = {
            'adr': 'ADR',
            'runbook': 'runbook',
            'postmortem': 'postmortem',
            'wiki': 'wiki',
            'readme': 'readme'
        }

        results = (
            Document.objects
            .filter(status='indexed')
            .values('team_owner', 'doc_category')
            .annotate(count=Count('id'))
        )

        team_map = {}
        for r in results:
            team = r['team_owner'].strip() if r['team_owner'] else 'Unassigned'
            category = r['doc_category']
            count = r['count']

            if team not in team_map:
                team_map[team] = {
                    "team": team,
                    "ADR": 0,
                    "runbook": 0,
                    "postmortem": 0,
                    "wiki": 0,
                    "readme": 0
                }

            key = category_keys.get(category)
            if key in team_map[team]:
                team_map[team][key] = count

        data = list(team_map.values())
        return Response(data, status=status.HTTP_200_OK)


@method_decorator(cache_page(60 * 5, key_prefix=ANALYTICS_CACHE_PREFIXES['confidence_trend']), name='dispatch')
class ConfidenceTrendView(APIView):
    permission_classes = [IsEditorOrAdminRole]
    """
    GET /api/analytics/confidence-trend/

    Returns the daily average confidence score for the last N days (default 30).
    Caches responses for 5 minutes.
    """

    def get(self, request):
        days_param = request.query_params.get('days', 30)
        try:
            days = int(days_param)
            if days <= 0:
                days = 30
        except ValueError:
            days = 30

        today = timezone.now().date()
        start_date = today - datetime.timedelta(days=days - 1)

        # Aggregate daily average confidence using TruncDate
        logs = (
            SearchLog.objects
            .filter(created_at__date__gte=start_date)
            .annotate(date=TruncDate('created_at'))
            .values('date')
            .annotate(avg_confidence=Avg('confidence_score'))
            .order_by('date')
        )

        log_map = {item['date']: item['avg_confidence'] for item in logs if item['date']}

        data = []
        for i in range(days):
            current_date = start_date + datetime.timedelta(days=i)
            avg_conf = log_map.get(current_date, 0.0)
            data.append({
                "date": current_date.isoformat(),
                "avg_confidence": round(avg_conf or 0.0, 4)
            })

        return Response(data, status=status.HTTP_200_OK)
