from dataclasses import dataclass
from decimal import Decimal
from math import isfinite

import httpx

from integrations.amazon_location import (
    geocode_payload,
    location_endpoint,
    parse_results,
)
from integrations.exceptions import IntegrationError

from .fuel import Node


class ProviderError(Exception):
    pass


class NoRoad(ProviderError):
    pass


class InvalidEndpoint(Exception):
    pass


@dataclass(frozen=True)
class RouteSegment:
    coordinates: list
    distance: Decimal | None


@dataclass(frozen=True)
class Route:
    coordinates: list
    legs: list
    segments: list[RouteSegment]
    distance: Decimal


def point(x, y):
    xy = (float(x), float(y))
    if not (-180 <= xy[0] <= 180 and -90 <= xy[1] <= 90):
        raise ValueError("Invalid coordinates")
    return xy


def meters(value):
    if type(value) not in (float, int) or not isfinite(value) or value < 0:
        raise ValueError("Invalid road distance")
    return Decimal(str(value))


def step_segments(coordinates, steps):
    """Split an AWS leg at travel-step geometry offsets when the data covers it."""
    if not steps or steps[0].get("GeometryOffset") != 0:
        return []
    offsets = [step.get("GeometryOffset") for step in steps]
    if offsets[-1] is None and steps[-1].get("Type") == "Arrive":
        offsets[-1] = len(coordinates) - 1
    offsets.append(len(coordinates) - 1)
    segments = []
    for i, step in enumerate(steps):
        start, end = offsets[i : i + 2]
        if type(start) is not int or type(end) is not int or not 0 <= start <= end < len(coordinates):
            return []
        distance = step.get("Distance")
        if start == end and distance in (None, 0):
            continue
        if start == end or distance is None:
            return []
        segments.append(RouteSegment(coordinates[start : end + 1], meters(distance)))
    return segments


class Routes:
    def __init__(self, client, key, region):
        self.client = client
        self.key = key
        self.geocode_url = location_endpoint("places", region, "geocode")
        self.routes_url = location_endpoint("routes", region, "routes")
        self.geocoding_api_calls = 0
        self.routing_api_calls = 0

    def request(self, url, payload):
        try:
            response = self.client.post(url, params={"key": self.key}, json=payload)
        except httpx.TransportError:
            raise ProviderError(
                "Amazon Location was unavailable or timed out."
            ) from None
        if not response.is_success:
            raise ProviderError(
                f"Amazon Location returned HTTP {response.status_code}."
            )
        try:
            return response.json()
        except ValueError:
            raise ProviderError("Amazon Location returned invalid JSON.") from None

    def resolve(self, value):
        if not isinstance(value, str):
            lat, lon = value
            return Node(f"{lat}, {lon}", (lon, lat))
        self.geocoding_api_calls += 1
        try:
            results = parse_results(
                self.request(self.geocode_url, geocode_payload(value, "SingleUse"))
            )
        except IntegrationError as exc:
            raise ProviderError(str(exc)) from None
        for result in results:
            if result.country_code in {"US", "USA"}:
                return Node(
                    result.address_label or result.name or value,
                    (result.longitude, result.latitude),
                )
        raise InvalidEndpoint(f"No US address found for {value}.")

    def directions(self, nodes):
        origin, destination = nodes
        self.routing_api_calls += 1
        result = self.request(
            self.routes_url,
            {
                "TravelMode": "Car",
                "Traffic": {"Usage": "IgnoreTrafficData"},
                "Origin": origin.xy,
                "Destination": destination.xy,
                "MaxAlternatives": 0,
                "LegGeometryFormat": "Simple",
                "LegAdditionalFeatures": ["Summary"],
                "TravelStepType": "Default",
            },
        )
        if not result["Routes"]:
            raise NoRoad("Amazon Location could not connect the requested endpoints.")
        route = result["Routes"][0]
        if not route["Legs"]:
            raise ProviderError("Amazon Location returned no route legs.")

        coordinates, legs, segments = [], [], []
        for leg in route["Legs"]:
            details = leg[f"{leg['Type']}LegDetails"]
            if any(notice.get("Impact") == "High" for notice in details.get("Notices", [])):
                raise NoRoad("Amazon Location reported a restriction on the route.")
            line = [point(*xy) for xy in leg["Geometry"]["LineString"]]
            if len(line) < 2 or (coordinates and coordinates[-1] != line[0]):
                raise ProviderError("Amazon Location returned disconnected route geometry.")
            coordinates.extend(line[1:] if coordinates else line)
            
            steps = step_segments(line, details.get("TravelSteps"))
            step_distance = sum((segment.distance for segment in steps), Decimal(0))
            overview = details.get("Summary", {}).get("Overview", {}).get("Distance")
            distance = meters(overview) if overview is not None else None
            if distance is None and steps:
                distance = step_distance
            legs.append(distance)
            if step_distance:
                segments.extend(
                    RouteSegment(segment.coordinates, segment.distance * distance / step_distance)
                    for segment in steps
                )
            else:
                segments.append(RouteSegment(line, distance))

        total = route.get("Summary", {}).get("Distance")
        if total is None and any(leg is None for leg in legs):
            raise ProviderError("Amazon Location returned no distance for part of the route.")
        distance = meters(total) if total is not None else sum(legs)
        if distance and not any(xy != coordinates[0] for xy in coordinates):
            raise ProviderError("Amazon Location returned an empty route shape for a nonzero distance.")
        return Route(coordinates, legs, segments, distance)
