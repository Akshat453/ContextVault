from django.contrib import admin

from .models import SecurityLog


@admin.register(SecurityLog)
class SecurityLogAdmin(admin.ModelAdmin):
    list_display = ['event_type', 'severity', 'user', 'ip_address', 'path', 'created_at']
    list_filter = ['event_type', 'severity', 'created_at']
    search_fields = ['original_value', 'sanitized_value', 'ip_address', 'path', 'user__username']
    readonly_fields = [
        'event_type',
        'severity',
        'user',
        'ip_address',
        'path',
        'original_value',
        'sanitized_value',
        'matched_patterns',
        'metadata',
        'created_at',
    ]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
