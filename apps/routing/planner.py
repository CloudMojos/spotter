from dataclasses import replace
from decimal import Decimal, localcontext

import httpx
from django.conf import settings

from .fuel import MILE, Vehicle, cheapest_path, fuel_plan
from .providers import ProviderError, Routes
from .stations import station_candidates


def itinerary(provider: Routes, origin, destination, vehicle: Vehicle):
    start, end = provider.resolve(origin), provider.resolve(destination)
    try:
        route = provider.directions([start, end])
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        raise ProviderError(
            "Amazon Location returned incomplete or invalid route data."
        ) from None
    route_miles = float(route.distance / MILE)
    end = replace(end, route_miles=Decimal(str(route_miles)))

    candidates = []
    if end.route_miles > max(0, vehicle.starting_range):
        candidates = station_candidates(route, route_miles)

    nodes = [start, *candidates, end]
    winner = cheapest_path(nodes, vehicle)

    return {
        "origin": start.location(),
        "destination": end.location(),
        "geometry": {"type": "LineString", "coordinates": route.coordinates},
        **fuel_plan(nodes, winner, vehicle),
        "metadata": {
            "distance_model": "route_projection",
            "detours_estimated": True,
            "route_verified_through_stops": False,
            "routing_api_calls": provider.routing_api_calls,
            "geocoding_api_calls": provider.geocoding_api_calls,
            "external_api_calls": provider.routing_api_calls + provider.geocoding_api_calls,
        },
    }


def optimize(origin, destination, vehicle):
    key = settings.AWS_LOCATION_SERVER_KEY.strip()
    if not key:
        raise ProviderError(
            "Configure AWS_LOCATION_SERVER_KEY before planning a route."
        )

    with localcontext(prec=80), httpx.Client(
        timeout=settings.AWS_LOCATION_TIMEOUT_SECONDS,
        transport=httpx.HTTPTransport(retries=0),
        follow_redirects=False,
    ) as client:
        provider = Routes(client, key, settings.AWS_LOCATION_REGION)
        return itinerary(provider, origin, destination, vehicle)
