import re
from dataclasses import dataclass

from django.contrib.gis.geos import Point
from django.db import connection
from django.db.models import F
from django.utils import timezone

from apps.stations.models import FuelStation
from apps.stations.selectors import get_verified_stations
from integrations.amazon_location import ATTRIBUTION, QUERY_LIMIT, SOURCE
from integrations.exceptions import IntegrationError, RequestBudgetExhausted

STATUS = FuelStation.GeocodingStatus
GEOCODING_LOCK = 1784593302
CITY_CONFIDENCE_THRESHOLD = 0.5


@dataclass
class GeocodingSummary:
    processed: int = 0
    verified: int = 0
    ambiguous: int = 0
    failed: int = 0
    skipped: int = 0
    requests: int = 0
    remaining: int = 0
    pending: int = 0
    selected: int = 0
    stopped: str = ""
    provider_error: bool = False
    last_id: int | None = None


STORE_NUMBER = re.compile(r"#\s*(\d+)\b")
STATION_DESCRIPTION = re.compile(r"\b(?:truck\s*stop|(?:truck )?travel\s*(?:center|plaza)|stopping center)\b")


def station_name_key(name, city):
    def words(text):
        return " ".join(re.findall(r"[^\W_]+", text.casefold().replace("'", "").replace("’", "")))

    name = words(STORE_NUMBER.sub("", name))
    if locality := words(city):
        name = re.sub(rf"\b{re.escape(locality)}\b", " ", name)
    name = re.sub(r"\bbrothers\b", "bros", name)
    name = STATION_DESCRIPTION.sub(" ", name)
    return " ".join(name.split())


def matches_station_name(station, title):
    key = station_name_key(title, station.city)
    if not key:
        return False
    number = STORE_NUMBER.search(title)
    aliases = (station.name, *station.name_variants)
    station_numbers = {n for alias in aliases for n in STORE_NUMBER.findall(alias)}
    if number and station_numbers and number[1] not in station_numbers:
        return False
    return any(station_name_key(alias, station.city) == key for alias in aliases)


def has_city_confidence(candidate):
    return candidate.confidence_city is not None and candidate.confidence_city > CITY_CONFIDENCE_THRESHOLD


def confirm_places_address(station, client, places):
    checked = set()
    for place in places:
        if (place.city.casefold() != station.city.casefold() or place.state_code != station.state.upper()
                or not place.street or not place.house_number):
            continue
        query = f"{place.house_number} {place.street}, {station.city}, {station.state}"
        if query in checked or len(query) > QUERY_LIMIT:
            continue
        checked.add(query)
        for result in client.search(query):
            if (has_city_confidence(result) and result.state_code == place.state_code
                    and result.city.casefold() == place.city.casefold()
                    and result.street.casefold() == place.street.casefold()
                    and result.house_number.casefold() == place.house_number.casefold()):
                return result
    return None


def resolve_station(station, client, *, street_address=None, report=None, require_city_confidence=False):
    # A chain's public listing often omits the OPIS store number and exit description.
    name = STORE_NUMBER.sub("", station.name).strip()
    query = f"{street_address or name}, {station.city}, {station.state}"
    if len(query) > QUERY_LIMIT or not (street_address or name):
        return STATUS.AMBIGUOUS, None
    candidates = client.search(query) if street_address else client.search_station_name(query)
    first = next((item for item in candidates if not require_city_confidence or has_city_confidence(item)), None)
    if first is None and not street_address:
        brand = station_name_key(name, station.city)
        alternate = f"{brand}, {station.city}, {station.state}" if brand and brand != name.casefold() else None
        bias = [-98.58, 39.83]
        if require_city_confidence and station.address:
            street_query = f"{station.address}, {station.city}, {station.state}"
            if len(street_query) <= QUERY_LIMIT:
                street_results = client.search(street_query)
                local_street = next(
                    (item for item in street_results
                     if item.city.casefold() == station.city.casefold()
                     and item.state_code == station.state.upper()),
                    None,
                )
                if local_street:
                    bias = [local_street.longitude, local_street.latitude]
                    if report:
                        report(f"  Places search bias: {local_street.address_label!r}")
        places = client.search_businesses(query, bias, alternate_query=alternate)
        if require_city_confidence and client.search_text_available:
            first = confirm_places_address(station, client, places)
        else:
            first = next((item for item in places if not require_city_confidence or has_city_confidence(item)), None)
        if places and first is None:
            return STATUS.AMBIGUOUS, None
    if first is None:
        return (STATUS.AMBIGUOUS if candidates else STATUS.FAILED), None
    if report:
        report(f"  Selected first result: {first.name!r} · {first.address_label!r} · {first.latitude}, {first.longitude}")
    return STATUS.VERIFIED, first


