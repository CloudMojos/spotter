from dataclasses import dataclass
from decimal import Decimal
from itertools import accumulate

from django.conf import settings
from django.contrib.gis.geos import LineString
from django.db import connection

from apps.stations.models import FuelStation

from .fuel import MILE


@dataclass(frozen=True)
class StationCandidate:
    station_id: int
    price_per_gallon: Decimal
    route_miles: float
    detour_miles: float
    latitude: float
    longitude: float
    name: str = ""
    identity: str = ""
    opis_id: int | None = None
    attribution: str = ""

    def location(self):
        return {"name": self.name, "latitude": self.latitude, "longitude": self.longitude}


def segment_weights(distances, lengths, route_miles):
    known_miles = sum(miles for miles in distances if miles is not None)
    missing_length = sum(length for miles, length in zip(distances, lengths) if miles is None)
    if not missing_length:
        if not known_miles:
            return lengths  # Geometry lengths provide relative weights when mileage is unavailable.
        return [miles or 0.0 for miles in distances]

    # Allocate unreported road mileage in proportion to each missing shape's length.
    remaining_miles = max(route_miles - known_miles, 0)
    return [
        remaining_miles * length / missing_length if miles is None else miles
        for miles, length in zip(distances, lengths)
    ]


def station_candidates(route, route_miles):
    lines = [LineString(segment.coordinates, srid=4326).ewkt for segment in route.segments]
    distances = [
        float(segment.distance / MILE) if segment.distance is not None else None
        for segment in route.segments
    ]
    table = connection.ops.quote_name(FuelStation._meta.db_table)

    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            WITH shapes AS (
                SELECT sequence - 1 AS segment_index, ST_GeogFromText(line) AS shape
                FROM unnest(%s::text[]) WITH ORDINALITY AS route(line, sequence)
            ), segments AS (
                SELECT segment_index, shape, ST_Length(shape) AS length_meters
                FROM shapes
            ), nearest AS (
                SELECT DISTINCT ON (station.id)
                       segments.segment_index, station.id, station.effective_price, station.location,
                       station.name, station.identity, station.opis_id,
                       station.geocoding_attribution, station.geocoding_source,
                       ST_Distance(station.location, segments.shape) AS detour_meters
                FROM segments
                JOIN {table} AS station ON ST_DWithin(station.location, segments.shape, %s)
                WHERE station.geocoding_status = %s
                  AND station.effective_price IS NOT NULL
                  AND station.location IS NOT NULL
                ORDER BY station.id, detour_meters, segments.segment_index
            )
            SELECT segments.segment_index, segments.length_meters,
                   CASE WHEN nearest.id IS NOT NULL AND segments.length_meters > 0
                        THEN ST_LineLocatePoint(segments.shape, nearest.location)
                        ELSE 0 END AS route_fraction,
                   nearest.detour_meters, nearest.id, nearest.effective_price,
                   ST_Y(nearest.location::geometry), ST_X(nearest.location::geometry),
                   nearest.name, nearest.identity, nearest.opis_id,
                   nearest.geocoding_attribution, nearest.geocoding_source
            FROM segments
            LEFT JOIN nearest USING (segment_index)
            """,
            [lines, settings.STATION_SEARCH_RADIUS_METERS, FuelStation.GeocodingStatus.VERIFIED],
        )
        rows = cursor.fetchall()

    # Include every segment's length, even when there is no station near it.
    lengths = [0.0] * len(distances)
    for index, length, *_ in rows:
        lengths[index] = length

    weights = segment_weights(distances, lengths, route_miles)
    segment_starts = list(accumulate(weights, initial=0.0))
    total_weight = segment_starts[-1]
    if not total_weight:
        return []

    candidates = []
    meters_per_mile = float(MILE)
    for index, _, fraction, detour_meters, station_id, price, *fields, attribution, source in rows:
        if station_id is None:
            continue
        position = segment_starts[index] + weights[index] * fraction
        mile_marker = min(route_miles, position / total_weight * route_miles)
        candidates.append(StationCandidate(
            station_id, price, mile_marker, detour_meters / meters_per_mile, *fields, attribution,
        ))
    return sorted(candidates, key=lambda station: (station.route_miles, station.station_id))
