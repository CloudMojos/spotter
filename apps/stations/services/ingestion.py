import csv
import hashlib
import io
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.db import connection, transaction
from django.utils import timezone

from apps.stations.constants import CANADIAN_PROVINCES, CSV_HEADERS, US_STATES
from apps.stations.models import FuelDataset, FuelPrice, FuelStation
from apps.stations.services.pricing import resolve_effective_price

PRICE_PATTERN = re.compile(r"[0-9]+(?:\.[0-9]{1,8})?")
ID_PATTERN = re.compile(r"[0-9]{1,19}")


@dataclass
class ImportSummary:
    total_rows: int = 0
    valid_rows: int = 0
    invalid_rows: int = 0
    non_us_rows: int = 0
    duplicate_rows: int = 0
    stations_created: int = 0
    stations_updated: int = 0
    conflicting_identities: int = 0
    observations_created: int = 0
    pending_stations: int = 0
    physical_stations: int = 0
    skipped: bool = False
    errors: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class SourceRow:
    line: int
    opis_id: int
    name: str
    address: str
    city: str
    state: str
    rack_id: int
    price: Decimal

    @property
    def identity(self):
        natural_key = (self.opis_id, self.address.casefold(), self.city.casefold(), self.state)
        return hashlib.sha256(json.dumps(natural_key).encode()).hexdigest()


class InvalidCSV(ValueError):
    pass


def parse_id(value, label, minimum=0):
    if not ID_PATTERN.fullmatch(value) or not minimum <= int(value) <= 2**63 - 1:
        raise ValueError(f"invalid {label}")
    return int(value)


def parse_rows(data, summary):
    groups = defaultdict(list)
    seen = set()
    identities = defaultdict(set)
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    try:
        headers = reader.fieldnames or []
        missing = set(CSV_HEADERS) - set(headers)
        if missing:
            raise InvalidCSV(f"Missing required columns: {', '.join(sorted(missing))}")
        if len(headers) != len(set(headers)):
            raise InvalidCSV("Duplicate column headers")
        for record in reader:
            summary.total_rows += 1
            try:
                if None in record or any(value is None for value in record.values()):
                    raise ValueError("incorrect number of columns")
                raw = tuple(record[column] for column in CSV_HEADERS)
                opis, name, address, city, state, rack, price = (" ".join(s.split()) for s in raw)
                state = state.upper()
                if not all(0 < len(value) <= limit for value, limit in (
                    (name, 255), (address, 255), (city, 100),
                )):
                    raise ValueError("station name, address, or city is missing or too long")
                opis_id = parse_id(opis, "OPIS Truckstop ID", minimum=1)
                rack_id = parse_id(rack, "Rack ID")
                if not PRICE_PATTERN.fullmatch(price) or not 0 < Decimal(price) < 10000:
                    raise ValueError("Retail Price must be positive and fit a 12-digit decimal with 8 decimal places")
                if state in CANADIAN_PROVINCES:
                    summary.non_us_rows += 1
                    continue
                if state not in US_STATES:
                    raise ValueError("unrecognized state or province abbreviation")
            except (ValueError, InvalidOperation) as exc:
                summary.invalid_rows += 1
                if len(summary.errors) < 10:
                    summary.errors.append(f"Line {reader.line_num}: {exc}")
                continue

            summary.valid_rows += 1
            if raw in seen:
                summary.duplicate_rows += 1
                continue
            seen.add(raw)
            row = SourceRow(reader.line_num, opis_id, name, address, city, state, rack_id, Decimal(price))
            groups[row.identity].append(row)
            identities[opis_id].add((row.identity, name.casefold()))
    except csv.Error as exc:
        raise InvalidCSV(f"Malformed CSV near line {reader.line_num}: {exc}") from exc

    summary.physical_stations = len(groups)
    summary.conflicting_identities = sum(len(variants) > 1 for variants in identities.values())
    return groups


def import_dataset(path, *, dry_run=False, batch_size=1000, force=False):
    path = Path(path)
    data = path.read_bytes()
    checksum = hashlib.sha256(data).hexdigest()
    summary = ImportSummary()
    groups = parse_rows(data, summary)
    if summary.invalid_rows:
        return summary
    if not groups:
        raise InvalidCSV("No valid US fuel station rows found")
    if not dry_run:
        persist_dataset(path.name, checksum, groups, summary, batch_size, force)
    return summary


@transaction.atomic
def persist_dataset(filename, checksum, groups, summary, batch_size, force):
    # Serialize imports so the active dataset and its materialized prices switch together.
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [1784593301])

    dataset = FuelDataset.objects.filter(checksum=checksum).first()
    if dataset and not force:
        summary.skipped = True
        summary.pending_stations = FuelStation.objects.filter(
            effective_price__isnull=False, geocoding_status=FuelStation.GeocodingStatus.PENDING,
        ).count()
        return

    existing = FuelStation.objects.in_bulk(groups.keys(), field_name="identity")
    created = []
    updated = []
    now = timezone.now()
    for identity, rows in groups.items():
        representative = rows[0]
        names = Counter(row.name for row in rows)
        name = min(names, key=lambda value: (-names[value], -len(value), value.casefold(), value))
        variants = sorted(names, key=lambda value: (value.casefold(), value))
        price = resolve_effective_price(row.price for row in rows)
        station = existing.get(identity)
        if station is None:
            station = FuelStation(
                identity=identity, opis_id=representative.opis_id, address=representative.address,
                city=representative.city, state=representative.state,
                name=name, name_variants=variants, effective_price=price,
            )
            created.append(station)
            existing[identity] = station
        elif (station.name, station.name_variants, station.effective_price) != (name, variants, price):
            station.name = name
            station.name_variants = variants
            station.effective_price = price
            station.updated_at = now
            updated.append(station)

    FuelStation.objects.bulk_create(created, batch_size=batch_size)
    FuelStation.objects.bulk_update(
        updated, ["name", "name_variants", "effective_price", "updated_at"], batch_size=batch_size,
    )
    FuelStation.objects.filter(effective_price__isnull=False).exclude(
        pk__in=[station.pk for station in existing.values()],
    ).update(effective_price=None, updated_at=now)

    if dataset is None:
        dataset = FuelDataset.objects.create(filename=filename, checksum=checksum)
        observations = [
            FuelPrice(
                station=existing[identity], dataset=dataset, rack_id=row.rack_id,
                retail_price=row.price, source_row=row.line, source_name=row.name,
            )
            for identity, rows in groups.items()
            for row in rows
        ]
        FuelPrice.objects.bulk_create(observations, batch_size=batch_size)
        summary.observations_created = len(observations)

    FuelDataset.objects.filter(status=FuelDataset.Status.ACTIVE).exclude(pk=dataset.pk).update(
        status=FuelDataset.Status.ARCHIVED,
    )
    if dataset.status != FuelDataset.Status.ACTIVE:
        dataset.status = FuelDataset.Status.ACTIVE
        dataset.save(update_fields=["status"])

    summary.stations_created = len(created)
    summary.stations_updated = len(updated)
    summary.pending_stations = FuelStation.objects.filter(
        effective_price__isnull=False, geocoding_status=FuelStation.GeocodingStatus.PENDING,
    ).count()