def match_station(station, client):
    locality = f"{station.city} {station.state}"
    query = " ".join(f"{station.name} {station.address} {locality}".split())
    if len(query) > QUERY_LIMIT:
        query = f"{station.address} {locality}"
    if len(query) > QUERY_LIMIT:
        query = f"{station.name} {locality}"
    if len(query) > QUERY_LIMIT:
        return STATUS.AMBIGUOUS, None
    best = max(client.search(query), key=lambda result: result.confidence or 0, default=None)
    if best is None:
        return STATUS.FAILED, None
    if best.confidence is not None and best.confidence > 0.50:
        return STATUS.VERIFIED, best
    return STATUS.AMBIGUOUS, None


def geocode_stations(client=None, *, limit=None, retry_failed=False, retry_ambiguous=False,
                     backfill_amazon=False, resolve=False, after_id=0, station_id=None, street_address=None,
                     progress=None, report=None, resolve_low_city=False):
    stations = FuelStation.objects.filter(effective_price__isnull=False)
    pending = stations.filter(geocoding_status=STATUS.PENDING)
    statuses = [] if resolve else [STATUS.PENDING]
    if retry_failed:
        statuses.append(STATUS.FAILED)
    if retry_ambiguous:
        statuses.append(STATUS.AMBIGUOUS)
    eligible = stations.exclude(geocoding_source=SOURCE) if backfill_amazon else stations.filter(
        geocoding_status__in=statuses or [STATUS.FAILED, STATUS.AMBIGUOUS],
    )
    if resolve_low_city:
        eligible = stations.filter(geocoding_confidence_city__lt=CITY_CONFIDENCE_THRESHOLD)
    if after_id:
        eligible = eligible.filter(pk__gt=after_id)
    if station_id is not None:
        eligible = eligible.filter(pk=station_id)
    selected = eligible.order_by("pk")[:limit]
    skipped = get_verified_stations().filter(pk__in=stations).exclude(pk__in=eligible)
    summary = GeocodingSummary(skipped=skipped.count(), remaining=eligible.count())
    if client is None:
        summary.selected, summary.pending = selected.count(), pending.count()
        return summary

    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [GEOCODING_LOCK])
        if not cursor.fetchone()[0]:
            summary.stopped = "Another station geocoding run is in progress"
            summary.pending = pending.count()
            return summary
        try:
            for station in list(selected.defer("location")):
                if resolve or resolve_low_city:
                    status, result = resolve_station(station, client, street_address=street_address, report=report,
                                                     require_city_confidence=resolve_low_city)
                else:
                    status, result = match_station(station, client)
                    if status in (STATUS.FAILED, STATUS.AMBIGUOUS):
                        status, result = resolve_station(station, client, report=report)
                now = timezone.now()
                row = eligible.filter(
                    pk=station.pk, geocoding_status=station.geocoding_status,
                    geocoding_source=station.geocoding_source,
                )
                outcome = {} if resolve_low_city and result is None else dict(
                    geocoding_status=status,
                    geocoding_source=SOURCE,
                    geocoding_attribution=ATTRIBUTION if result else "",
                    geocoding_confidence=result.confidence if result else None,
                    geocoding_confidence_state=result.confidence_state if result else None,
                    geocoding_confidence_city=result.confidence_city if result else None,
                    location=Point(result.longitude, result.latitude, srid=4326) if result else None,
                    geocoded_at=now,
                )
                changed = row.update(**outcome, updated_at=now, geocoding_attempts=F("geocoding_attempts") + 1)
                if changed:
                    summary.processed += 1
                    if status == STATUS.VERIFIED:
                        summary.verified += 1
                    elif status == STATUS.AMBIGUOUS:
                        summary.ambiguous += 1
                    else:
                        summary.failed += 1
                    if progress:
                        progress(summary, station, status)
                summary.last_id = station.pk
        except RequestBudgetExhausted as exc:
            summary.stopped = str(exc)
        except IntegrationError as exc:
            summary.stopped, summary.provider_error = str(exc), True
        except KeyboardInterrupt:
            summary.stopped = "Interrupted"
        finally:
            cursor.execute("SELECT pg_advisory_unlock(%s)", [GEOCODING_LOCK])

    summary.remaining = eligible.count()
    summary.requests = client.requests_made
    summary.pending = pending.count()
    return summary
