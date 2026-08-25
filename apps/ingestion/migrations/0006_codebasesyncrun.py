import uuid

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('ingestion', '0005_chunk_metadata_githuborgsyncconfig_and_more'),
    ]

    operations = [
        migrations.CreateModel(
            name='CodebaseSyncRun',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('task_id', models.CharField(blank=True, db_index=True, max_length=255, null=True, unique=True)),
                ('org_name', models.CharField(db_index=True, max_length=255)),
                ('status', models.CharField(choices=[('queued', 'Queued'), ('in_progress', 'In Progress'), ('success', 'Success'), ('partial', 'Partial'), ('failed', 'Failed')], db_index=True, default='queued', max_length=20)),
                ('incremental', models.BooleanField(default=True)),
                ('progress_current', models.PositiveIntegerField(default=0)),
                ('progress_total', models.PositiveIntegerField(default=0)),
                ('repos_synced', models.PositiveIntegerField(default=0)),
                ('files_processed', models.PositiveIntegerField(default=0)),
                ('chunks_created', models.PositiveIntegerField(default=0)),
                ('chunks_deleted', models.PositiveIntegerField(default=0)),
                ('error_message', models.TextField(blank=True, default='')),
                ('summary', models.JSONField(blank=True, default=dict)),
                ('started_at', models.DateTimeField(blank=True, null=True)),
                ('finished_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={
                'verbose_name': 'Codebase Sync Run',
                'verbose_name_plural': 'Codebase Sync Runs',
                'db_table': 'codebase_sync_runs',
                'ordering': ['-created_at'],
            },
        ),
    ]
