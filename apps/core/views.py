"""
Health Check API — GET /api/health/

This endpoint verifies that all critical infrastructure services are running:
  1. PostgreSQL — Can Django execute a simple query?
  2. Qdrant     — Is the vector database reachable on its REST port?

WHY this matters:
  - During development, you'll often restart Docker containers. This endpoint
    tells you instantly if something is down instead of getting cryptic errors.
  - In production, load balancers use health endpoints to route traffic only
    to healthy instances.

HOW it works:
  - For PostgreSQL: We use Django's db.connection to run a raw "SELECT 1" query.
    If it succeeds, PostgreSQL is alive. If it throws, it's down.
  - For Qdrant: We make an HTTP GET request to Qdrant's built-in health
    endpoint (http://host:port). If we get a response, it's alive.
"""
import logging
import requests
from django.db import connection
from django.conf import settings
from rest_framework.decorators import api_view
from rest_framework.response import Response
from rest_framework import status

logger = logging.getLogger(__name__)


@api_view(['GET'])
def health_check(request):
    """
    Check the health of all infrastructure services.

    Returns:
        200 OK         — All services are healthy
        503 Service Unavailable — One or more services are down
    """
    health_status = {
        'status': 'healthy',       # Overall status, flipped to 'unhealthy' if any check fails
        'services': {}             # Individual service statuses
    }
    all_healthy = True

    # -------------------------------------------------------------------------
    # CHECK 1: PostgreSQL
    # -------------------------------------------------------------------------
    # We use Django's database connection to execute "SELECT 1".
    # This is the simplest possible query — it doesn't read any table,
    # it just confirms the database accepts connections and runs queries.
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        health_status['services']['postgresql'] = {
            'status': 'healthy',
            'host': settings.DATABASES['default']['HOST'],
            'port': settings.DATABASES['default']['PORT'],
        }
    except Exception as e:
        all_healthy = False
        health_status['services']['postgresql'] = {
            'status': 'unhealthy',
            'error': str(e),
        }
        logger.error(f"PostgreSQL health check failed: {e}")

    # -------------------------------------------------------------------------
    # CHECK 2: Qdrant Vector Database
    # -------------------------------------------------------------------------
    # Qdrant exposes a REST API. We hit its root URL — if it responds,
    # the service is up. We set a short timeout (3 seconds) so the health
    # check doesn't hang if Qdrant is completely unreachable.
    qdrant_url = f"http://{settings.QDRANT_HOST}:{settings.QDRANT_PORT}"
    try:
        headers = {}
        if getattr(settings, 'QDRANT_API_KEY', ''):
            headers['api-key'] = settings.QDRANT_API_KEY
        response = requests.get(qdrant_url, timeout=3, headers=headers)
        health_status['services']['qdrant'] = {
            'status': 'healthy',
            'host': settings.QDRANT_HOST,
            'port': settings.QDRANT_PORT,
        }
    except requests.exceptions.ConnectionError:
        all_healthy = False
        health_status['services']['qdrant'] = {
            'status': 'unhealthy',
            'error': f'Cannot connect to Qdrant at {qdrant_url}',
        }
        logger.error(f"Qdrant health check failed: Cannot connect to {qdrant_url}")
    except requests.exceptions.Timeout:
        all_healthy = False
        health_status['services']['qdrant'] = {
            'status': 'unhealthy',
            'error': f'Qdrant at {qdrant_url} timed out',
        }
        logger.error(f"Qdrant health check failed: Timeout at {qdrant_url}")

    # -------------------------------------------------------------------------
    # FINAL RESPONSE
    # -------------------------------------------------------------------------
    # If any service is down, we set overall status to 'unhealthy' and
    # return HTTP 503 (Service Unavailable). Load balancers interpret 503
    # as "don't send traffic to this instance".
    if not all_healthy:
        health_status['status'] = 'unhealthy'
        return Response(health_status, status=status.HTTP_503_SERVICE_UNAVAILABLE)

    return Response(health_status, status=status.HTTP_200_OK)
