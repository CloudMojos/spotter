from django.conf import settings
from django.contrib.gis.measure import D
from django.db.models import Avg, Count, Max, Min, Q

from apps.stations.models import FuelPrice, FuelStation

STATUS = FuelStation.GeocodingStatus


def get_pending_stations():
    return FuelStation.objects.filter(geocoding_status=STATUS.PENDING)


def get_verified_stations():
    return FuelStation.objects.filter(geocoding_status=STATUS.VERIFIED, location__isnull=False)


def get_stations_by_state(state):
    return FuelStation.objects.filter(state=state.strip().upper())


def get_stations_near_route(route_geometry, radius_meters=None):
    radius = settings.STATION_SEARCH_RADIUS_METERS if radius_meters is None else radius_meters
    return get_verified_stations().filter(
        effective_price__isnull=False,
        location__dwithin=(route_geometry, D(m=radius)),
    ).only("opis_id", "name", "location", "effective_price")


def get_geocoding_stats():
    statuses = {status.lower(): Count("pk", filter=Q(geocoding_status=status)) for status in STATUS}
    stations = FuelStation.objects.all()
    active = stations.filter(effective_price__isnull=False)
    return {
        "total_stations": stations.count(),
        "total_observations": FuelPrice.objects.count(),
        **active.aggregate(
            **statuses,
            active_stations=Count("pk"),
            min_price=Min("effective_price"),
            max_price=Max("effective_price"),
            average_price=Avg("effective_price"),
        ),
        "by_state": active.values("state").annotate(total=Count("pk"), **statuses).order_by("state"),
    }
