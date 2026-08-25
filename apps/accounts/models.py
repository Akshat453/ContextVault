import secrets

from django.contrib.auth.models import AbstractUser, Group, Permission
from django.contrib.auth.hashers import check_password, make_password
from django.db import models

from .managers import UserManager


class User(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = 'admin', 'Admin'
        EDITOR = 'editor', 'Editor'
        VIEWER = 'viewer', 'Viewer'

    id = models.AutoField(primary_key=True)
    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.VIEWER,
        db_index=True,
    )
    team = models.CharField(
        max_length=200,
        blank=True,
        default='',
        db_index=True,
    )
    api_key_prefix = models.CharField(max_length=24, blank=True, default='', db_index=True)
    api_key_hash = models.CharField(max_length=255, blank=True, default='')
    groups = models.ManyToManyField(
        Group,
        verbose_name='groups',
        blank=True,
        help_text='The groups this user belongs to.',
        related_name='user_set',
        related_query_name='user',
        db_table='auth_user_groups',
    )
    user_permissions = models.ManyToManyField(
        Permission,
        verbose_name='user permissions',
        blank=True,
        help_text='Specific permissions for this user.',
        related_name='user_set',
        related_query_name='user',
        db_table='auth_user_user_permissions',
    )

    objects = UserManager()

    class Meta:
        db_table = 'auth_user'

    @staticmethod
    def build_api_key() -> str:
        return f"ks_{secrets.token_urlsafe(32)}"

    @staticmethod
    def build_api_key_prefix(raw_key: str) -> str:
        return (raw_key or '')[:12]

    def set_api_key(self, raw_key: str | None = None) -> str:
        raw_key = raw_key or self.build_api_key()
        self.api_key_prefix = self.build_api_key_prefix(raw_key)
        self.api_key_hash = make_password(raw_key)
        self._plain_api_key = raw_key
        return raw_key

    def verify_api_key(self, raw_key: str) -> bool:
        if not self.api_key_hash:
            return False
        return check_password(raw_key, self.api_key_hash)

    @property
    def is_admin_role(self):
        return self.role == self.Role.ADMIN

    @property
    def is_editor_role(self):
        return self.role == self.Role.EDITOR

    @property
    def is_viewer_role(self):
        return self.role == self.Role.VIEWER

    @property
    def can_upload_documents(self):
        return self.role in {self.Role.ADMIN, self.Role.EDITOR}

    @property
    def can_view_analytics(self):
        return self.role in {self.Role.ADMIN, self.Role.EDITOR}

    @property
    def can_manage_users(self):
        return self.role == self.Role.ADMIN

    @property
    def can_configure_org(self):
        return self.role == self.Role.ADMIN

    @property
    def api_key(self):
        return getattr(self, '_plain_api_key', None)
