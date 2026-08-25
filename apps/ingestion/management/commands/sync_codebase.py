from django.core.management.base import BaseCommand

from apps.ingestion.connectors.codebase_sync import CodebaseSyncPipeline


class Command(BaseCommand):
    help = 'Sync code from a GitHub organization or a single repo using the GitHub App integration.'

    def add_arguments(self, parser):
        parser.add_argument('--org', required=True)
        parser.add_argument('--repo')
        parser.add_argument('--full', action='store_true')

    def handle(self, *args, **options):
        pipeline = CodebaseSyncPipeline()
        if options.get('repo'):
            result = pipeline.sync_single_repo(
                repo_name=options['repo'],
                incremental=not options['full'],
            )
            self.stdout.write(self.style.SUCCESS(str(result)))
            return
        result = pipeline.sync_organisation(
            org_name=options['org'],
            incremental=not options['full'],
        )
        self.stdout.write(self.style.SUCCESS(str(result)))
