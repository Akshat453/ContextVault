from django.core.management.base import BaseCommand

from apps.ingestion.connectors.github_connector import GitHubConnector
from apps.ingestion.import_utils import summarize_counts


class Command(BaseCommand):
    help = 'Import knowledge-bearing files from a GitHub repository.'

    def add_arguments(self, parser):
        parser.add_argument('--repo', required=True, help='GitHub repository URL')
        parser.add_argument('--token', required=True, help='GitHub personal access token')
        parser.add_argument('--branch', default='main', help='Branch to clone')
        parser.add_argument('--team', default='', help='Default team owner')

    def handle(self, *args, **options):
        connector = GitHubConnector(
            repo_url=options['repo'],
            token=options['token'],
            branch=options['branch'],
            team=options['team'],
        )
        results = connector.sync()
        summary = summarize_counts(results)
        self.stdout.write(
            self.style.SUCCESS(
                f"Imported {summary['imported']} files, "
                f"{summary['failed']} failed, {summary['skipped']} skipped"
            )
        )
