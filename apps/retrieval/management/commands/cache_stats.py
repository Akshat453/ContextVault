from django.core.management.base import BaseCommand

from apps.core.cache_utils import get_search_cache_stats


class Command(BaseCommand):
    help = "Print search cache hit/miss statistics."

    def handle(self, *args, **options):
        stats = get_search_cache_stats()
        self.stdout.write("Search cache statistics")
        self.stdout.write(f"hits: {stats['hits']}")
        self.stdout.write(f"misses: {stats['misses']}")
        self.stdout.write(f"hit_rate_percent: {stats['hit_rate_percent']}")
