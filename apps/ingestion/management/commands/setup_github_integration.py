from django.core.management.base import BaseCommand

from apps.ingestion.connectors.github_org_connector import GitHubOrgConnector
from apps.ingestion.models import GitHubOrgSyncConfig


class Command(BaseCommand):
    help = 'Validate GitHub App org integration and persist org sync configuration.'

    def add_arguments(self, parser):
        parser.add_argument('--org', required=True)
        parser.add_argument('--app-id', required=True)
        parser.add_argument('--private-key', required=True)
        parser.add_argument('--installation-id', required=True)
        parser.add_argument('--webhook-secret', default='')

    def handle(self, *args, **options):
        connector = GitHubOrgConnector(
            app_id=options['app_id'],
            private_key_path=options['private_key'],
            installation_id=options['installation_id'],
            org_name=options['org'],
        )
        repos = connector.discover_repos()
        total_files = 0
        for repo in repos[:10]:
            total_files += len(connector.get_file_tree(repo['name'], repo['default_branch']))

        self.stdout.write(self.style.SUCCESS(f"Discovered {len(repos)} repositories in {options['org']}"))
        self.stdout.write(f"Sample estimated supported files across first 10 repos: {total_files}")
        config, _ = GitHubOrgSyncConfig.objects.update_or_create(
            org_name=options['org'],
            defaults={
                'app_id': str(options['app_id']),
                'installation_id': str(options['installation_id']),
                'private_key_path': options['private_key'],
                'webhook_secret': options['webhook_secret'],
                'status': GitHubOrgSyncConfig.Status.ACTIVE,
            },
        )
        self.stdout.write(self.style.SUCCESS(f"Saved GitHub App integration config for {config.org_name}"))
