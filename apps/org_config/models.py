import uuid
from django.db import models
from django.db.models import JSONField

class OrgConfig(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    config_json = JSONField()
    uploaded_at = models.DateTimeField(auto_now_add=True)
    is_active = models.BooleanField(default=False)

    def save(self, *args, **kwargs):
        if self.is_active:
            OrgConfig.objects.filter(is_active=True).update(is_active=False)
        super().save(*args, **kwargs)

    @classmethod
    def set_active(cls, config_id):
        cls.objects.update(is_active=False)
        cls.objects.filter(id=config_id).update(is_active=True)
