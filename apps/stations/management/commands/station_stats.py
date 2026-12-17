from django.core.management.base import BaseCommand

from apps.stations.selectors import get_geocoding_stats


class Command(BaseCommand):
    help = "Report fuel station totals and geocoding coverage for the active dataset."

    def handle(self, *args, **options):
        stats = get_geocoding_stats()
        active = stats["active_stations"]
        coverage = 100 * stats["verified"] / active if active else 0
        for label, key in (
            ("Total physical stations", "total_stations"),
            ("Total price observations", "total_observations"),
            ("Active dataset stations", "active_stations"),
            ("Verified stations", "verified"),
            ("Pending stations", "pending"),
            ("Failed stations", "failed"),
            ("Ambiguous stations", "ambiguous"),
        ):
            self.stdout.write(f"{label}: {stats[key]:,}")
        self.stdout.write(f"Active geocoding coverage: {coverage:.2f}%")
        for label, key in (
            ("Minimum effective fuel price", "min_price"),
            ("Maximum effective fuel price", "max_price"),
            ("Average effective fuel price", "average_price"),
        ):
            value = stats[key]
            self.stdout.write(f"{label}: {value:.8f}" if value is not None else f"{label}: unavailable")
        self.stdout.write("Active station coverage by state (verified / total, pending, ambiguous, failed)")
        for state in stats["by_state"]:
            self.stdout.write(
                f"{state['state']}: {state['verified']:,} / {state['total']:,}, "
                f"{state['pending']:,}, {state['ambiguous']:,}, {state['failed']:,}"
            )
