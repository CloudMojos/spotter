from pathlib import Path
from time import perf_counter

from django.core.management.base import BaseCommand, CommandError

from apps.stations.services.ingestion import InvalidCSV, import_dataset


class Command(BaseCommand):
    help = "Import US fuel stations and prices from a CSV dataset."

    def add_arguments(self, parser):
        parser.add_argument("path", type=Path)
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--batch-size", type=int, default=1000)
        parser.add_argument("--force", action="store_true")

    def handle(self, *args, **options):
        started = perf_counter()
        if options["batch_size"] < 1:
            raise CommandError("--batch-size must be positive")
        try:
            summary = import_dataset(
                options["path"], dry_run=options["dry_run"], batch_size=options["batch_size"],
                force=options["force"],
            )
        except (OSError, UnicodeError, InvalidCSV) as exc:
            raise CommandError(str(exc)) from exc

        if options["dry_run"]:
            self.stdout.write("Dry run. No database changes.")
        if summary.skipped:
            self.stdout.write("Dataset checksum already imported. Use --force to reactivate it.")
        for label, value in (
            ("Total CSV rows", summary.total_rows),
            ("Valid US rows (before deduplication)", summary.valid_rows),
            ("Invalid rows", summary.invalid_rows),
            ("Non-US rows excluded", summary.non_us_rows),
            ("Exact duplicates removed", summary.duplicate_rows),
            ("Physical stations in CSV", summary.physical_stations),
            ("Physical stations created", summary.stations_created),
            ("Physical stations updated", summary.stations_updated),
            ("Conflicting station identities (OPIS IDs)", summary.conflicting_identities),
            ("Fuel price observations created", summary.observations_created),
            ("Active stations pending geocoding", summary.pending_stations),
        ):
            self.stdout.write(f"{label}: {value:,}")
        self.stdout.write(f"Execution time: {perf_counter() - started:.2f}s")
        if summary.errors:
            raise CommandError("Import rejected because of invalid rows.\n" + "\n".join(summary.errors))
