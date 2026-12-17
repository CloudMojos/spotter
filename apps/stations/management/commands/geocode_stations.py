from time import perf_counter

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.stations.services.geocoding import geocode_stations, matches_station_name
from integrations.amazon_location import AmazonGeocoder
from integrations.exceptions import IntegrationError


def google_review_label(station, candidate):
    if candidate.business_status == "CLOSED_PERMANENTLY":
        return "Permanently closed"
    if candidate.business_status == "CLOSED_TEMPORARILY":
        return "Temporarily closed"
    geography = (
        (candidate.country, "US"), (candidate.state, station.state), (candidate.city, station.city),
    )
    if any(actual and " ".join(actual.casefold().split()) != " ".join(expected.casefold().split())
           for actual, expected in geography):
        return "Location mismatch"
    if not all(actual for actual, _ in geography):
        return "Locality unconfirmed"
    fuel_type = bool({"gas_station", "truck_stop"}.intersection(candidate.types))
    if matches_station_name(station, candidate.name):
        return "Name and locality match" if fuel_type else "Name and locality match · fuel stop type unconfirmed"
    if not fuel_type:
        return "Fuel stop type unconfirmed"
    return "Local fuel stop · check station identity"


class Command(BaseCommand):
    help = "Geocode active stations with Amazon Location or review unresolved stations with Google Maps."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int)
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument("--resolve-low-city", action="store_true",
                          help="Retry active stations with saved city confidence below 50%%")
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--max-requests", type=int, default=None)

    def handle(self, *args, **options):
        started = perf_counter()
        limit = options["limit"]
        if limit is not None and limit < 1:
            raise CommandError("--limit must be positive")
        resolve_low_city = options["resolve_low_city"]
        if resolve_low_city and (options["retry_failed"] or options["retry_ambiguous"]):
            raise CommandError("--resolve-low-city selects stations by city confidence alone")
        station_id = options["station_id"]
        selection = {
            "limit": limit,
            "resolve_low_city": resolve_low_city,
        }

        def progress(summary, station, status):
            if options["verbosity"] >= 2 or summary.processed % 25 == 0:
                self.stdout.write(f"Processed {summary.processed:,} stations. OPIS {station.opis_id}: {status}")
                self.stdout.flush()

        if options["dry_run"]:
            summary = geocode_stations(**selection)
            self.stdout.write(f"Dry run. Stations selected: {summary.selected:,}")
        else:
            try:
                with AmazonGeocoder(
                    settings.AWS_LOCATION_SERVER_KEY, region=settings.AWS_LOCATION_REGION,
                    timeout=settings.AWS_LOCATION_TIMEOUT_SECONDS,
                ) as client:
                    summary = geocode_stations(
                        client, **selection, progress=progress,
                        report=self.stdout.write if options["verbosity"] >= 2 else None,
                    )
            except IntegrationError as exc:
                raise CommandError(str(exc)) from None

        for label, value in (
            ("Stations processed", summary.processed),
            ("Verified matches", summary.verified),
            ("Remaining eligible stations", summary.remaining),
            ("Ambiguous matches", summary.ambiguous),
            ("Failed matches", summary.failed),
            ("Already verified stations skipped", summary.skipped),
            ("External API requests made", summary.requests),
            ("Remaining pending stations in scope", summary.pending),
        ):
            self.stdout.write(f"{label}: {value:,}")
        self.stdout.write(f"Execution time: {perf_counter() - started:.2f}s")
        if (options["resolve_stations"] or resolve_low_city) and summary.last_id and station_id is None:
            self.stdout.write(f"Resume with --after-id {summary.last_id}")
        if summary.stopped:
            self.stderr.write(f"Stopped: {summary.stopped}")
        if summary.provider_error:
            raise CommandError("Geocoding stopped after a provider error. Completed work was saved.")