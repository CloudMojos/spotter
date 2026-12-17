import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from math import isfinite
from time import monotonic, sleep

import httpx

from integrations.exceptions import IntegrationError, RequestBudgetExhausted

ATTRIBUTION_URL = "https://docs.aws.amazon.com/location/latest/developerguide/data-attribution.html"
ATTRIBUTION = "Amazon Location Service"
SOURCE = "amazon_location"
QUERY_LIMIT = 200
RETRY_WINDOW_SECONDS = 600
MAX_RETRY_DELAY = 30


class SearchTextDenied(IntegrationError):
    pass


class _LocationURLFilter(logging.Filter):
    def filter(self, record):
        message = record.getMessage().lower()
        return ".geo." not in message or "key=" not in message


def location_endpoint(service, region, path):
    logger = logging.getLogger("httpx")
    if not any(isinstance(item, _LocationURLFilter) for item in logger.filters):
        logger.addFilter(_LocationURLFilter())
    return f"https://{service}.geo.{region}.amazonaws.com/v2/{path}"


@dataclass(frozen=True)
class GeocodingResult:
    longitude: float
    latitude: float
    country_code: str
    state_code: str
    city: str
    name: str
    street: str
    house_number: str
    result_type: str
    confidence: float | None = None
    confidence_state: float | None = None
    confidence_city: float | None = None
    address_label: str = ""
    estimated: bool = False
    corrected: bool = False
    categories: tuple[str, ...] = ()


def score(value):
    if type(value) in (float, int) and 0 <= value <= 1 and isfinite(value):
        return value
    return None


def result_text(value):
    return value.strip() if isinstance(value, str) else ""


def parse_results(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("ResultItems"), list):
        raise IntegrationError("Invalid Amazon Location geocode response")
    candidates = []
    for item in payload["ResultItems"]:
        try:
            longitude, latitude = item["Position"]
            if (type(longitude) not in (int, float) or type(latitude) not in (int, float)
                    or not (-180 <= longitude <= 180 and -90 <= latitude <= 90)):
                continue
            address = item.get("Address") or {}
            country = address.get("Country") or {}
            region = address.get("Region") or {}
            scores = item.get("MatchScores") or {}
            scores_by_component = scores.get("Components") or {}
            components = scores_by_component.get("Address") or {}
            candidates.append(GeocodingResult(
                longitude=longitude,
                latitude=latitude,
                country_code=result_text(country.get("Code2") or country.get("Code3")).upper(),
                state_code=result_text(region.get("Code")).upper(),
                city=result_text(address.get("Locality")),
                name=result_text(item.get("Title")),
                street=result_text(address.get("Street")),
                house_number=result_text(address.get("AddressNumber")),
                result_type=result_text(item["PlaceType"]),
                confidence=score(scores.get("Overall")),
                confidence_state=score(components.get("Region")),
                confidence_city=score(components.get("Locality")),
                address_label=result_text(address.get("Label")),
                estimated=item.get("EstimatedPointAddress") is True,
                corrected=item.get("AddressNumberCorrected") is True,
                categories=tuple(result_text(c.get("Id")) for c in item.get("Categories") or [] if isinstance(c, dict)),
            ))
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
    return tuple(candidates)


def geocode_payload(query, intended_use, *, max_results=20):
    return {"QueryText": query, "IntendedUse": intended_use, "MaxResults": max_results,
            "Language": "en", "Filter": {"IncludeCountries": ["USA"]}}


def retry_delay(response, attempt):
    header = response.headers.get("Retry-After") if response is not None else None
    if header:
        if header.isdigit():
            return int(header)
        try:
            return max(0, (parsedate_to_datetime(header) - datetime.now(UTC)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            pass
    return min(2**attempt, MAX_RETRY_DELAY)


class AmazonGeocoder:
    def __init__(self, api_key, *, region, timeout=10, max_requests=2500):
        if not api_key.strip():
            raise IntegrationError("Configure AWS_LOCATION_SERVER_KEY before geocoding")
        self.api_key = api_key.strip()
        self.endpoint = location_endpoint("places", region, "geocode")
        self.search_endpoint = location_endpoint("places", region, "search-text")
        self.search_text_available = True
        self._client = httpx.Client(timeout=timeout)
        self._max_requests = max_requests
        self._next_request = 0
        self.requests_made = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._client.close()

    def search(self, query):
        return parse_results(self._request(geocode_payload(query, "Storage")))

    def search_station_name(self, query):
        payload = geocode_payload(query, "Storage")
        payload["Filter"]["IncludePlaceTypes"] = ["PointOfInterest"]
        return parse_results(self._request(payload))

    def search_businesses(self, query, bias_position, *, alternate_query=None):
        if self.search_text_available:
            payload = geocode_payload(query, "Storage")
            payload["BiasPosition"] = bias_position
            try:
                return parse_results(self._request(payload, endpoint=self.search_endpoint))
            except SearchTextDenied as exc:
                self.search_text_available = False
                logging.getLogger(__name__).warning("%s Continuing with Geocode for this batch.", exc)
        return self.search_station_name(alternate_query) if alternate_query else ()

    def _request(self, payload, *, endpoint=None):
        deadline = monotonic() + RETRY_WINDOW_SECONDS
        attempt = 0
        last_error = None
        while True:
            now = monotonic()
            if last_error is not None and now >= deadline:
                raise last_error
            if self.requests_made >= self._max_requests:
                if last_error is not None:
                    raise RequestBudgetExhausted("Request budget exhausted during retry")
                raise RequestBudgetExhausted("Request budget exhausted")
            wait = self._next_request - now
            if wait > 0:
                sleep(wait)
            if last_error is not None and monotonic() >= deadline:
                raise last_error
            self._next_request = monotonic() + 1.0
            self.requests_made += 1
            response = None
            try:
                response = self._client.post(endpoint or self.endpoint, params={"key": self.api_key}, json=payload)
            except httpx.TransportError:
                error = IntegrationError("Amazon Location request timed out or the connection failed")
            else:
                status = response.status_code
                if status == 200:
                    try:
                        return response.json()
                    except ValueError:
                        raise IntegrationError("Invalid Amazon Location JSON response") from None
                if status == 429:
                    error = IntegrationError("Amazon Location is rate limiting requests")
                elif 500 <= status < 600:
                    error = IntegrationError(f"Amazon Location server error (HTTP {status})")
                elif status == 403 and endpoint == self.search_endpoint:
                    raise SearchTextDenied("Amazon Location denied SearchText. Enable Places → SearchText on AWS_LOCATION_SERVER_KEY.")
                else:
                    raise IntegrationError(f"Amazon Location rejected the request (HTTP {status})")
            delay = retry_delay(response, attempt)
            if delay > deadline - monotonic():
                raise error
            if self.requests_made >= self._max_requests:
                raise RequestBudgetExhausted("Request budget exhausted during retry")
            last_error = error
            sleep(delay)
            attempt += 1
