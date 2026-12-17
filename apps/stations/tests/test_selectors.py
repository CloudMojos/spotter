import pytest
from django.contrib.gis.geos import LineString, Point
from django.db import IntegrityError, transaction

from apps.stations.models import FuelStation
from apps.stations.selectors import get_stations_near_route

pytestmark = pytest.mark.django_db
STATUS = FuelStation.GeocodingStatus


def test_geography_route_corridor_filters_station_readiness(station_factory, django_assert_max_num_queries):
    def verified(opis_id, latitude, **overrides):
        return station_factory(
            opis_id, geocoding_status=STATUS.VERIFIED,
            location=Point(-95.5, latitude, srid=4326), **overrides,
        )

    on_route = verified(1, 36.5)
    inside = verified(2, 36.51)
    verified(3, 36.7)
    verified(4, 36.5, effective_price=None)
    station_factory(5, geocoding_status=STATUS.AMBIGUOUS)
    station_factory(6)
    route = LineString((-95.6, 36.5), (-95.5, 36.5), (-95.4, 36.5), srid=4326)
    # GeoDjango can look up SRID metadata once before running the spatial query.
    with django_assert_max_num_queries(2):
        stations = list(get_stations_near_route(route))
        assert {station.pk for station in stations} == {on_route.pk, inside.pk}
        assert all(station.location is not None and station.effective_price > 0 for station in stations)
    assert list(get_stations_near_route(route, 100).values_list("pk", flat=True)) == [on_route.pk]


def test_verified_station_requires_coordinates(station_factory):
    with pytest.raises(IntegrityError), transaction.atomic():
        station_factory(geocoding_status=STATUS.VERIFIED)
