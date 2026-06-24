"""
Retrieval API Views — Handles RAG-based search queries, logging, history, and feedback.
"""

import time
import logging
from django.core.cache import cache
from django.core.exceptions import ValidationError
from rest_framework import status
from rest_framework.views import APIView
from rest_framework.response import Response

from apps.core.org_config import expand_query_with_org_context, resolve_team_alias
from apps.retrieval.models import SearchLog
from apps.analytics.models import Feedback
from apps.chat.answer_generator import AnswerGenerator

logger = logging.getLogger(__name__)


def get_client_ip(request):
    """
    Extract the client's IP address from request metadata.
    Handles reverse proxies like Nginx/Load Balancers by checking HTTP_X_FORWARDED_FOR.
    """
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded_for:
        ip = x_forwarded_for.split(',')[0].strip()
    else:
        ip = request.META.get('REMOTE_ADDR')
    return ip


def is_rate_limited(ip, max_requests=20, period=60):
    """
    Sliding window rate limiter using Django's LocMemCache.
    Limits request counts to `max_requests` within a sliding `period` window of seconds.
    """
    cache_key = f"rate_limit_{ip}"
    requests = cache.get(cache_key, [])
    now = time.time()
    
    # Remove older requests outside the sliding window
    requests = [req_time for req_time in requests if now - req_time < period]
    
    if len(requests) >= max_requests:
        return True
        
    requests.append(now)
    # Set cache lifetime slightly longer than the period window
    cache.set(cache_key, requests, timeout=period + 10)
    return False


class SearchView(APIView):
    """
    POST /api/search/

    Processes the natural language query using RAG.
    Rate-limited to 20 requests per minute per IP address.
    Logs every search with retrieval statistics to PostgreSQL.
    """

    def post(self, request):
        # 1. IP-based Rate Limiting check
        ip = get_client_ip(request)
        if is_rate_limited(ip):
            logger.warning(f"Rate limit exceeded for IP: {ip}")
            return Response(
                {"error": "Too many requests. You are limited to 20 searches per minute."},
                status=status.HTTP_429_TOO_MANY_REQUESTS
            )

        # 2. Input Validation
        query = request.data.get('query', '').strip()
        if not query:
            return Response(
                {"error": "Query is a required field and cannot be empty."},
                status=status.HTTP_400_BAD_REQUEST
            )
        if len(query) > 500:
            return Response(
                {"error": "Query cannot exceed 500 characters."},
                status=status.HTTP_400_BAD_REQUEST
            )

        filters = request.data.get('filters', None)
        if filters and filters.get('team_owner'):
            filters['team_owner'] = resolve_team_alias(filters['team_owner'])

        query_for_retrieval = expand_query_with_org_context(query)
        top_k = request.data.get('top_k', 5)
        try:
            top_k = int(top_k)
        except (ValueError, TypeError):
            top_k = 5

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

        response_time_ms = int((time.time() - start_time) * 1000)

        # 4. Extract logs payload and save to PostgreSQL
        retrieved_chunk_ids = [str(chunk['chunk_id']) for chunk in result.get('chunks', []) if 'chunk_id' in chunk]
        citation_sources = [source['document_title'] for source in result.get('sources', [])]
        top_reranker_score = result.get('top_reranker_score', 0.0)

        search_log = SearchLog.objects.create(
            query_text=query,
            response_text=result.get('answer', ''),
            confidence_score=result.get('confidence', 0.0),
            response_time_ms=response_time_ms,
            retrieved_chunk_ids=retrieved_chunk_ids,
            citation_sources=citation_sources,
            top_reranker_score=top_reranker_score
        )

        logger.info(f"Query logged. ID: {search_log.id}, Latency: {response_time_ms}ms, Confidence: {search_log.confidence_score}")

        # 5. Formulate final response body with both signals
        response_data = {
            "search_id": str(search_log.id),
            "query": query,
            "query_expanded": query_for_retrieval,
            "answer": result.get('answer', ''),
            "citations": result.get('citations', {}),
            "sources": result.get('sources', []),

            # Signal 1: Retrieval Confidence
            "retrieval_confidence": result.get('retrieval_confidence', 0.0),
            "retrieval_level": result.get('retrieval_level', 'low'),

            # Signal 2: Faithfulness Score
            "faithfulness_score": result.get('faithfulness_score', 0.0),
            "faithfulness_level": result.get('faithfulness_level', 'low'),
            "faithfulness_flag": result.get('faithfulness_flag', False),
            "warning_phrases": result.get('warning_phrases', []),

            # Combined
            "overall_reliability": result.get('overall_reliability', 0.0),
            "overall_level": result.get('overall_level', 'low'),

            # Legacy (backward compat — frontend may still read 'confidence')
            "confidence": result.get('confidence', 0.0),
            "confidence_level": result.get('confidence_level', 'low'),

            "is_fallback": result.get('is_fallback', True),
            "response_time_ms": response_time_ms,
        }
        return Response(response_data, status=status.HTTP_200_OK)


class SearchHistoryView(APIView):
    """
    GET /api/search/history/

    Retrieves search logs history up to a limit (default: 50, maximum query: limit=N).
    """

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
