from dataclasses import replace
from unittest.mock import Mock

import pytest
from django.contrib.gis.geos import Point

from apps.stations.models import FuelStation
from apps.stations.services.geocoding import geocode_stations, match_station
from integrations.amazon_location import GeocodingResult, parse_results
from integrations.exceptions import RequestBudgetExhausted

STATUS = FuelStation.GeocodingStatus
CANDIDATE = GeocodingResult(
    longitude=-95.22, latitude=36.54, country_code="US", state_code="OK",
    city="Big Cabin", name="Woodshed of Big Cabin", street="US 69", house_number="",
    result_type="PointOfInterest", confidence=0.71,
    confidence_city=0.21,
)


def test_selects_the_highest_overall_score():
    station = FuelStation(
        name="WOODSHED OF BIG CABIN", city="Big Cabin", state="OK", address="I-44, EXIT 283 & US-69",
    )
    first = replace(CANDIDATE, result_type="Locality", confidence=0.50)
    matched, = parse_results({"ResultItems": [{
        "PlaceType": "PointOfInterest",
        "Title": "Woodshed Truck Stop Big Cabin Ok",
        "Address": {"Country": {"Code2": "US"}, "Region": {"Code": "OK"}, "Locality": "Big Cabin",
                    "Street": "S Highway 69", "AddressNumber": "31209"},
        "Position": [-95.22145, 36.56599],
        "Categories": [{"Id": "truck_stop-plaza"}],
        "MatchScores": {"Overall": 0.71, "Components": {"Title": 1}},
        "ParsedQuery": {"Title": [{"Value": "WOODSHED OF BIG CABIN"}]},
    }]})
    client = Mock()
    client.search.return_value = (first, matched)
    assert match_station(station, client) == (STATUS.VERIFIED, matched)
    client.search.assert_called_once_with("WOODSHED OF BIG CABIN I-44, EXIT 283 & US-69 Big Cabin OK")


@pytest.mark.parametrize("confidence", [None, 0.49, 0.50])
def test_results_without_a_passing_score_are_ambiguous(confidence):
    station = FuelStation(name="Woodshed of Big Cabin", city="Big Cabin", state="OK", address="US 69")
    client = Mock()
    client.search.return_value = (replace(CANDIDATE, confidence=confidence),)
    assert match_station(station, client) == (STATUS.AMBIGUOUS, None)


def test_equal_scores_keep_provider_order():
    station = FuelStation(name="Woodshed of Big Cabin", city="Big Cabin", state="OK", address="US 69")
    client = Mock()
    client.search.return_value = (CANDIDATE, replace(CANDIDATE, longitude=-95.1))
    assert match_station(station, client) == (STATUS.VERIFIED, CANDIDATE)


def test_station_fails_when_no_candidate_is_returned():
    station = FuelStation(name="Woodshed of Big Cabin", city="Big Cabin", state="OK", address="US 69")
    client = Mock()
    client.search.return_value = ()
    assert match_station(station, client) == (STATUS.FAILED, None)


@pytest.mark.django_db
def test_geocoding_saves_verified_result_and_component_scores(station_factory):
    station = station_factory(name=CANDIDATE.name)
    result = replace(CANDIDATE, confidence_state=0.21)
    client = Mock(requests_made=1)
    client.search.return_value = (result,)
    summary = geocode_stations(client)
    assert (summary.processed, summary.verified, summary.failed) == (1, 1, 0)
    station.refresh_from_db()
    assert station.location.coords == (result.longitude, result.latitude)
    assert station.geocoding_confidence_state == result.confidence_state
    assert station.geocoding_confidence_city == result.confidence_city


@pytest.mark.django_db
def test_backfill_resumes_and_skips_amazon_rows(station_factory):
    first = station_factory(name=CANDIDATE.name, geocoding_status=STATUS.VERIFIED,
                            location=Point(-95, 36, srid=4326), geocoding_source="amazon")
    second = station_factory(8, name="Other Truck Stop")
    verified = station_factory(
        9, geocoding_status=STATUS.VERIFIED, location=Point(-95, 36, srid=4326),
        geocoding_source="amazon_location",
    )
    client = Mock(requests_made=1)
    client.search.side_effect = [(CANDIDATE,), RequestBudgetExhausted("Request budget exhausted")]
    summary = geocode_stations(client, backfill_amazon=True)
    assert (summary.processed, summary.verified, summary.skipped, summary.pending) == (1, 1, 1, 1)
    first.refresh_from_db()
    second.refresh_from_db()
    verified.refresh_from_db()
    assert first.location.coords == (-95.22, 36.54)
    assert second.geocoding_status == STATUS.PENDING
    assert second.geocoding_attempts == verified.geocoding_attempts == 0
