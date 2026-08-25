import uuid

from django.conf import settings
from django.db import models


class SecurityLog(models.Model):
    class EventType(models.TextChoices):
        SEARCH_QUERY = 'search_query', 'Search Query'

    class Severity(models.TextChoices):
        LOW = 'low', 'Low'
        MEDIUM = 'medium', 'Medium'
        HIGH = 'high', 'High'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event_type = models.CharField(max_length=50, choices=EventType.choices, db_index=True)
    severity = models.CharField(max_length=20, choices=Severity.choices, default=Severity.LOW, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='security_logs',
    )
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    path = models.CharField(max_length=255, blank=True, default='')
    original_value = models.TextField(blank=True, default='')
    sanitized_value = models.TextField(blank=True, default='')
    matched_patterns = models.JSONField(default=list, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'security_logs'
        ordering = ['-created_at']
        verbose_name = 'Security Log'
        verbose_name_plural = 'Security Logs'

    def __str__(self):
        return f"{self.event_type} ({self.severity}) @ {self.created_at:%Y-%m-%d %H:%M:%S}"
