from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.ingestion.bulk_importer import run_bulk_import


class Command(BaseCommand):
    help = 'Recursively import supported documents from a filesystem directory.'

    def add_arguments(self, parser):
        parser.add_argument('--source', required=True, help='Path to the source directory')
        parser.add_argument('--team', required=True, help='Default team_owner for imported files')
        parser.add_argument('--category', default='wiki', help='Default doc_category')
        parser.add_argument('--recursive', action='store_true', help='Walk subdirectories recursively')
        parser.add_argument('--dry-run', action='store_true', help='Preview without indexing')
        parser.add_argument('--skip-existing', action='store_true', help='Skip files already indexed by checksum')
        parser.add_argument('--concurrency', type=int, default=4, help='Parallel ingestion workers')

    def handle(self, *args, **options):
        source_dir = Path(options['source']).expanduser().resolve()
        if not source_dir.exists() or not source_dir.is_dir():
            raise CommandError(f'Source directory not found: {source_dir}')

        log_path = Path(settings.BASE_DIR) / 'bulk_import_log.json'
        result = run_bulk_import(
            source_dir=source_dir,
            team=options['team'],
            category=options['category'],
            recursive=options['recursive'],
            dry_run=options['dry_run'],
            skip_existing=options['skip_existing'],
            concurrency=options['concurrency'],
            log_path=log_path,
        )

        summary = result['summary']
        imported_or_previewed = summary['dry_run'] if options['dry_run'] else summary['imported']
        verb = 'Would import' if options['dry_run'] else 'Imported'
        self.stdout.write(
            self.style.SUCCESS(
                f"{verb} {imported_or_previewed} files, "
                f"{summary['failed']} failed, {summary['skipped']} skipped"
            )
        )
        self.stdout.write(f'Log written to {log_path}')
