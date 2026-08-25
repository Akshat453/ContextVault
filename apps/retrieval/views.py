"""
Retrieval API Views — Handles RAG-based search queries, logging, history, and feedback.
"""

from datetime import datetime, timezone as dt_timezone
import time
import logging
from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db.models import F
from django.utils.decorators import method_decorator
from django_ratelimit.decorators import ratelimit
from rest_framework import status
from rest_framework.views import APIView
from rest_framework.response import Response

from apps.accounts.permissions import IsAuthenticatedSearchUser, IsEditorOrAdminRole
from apps.core.cache_utils import (
    SEARCH_STATS_HITS_KEY,
    SEARCH_STATS_MISSES_KEY,
    build_search_response_cache_key,
    compress_json_payload,
    decompress_json_payload,
    get_search_response_cache_ttl,
    increment_cache_stat,
    register_query_cache_documents,
)
from apps.core.org_config import expand_query_with_org_context, resolve_team_alias
from apps.core.rate_limits import (
    get_daily_search_limit,
    get_exceeded_rate_limit_window,
    get_llm_token_reset_at,
    get_llm_token_usage,
    get_max_daily_llm_tokens,
    get_search_rate_limits,
)
from apps.core.security import create_security_log, detect_suspicious_query_patterns, sanitize_search_query
from apps.analytics.models import Feedback, UserSearchQuota
from apps.retrieval.models import SearchLog
from apps.chat.answer_generator import AnswerGenerator

logger = logging.getLogger(__name__)


