from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Run a persistent APScheduler loop for recurring incremental GitHub org sync.'

    def add_arguments(self, parser):
        parser.add_argument('--org', required=True)
        parser.add_argument('--interval', default='6h')

    def handle(self, *args, **options):
        try:
            from apscheduler.schedulers.blocking import BlockingScheduler
        except ImportError as exc:
            raise RuntimeError('APScheduler dependency is required to run schedule_sync') from exc

        from apps.ingestion.connectors.codebase_sync import CodebaseSyncPipeline

        interval_raw = options['interval'].strip().lower()
        if interval_raw.endswith('h'):
            hours = int(interval_raw[:-1])
            kwargs = {'hours': hours}
        elif interval_raw.endswith('m'):
            minutes = int(interval_raw[:-1])
            kwargs = {'minutes': minutes}
        else:
            raise ValueError('Interval must end with h or m, e.g. 6h or 30m')

        scheduler = BlockingScheduler(timezone='UTC')
        pipeline = CodebaseSyncPipeline()
        scheduler.add_job(
            pipeline.sync_organisation,
            'interval',
            kwargs={'org_name': options['org'], 'incremental': True},
            **kwargs,
        )
        self.stdout.write(self.style.SUCCESS(
            f"Starting scheduler for org={options['org']} interval={options['interval']}. Keep this process running."
        ))
        scheduler.start()
