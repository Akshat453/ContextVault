import logging
from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from apps.analytics.models import Feedback
from apps.retrieval.models import SearchLog

logger = logging.getLogger(__name__)


@shared_task
def cleanup_old_searches_task() -> dict:
    cutoff = timezone.now() - timedelta(days=90)
    old_searches = SearchLog.objects.filter(created_at__lt=cutoff)
    feedback_count = Feedback.objects.filter(search_log__in=old_searches).count()
    search_count = old_searches.count()
    old_searches.delete()

    logger.info(
        "Cleanup old searches completed cutoff=%s searches_deleted=%s feedback_deleted=%s",
        cutoff.isoformat(),
        search_count,
        feedback_count,
    )
    return {
        'cutoff': cutoff.isoformat(),
        'searches_deleted': search_count,
        'feedback_deleted': feedback_count,
    }
