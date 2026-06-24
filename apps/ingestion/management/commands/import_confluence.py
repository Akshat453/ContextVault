from django.core.management.base import BaseCommand

from apps.ingestion.connectors.confluence_connector import ConfluenceConnector
from apps.ingestion.import_utils import summarize_counts


class Command(BaseCommand):
    help = 'Import pages from a Confluence space using REST API v2.'

    def add_arguments(self, parser):
        parser.add_argument('--url', required=True, help='Confluence base URL')
        parser.add_argument('--username', required=True, help='Confluence username/email')
        parser.add_argument('--token', required=True, help='Confluence API token')
        parser.add_argument('--space', required=True, help='Confluence space key')
        parser.add_argument('--team', default='', help='Default team owner')

    def handle(self, *args, **options):
        connector = ConfluenceConnector(
            confluence_url=options['url'],
            username=options['username'],
            api_token=options['token'],
            space_key=options['space'],
            team=options['team'],
        )
        results = connector.sync()
        summary = summarize_counts(results)
        self.stdout.write(
            self.style.SUCCESS(
                f"Imported {summary['imported']} pages, "
                f"{summary['failed']} failed, {summary['skipped']} skipped"
            )
        )
