from django.db.models.signals import post_save
from django.dispatch import receiver

from apps.analytics.models import Feedback
from apps.core.cache_utils import clear_analytics_caches
from apps.retrieval.models import SearchLog


@receiver(post_save, sender=SearchLog)
def invalidate_analytics_on_searchlog_save(sender, instance, created, **kwargs):
    if created:
        clear_analytics_caches()


@receiver(post_save, sender=Feedback)
def invalidate_analytics_on_feedback_save(sender, instance, **kwargs):
    clear_analytics_caches()
