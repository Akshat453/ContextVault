from django.contrib.auth.hashers import make_password
from django.db import migrations, models


def _build_prefix(raw_key):
    return (raw_key or '')[:12]


def _migrate_api_keys_forward(apps, schema_editor):
    User = apps.get_model('accounts', 'User')
    for user in User.objects.exclude(api_key__isnull=True).only('id', 'api_key'):
        raw_key = str(user.api_key)
        User.objects.filter(pk=user.pk).update(
            api_key_prefix=_build_prefix(raw_key),
            api_key_hash=make_password(raw_key),
        )


def _migrate_api_keys_backward(apps, schema_editor):
    User = apps.get_model('accounts', 'User')
    User.objects.update(api_key_prefix='', api_key_hash='')


class Migration(migrations.Migration):
    dependencies = [
        ('accounts', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='user',
            name='api_key_prefix',
            field=models.CharField(blank=True, db_index=True, default='', max_length=24),
        ),
        migrations.AddField(
            model_name='user',
            name='api_key_hash',
            field=models.CharField(blank=True, default='', max_length=255),
        ),
        migrations.RunPython(_migrate_api_keys_forward, _migrate_api_keys_backward),
        migrations.RemoveField(
            model_name='user',
            name='api_key',
        ),
    ]
