import uuid

from django.db import migrations, models
from django.utils import timezone


def _column_names(schema_editor):
    with schema_editor.connection.cursor() as cursor:
        return {
            column.name
            for column in schema_editor.connection.introspection.get_table_description(cursor, 'auth_user')
        }


def _add_rbac_fields(apps, schema_editor):
    existing_columns = _column_names(schema_editor)
    with schema_editor.connection.cursor() as cursor:
        if 'role' not in existing_columns:
            cursor.execute("ALTER TABLE auth_user ADD COLUMN role varchar(20)")
        if 'team' not in existing_columns:
            cursor.execute("ALTER TABLE auth_user ADD COLUMN team varchar(200)")
        if 'api_key' not in existing_columns:
            cursor.execute("ALTER TABLE auth_user ADD COLUMN api_key varchar(36)")

        cursor.execute("UPDATE auth_user SET role = 'viewer' WHERE role IS NULL OR role = ''")
        cursor.execute("UPDATE auth_user SET team = '' WHERE team IS NULL")
        cursor.execute("SELECT id FROM auth_user WHERE api_key IS NULL OR api_key = ''")
        for (user_id,) in cursor.fetchall():
            cursor.execute(
                "UPDATE auth_user SET api_key = %s WHERE id = %s",
                [str(uuid.uuid4()), user_id],
            )


def _remove_rbac_fields(apps, schema_editor):
    existing_columns = _column_names(schema_editor)
    with schema_editor.connection.cursor() as cursor:
        for field_name in ('api_key', 'team', 'role'):
            if field_name in existing_columns:
                cursor.execute(f"ALTER TABLE auth_user DROP COLUMN {field_name}")


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name='User',
                    fields=[
                        ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                        ('password', models.CharField(max_length=128, verbose_name='password')),
                        ('last_login', models.DateTimeField(blank=True, null=True, verbose_name='last login')),
                        ('is_superuser', models.BooleanField(default=False, help_text='Designates that this user has all permissions without explicitly assigning them.', verbose_name='superuser status')),
                        ('username', models.CharField(error_messages={'unique': 'A user with that username already exists.'}, help_text='Required. 150 characters or fewer. Letters, digits and @/./+/-/_ only.', max_length=150, unique=True, verbose_name='username')),
                        ('first_name', models.CharField(blank=True, max_length=150, verbose_name='first name')),
                        ('last_name', models.CharField(blank=True, max_length=150, verbose_name='last name')),
                        ('email', models.EmailField(blank=True, max_length=254, verbose_name='email address')),
                        ('is_staff', models.BooleanField(default=False, help_text='Designates whether the user can log into this admin site.', verbose_name='staff status')),
                        ('is_active', models.BooleanField(default=True, help_text='Designates whether this user should be treated as active. Unselect this instead of deleting accounts.', verbose_name='active')),
                        ('date_joined', models.DateTimeField(default=timezone.now, verbose_name='date joined')),
                        ('role', models.CharField(choices=[('admin', 'Admin'), ('editor', 'Editor'), ('viewer', 'Viewer')], db_index=True, default='viewer', max_length=20)),
                        ('team', models.CharField(blank=True, db_index=True, default='', max_length=200)),
                        ('api_key', models.UUIDField(db_index=True, default=uuid.uuid4, editable=False, unique=True)),
                        ('groups', models.ManyToManyField(blank=True, db_table='auth_user_groups', help_text='The groups this user belongs to.', related_name='user_set', related_query_name='user', to='auth.group', verbose_name='groups')),
                        ('user_permissions', models.ManyToManyField(blank=True, db_table='auth_user_user_permissions', help_text='Specific permissions for this user.', related_name='user_set', related_query_name='user', to='auth.permission', verbose_name='user permissions')),
                    ],
                    options={
                        'db_table': 'auth_user',
                    },
                ),
            ],
            database_operations=[
                migrations.RunPython(_add_rbac_fields, _remove_rbac_fields),
            ],
        ),
    ]
