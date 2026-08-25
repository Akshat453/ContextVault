from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin

from .models import User


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    list_display = [
        'id',
        'username',
        'email',
        'role',
        'team',
        'is_active',
        'is_staff',
        'last_login',
    ]
    list_filter = ['role', 'team', 'is_active', 'is_staff', 'is_superuser']
    search_fields = ['username', 'email', 'first_name', 'last_name', 'team']
    fieldsets = DjangoUserAdmin.fieldsets + (
        ('RBAC', {'fields': ('role', 'team', 'api_key_prefix', 'api_key_hash')}),
    )
    readonly_fields = ['api_key_prefix', 'api_key_hash']
