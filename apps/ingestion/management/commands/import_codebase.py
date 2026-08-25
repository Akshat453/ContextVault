from django.core.management.base import BaseCommand

from apps.ingestion.connectors.github_connector import GitHubConnector
from apps.ingestion.import_utils import summarize_counts


class Command(BaseCommand):
    help = 'Compatibility wrapper for PAT-based single-repo codebase import.'

    def add_arguments(self, parser):
        parser.add_argument('--repo', required=True, help='GitHub repository URL')
        parser.add_argument('--token', required=True, help='GitHub personal access token')
        parser.add_argument('--languages', default='python,javascript', help='Accepted for compatibility; current connector auto-detects supported files')
        parser.add_argument('--team', default='', help='Default team owner')
        parser.add_argument('--branch', default='main', help='Branch to clone')

    def handle(self, *args, **options):
        connector = GitHubConnector(
            repo_url=options['repo'],
            token=options['token'],
            branch=options['branch'],
            team=options['team'],
        )
        results = connector.sync()
        summary = summarize_counts(results)
        self.stdout.write(self.style.SUCCESS(
            f"Imported {summary['imported']} files, {summary['failed']} failed, {summary['skipped']} skipped"
        ))