def _format_utc_timestamp(value: datetime) -> str:
    return value.astimezone(dt_timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _current_utc_date() -> datetime.date:
    return datetime.now(dt_timezone.utc).date()


def _get_user_quota_reset_at() -> datetime:
    return get_llm_token_reset_at()


def _get_or_create_user_quota(user) -> UserSearchQuota:
    return UserSearchQuota.objects.get_or_create(
        user=user,
        quota_date=_current_utc_date(),
        defaults={
            'session_id': '',
            'search_count': 0,
            'reset_at': _get_user_quota_reset_at(),
        },
    )[0]


def _increment_user_quota(quota: UserSearchQuota | None) -> None:
    if quota is None:
        return
    UserSearchQuota.objects.filter(id=quota.id).update(search_count=F('search_count') + 1)
    quota.refresh_from_db(fields=['search_count'])


def _extract_retrieved_chunk_ids(result: dict) -> list[str]:
    return [str(chunk['chunk_id']) for chunk in result.get('chunks', []) if chunk.get('chunk_id')]


def _extract_citation_sources(result: dict) -> list[str]:
    return [source['document_title'] for source in result.get('sources', []) if source.get('document_title')]


def _extract_cited_document_ids(result: dict) -> set[str]:
    document_ids = {
        str(source['document_id'])
        for source in result.get('sources', [])
        if source.get('document_id')
    }
    for citation in result.get('citations', {}).values():
        document_id = citation.get('document_id')
        if document_id:
            document_ids.add(str(document_id))
    return document_ids


def _create_search_log(query: str, result: dict, response_time_ms: int, *, cache_hit: bool) -> SearchLog:
    return SearchLog.objects.create(
        query_text=query,
        response_text=result.get('answer', ''),
        confidence_score=result.get('confidence', 0.0),
        response_time_ms=response_time_ms,
        retrieved_chunk_ids=_extract_retrieved_chunk_ids(result),
        citation_sources=_extract_citation_sources(result),
        top_reranker_score=result.get('top_reranker_score', 0.0),
        cache_hit=cache_hit,
    )


def _build_search_response_data(
    *,
    query: str,
    query_expanded: str,
    result: dict,
    response_time_ms: int,
    search_log_id: str,
    cache_hit: bool,
) -> dict:
    return {
        "search_id": search_log_id,
        "query": query,
        "query_expanded": query_expanded,
        "answer": result.get('answer', ''),
        "citations": result.get('citations', {}),
        "sources": result.get('sources', []),
        "retrieval_confidence": result.get('retrieval_confidence', 0.0),
        "retrieval_level": result.get('retrieval_level', 'low'),
        "faithfulness_score": result.get('faithfulness_score', 0.0),
        "faithfulness_level": result.get('faithfulness_level', 'low'),
        "faithfulness_flag": result.get('faithfulness_flag', False),
        "warning_phrases": result.get('warning_phrases', []),
        "overall_reliability": result.get('overall_reliability', 0.0),
        "overall_level": result.get('overall_level', 'low'),
        "confidence": result.get('confidence', 0.0),
        "confidence_level": result.get('confidence_level', 'low'),
        "is_fallback": result.get('is_fallback', True),
        "response_time_ms": response_time_ms,
        "cache_hit": cache_hit,
    }


def _per_minute_search_rate(group, request):
    return settings.SEARCH_RATE_LIMIT_PER_MINUTE


def _per_hour_search_rate(group, request):
    return settings.SEARCH_RATE_LIMIT_PER_HOUR


def _per_day_search_rate(group, request):
    return settings.SEARCH_RATE_LIMIT_PER_DAY


class SearchView(APIView):
    """
    POST /api/search/

    Processes the natural language query using RAG.
    Rate-limited to 20 requests per minute per IP address.
    Logs every search with retrieval statistics to PostgreSQL.
    """

    permission_classes = [IsAuthenticatedSearchUser]

    @method_decorator(ratelimit(group='search', key='ip', rate=_per_day_search_rate, method='POST', block=False))
    @method_decorator(ratelimit(group='search', key='ip', rate=_per_hour_search_rate, method='POST', block=False))
    @method_decorator(ratelimit(group='search', key='ip', rate=_per_minute_search_rate, method='POST', block=False))
    def post(self, request):
        # 1. IP-based Rate Limiting check
        exceeded_window = get_exceeded_rate_limit_window(
            request,
            get_search_rate_limits(),
            group='search',
        )
        if exceeded_window:
            window_label, rate_value = exceeded_window
            logger.warning("Rate limit exceeded for request window=%s rate=%s", window_label, rate_value)
            return Response(
                {"error": f"Too many requests. Search rate limit exceeded for the {window_label} window."},
                status=status.HTTP_429_TOO_MANY_REQUESTS
            )

        # 2. Input Validation
        raw_query = request.data.get('query', '')
        query = sanitize_search_query(raw_query)
        suspicious_patterns = detect_suspicious_query_patterns(raw_query)
        if suspicious_patterns:
            create_security_log(
                request=request,
                event_type='search_query',
                original_value=raw_query,
                sanitized_value=query,
                matched_patterns=suspicious_patterns,
                metadata={'raw_length': len((raw_query or '').strip())},
            )

        if not query:
            return Response(
                {"error": "Query is a required field and cannot be empty."},
                status=status.HTTP_400_BAD_REQUEST
            )
        if len((raw_query or '').strip()) > 500:
            return Response(
                {"error": "Query cannot exceed 500 characters."},
                status=status.HTTP_400_BAD_REQUEST
            )

        raw_filters = request.data.get('filters') or {}
        filters = dict(raw_filters) if isinstance(raw_filters, dict) else {}
        if request.user.role == 'viewer':
            if not request.user.team:
                return Response(
                    {"error": "Viewer accounts must be assigned to a team before they can search."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            filters['team_owner'] = resolve_team_alias(request.user.team)
        elif filters.get('team_owner'):
            filters['team_owner'] = resolve_team_alias(filters['team_owner'])

        query_for_retrieval = expand_query_with_org_context(query)
        search_cache_key = build_search_response_cache_key(query, filters)
        top_k = request.data.get('top_k', 5)
        try:
            top_k = int(top_k)
        except (ValueError, TypeError):
            top_k = 5

        quota = None
        if getattr(request, 'user', None) and request.user.is_authenticated:
            quota = _get_or_create_user_quota(request.user)
            if quota.search_count >= get_daily_search_limit():
                logger.warning("Daily search limit reached for user_id=%s", request.user.id)
                return Response(
                    {
                        "error": "Daily search limit reached",
                        "reset_at": _format_utc_timestamp(quota.reset_at),
                        "limit": get_daily_search_limit(),
                    },
                    status=status.HTTP_429_TOO_MANY_REQUESTS,
                )

        cached_payload = cache.get(search_cache_key)
        if cached_payload is not None:
            cache_lookup_started_at = time.time()
            try:
                cached_result = decompress_json_payload(cached_payload)
            except Exception:
                logger.warning("Invalid cached search payload for key=%s", search_cache_key)
                cache.delete(search_cache_key)
            else:
                if not isinstance(cached_result, dict) or 'result' not in cached_result:
                    logger.warning("Malformed cached search response for key=%s", search_cache_key)
                    cache.delete(search_cache_key)
                else:
                    increment_cache_stat(SEARCH_STATS_HITS_KEY)
                    _increment_user_quota(quota)
                    response_time_ms = int((time.time() - cache_lookup_started_at) * 1000)
                    search_log = _create_search_log(query, cached_result['result'], response_time_ms, cache_hit=True)
                    logger.info("Served cached search response for query log_id=%s", search_log.id)
                    response_data = _build_search_response_data(
                        query=query,
                        query_expanded=cached_result.get('query_expanded', query_for_retrieval),
                        result=cached_result['result'],
                        response_time_ms=response_time_ms,
                        search_log_id=str(search_log.id),
                        cache_hit=True,
                    )
                    return Response(response_data, status=status.HTTP_200_OK)

        increment_cache_stat(SEARCH_STATS_MISSES_KEY)

        llm_tokens_today = get_llm_token_usage()
        max_daily_llm_tokens = get_max_daily_llm_tokens()
        if llm_tokens_today >= max_daily_llm_tokens:
            reset_at = get_llm_token_reset_at()
            logger.warning("Daily LLM usage limit reached: %s / %s", llm_tokens_today, max_daily_llm_tokens)
            return Response(
                {
                    "error": "The daily LLM usage limit has been reached. Please try again after reset.",
                    "reset_at": _format_utc_timestamp(reset_at),
                    "limit": max_daily_llm_tokens,
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        # 3. Time execution and generate the answer
        start_time = time.time()
        try:
            generator = AnswerGenerator()
            result = generator.answer(
                query=query_for_retrieval,
                filters=filters,
                top_k_final=top_k,
            )
        except Exception as e:
            logger.exception("Pipeline crashed insideSearchView")
            return Response(
                {"error": f"An error occurred while generating the response: {str(e)}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

        _increment_user_quota(quota)

        response_time_ms = int((time.time() - start_time) * 1000)

        # 4. Extract logs payload and save to PostgreSQL
        search_log = _create_search_log(query, result, response_time_ms, cache_hit=False)

        logger.info(f"Query logged. ID: {search_log.id}, Latency: {response_time_ms}ms, Confidence: {search_log.confidence_score}")

        if not result.get('error') and not result.get('is_fallback', False):
            cached_result = {
                "query_expanded": query_for_retrieval,
                "result": result,
            }
            cache.set(
                search_cache_key,
                compress_json_payload(cached_result),
                timeout=get_search_response_cache_ttl(query),
            )
            register_query_cache_documents(_extract_cited_document_ids(result), search_cache_key)

        # 5. Formulate final response body with both signals
        response_data = _build_search_response_data(
            query=query,
            query_expanded=query_for_retrieval,
            result=result,
            response_time_ms=response_time_ms,
            search_log_id=str(search_log.id),
            cache_hit=False,
        )
        return Response(response_data, status=status.HTTP_200_OK)


class SearchHistoryView(APIView):
    """
    GET /api/search/history/

    Retrieves search logs history up to a limit (default: 50, maximum query: limit=N).
    """

    permission_classes = [IsEditorOrAdminRole]

    def get(self, request):
        limit = request.query_params.get('limit', 50)
        try:
            limit = int(limit)
            if limit <= 0:
                limit = 50
        except ValueError:
            limit = 50

        # Retrieve the logs, ordered newest first
        logs = SearchLog.objects.all().order_by('-created_at')[:limit]

        data = []
        for log in logs:
            citation_count = len(log.citation_sources) if isinstance(log.citation_sources, list) else 0
            data.append({
                "search_id": str(log.id),
                "query_text": log.query_text,
                "confidence_score": log.confidence_score,
                "response_time_ms": log.response_time_ms,
                "citation_count": citation_count,
                "created_at": log.created_at.isoformat()
            })

        return Response(data, status=status.HTTP_200_OK)


class FeedbackView(APIView):
    """
    POST /api/feedback/

    Registers helpful/not_helpful user feedback ratings on generated responses.
    """

    permission_classes = [IsEditorOrAdminRole]

    def post(self, request):
        search_id = request.data.get('search_id')
        rating = request.data.get('rating')
        comment = request.data.get('comment', '')

        if not search_id:
            return Response({"error": "search_id is a required field."}, status=status.HTTP_400_BAD_REQUEST)
        if not rating:
            return Response({"error": "rating is a required field."}, status=status.HTTP_400_BAD_REQUEST)
        if rating not in ['helpful', 'not_helpful']:
            return Response({"error": "rating must be either 'helpful' or 'not_helpful'."}, status=status.HTTP_400_BAD_REQUEST)

        # Validate that the search_id points to an existing log
        try:
            search_log = SearchLog.objects.get(id=search_id)
        except (SearchLog.DoesNotExist, ValidationError, ValueError):
            return Response(
                {"error": f"SearchLog entry with ID '{search_id}' does not exist."},
                status=status.HTTP_404_NOT_FOUND
            )

        # Create or update feedback (OneToOne)
        try:
            feedback, created = Feedback.objects.update_or_create(
                search_log=search_log,
                defaults={
                    "rating": rating,
                    "comment": comment
                }
            )
            return Response({
                "message": "Feedback recorded",
                "feedback_id": str(feedback.id)
            }, status=status.HTTP_201_CREATED)
        except Exception as e:
            logger.exception("Database error while recording feedback")
            return Response(
                {"error": f"Failed to record feedback: {str(e)}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class SearchDetailView(APIView):
    """
    GET /api/search/{search_id}/

    Retrieves full details of a specific search query.
    """

    permission_classes = [IsEditorOrAdminRole]

    def get(self, request, search_id):
        try:
            log = SearchLog.objects.get(id=search_id)
        except (SearchLog.DoesNotExist, ValidationError, ValueError):
            return Response(
                {"error": f"Search log with ID '{search_id}' not found."},
                status=status.HTTP_404_NOT_FOUND
            )

        # Retrieve optional feedback
        feedback_data = None
        if hasattr(log, 'feedback'):
            fb = log.feedback
            feedback_data = {
                "id": str(fb.id),
                "rating": fb.rating,
                "comment": fb.comment,
                "created_at": fb.created_at.isoformat()
            }

        data = {
            "search_id": str(log.id),
            "query_text": log.query_text,
            "response_text": log.response_text,
            "confidence_score": log.confidence_score,
            "response_time_ms": log.response_time_ms,
            "retrieved_chunk_ids": log.retrieved_chunk_ids,
            "citation_sources": log.citation_sources,
            "top_reranker_score": log.top_reranker_score,
            "created_at": log.created_at.isoformat(),
            "feedback": feedback_data
        }
        return Response(data, status=status.HTTP_200_OK)
