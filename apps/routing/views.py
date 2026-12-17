from decimal import Decimal
from math import isfinite

from django.conf import settings
from django.db import OperationalError
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes, renderer_classes
from rest_framework.exceptions import ParseError, UnsupportedMediaType
from rest_framework.parsers import JSONParser
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from integrations.amazon_location import ATTRIBUTION_URL, QUERY_LIMIT

from .fuel import CoverageGap, Vehicle
from .planner import optimize
from .providers import InvalidEndpoint, ProviderError


class EndpointField(serializers.Field):
    def to_internal_value(self, value):
        if isinstance(value, str):
            value = value.strip()
            if len(value) > QUERY_LIMIT:
                raise serializers.ValidationError(f"Enter an address of {QUERY_LIMIT} characters or fewer.")
            if value:
                return value
        if isinstance(value, dict) and "latitude" in value and "longitude" in value:
            value = (value["latitude"], value["longitude"])
        if isinstance(value, (tuple, list)) and len(value) == 2:
            try:
                if any(isinstance(v, bool) for v in value):
                    raise ValueError
                lat, lon = map(float, value)
                if isfinite(lat) and isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180:
                    return lat, lon
            except (TypeError, ValueError, OverflowError):
                pass
        raise serializers.ValidationError("Enter a US address or a valid [latitude, longitude] pair.")


class TripRequest(serializers.Serializer):
    origin = EndpointField()
    destination = EndpointField()
    mpg = serializers.DecimalField(max_digits=30, decimal_places=None, default=Decimal(10))
    tank_capacity_gallons = serializers.DecimalField(max_digits=30, decimal_places=None, default=Decimal(50))
    starting_fuel_gallons = serializers.DecimalField(max_digits=30, decimal_places=None, required=False)

    def validate(self, data):
        capacity = data["tank_capacity_gallons"]
        starting = data.setdefault("starting_fuel_gallons", capacity)
        errors = {}
        if data["mpg"] <= 0:
            errors["mpg"] = "Fuel economy must be positive."
        if capacity <= 0:
            errors["tank_capacity_gallons"] = "Tank capacity must be positive."
        if not 0 <= starting <= capacity:
            errors["starting_fuel_gallons"] = "Starting fuel must be between zero and tank capacity."
        if errors:
            raise serializers.ValidationError(errors)
        return data


@require_GET
def planner(request):
    response = render(request, "routing/planner.html", {
        "map_config": {"key": settings.AWS_LOCATION_BROWSER_KEY, "region": settings.AWS_LOCATION_REGION},
        "attribution_url": ATTRIBUTION_URL,
        "endpoint_maxlength": QUERY_LIMIT,
    })
    response["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


@never_cache
@api_view(["POST"])
@parser_classes([JSONParser])
@renderer_classes([JSONRenderer])
def optimize_trip(request):
    try:
        payload = request.data
    except (ParseError, UnsupportedMediaType):
        return Response({"code": "invalid_input", "detail": "Enter a valid JSON object."}, status=400)
    
    serializer = TripRequest(data=payload)
    if not serializer.is_valid():
        return Response({"code": "invalid_input", "errors": serializer.errors}, status=400)
    
    values = serializer.validated_data
    vehicle = Vehicle(
        values["mpg"], values["tank_capacity_gallons"], values["starting_fuel_gallons"],
        settings.ROUTING_SAFETY_BUFFER_MILES,
    )
    try:
        return Response(optimize(values["origin"], values["destination"], vehicle))
    except InvalidEndpoint as exc:
        return Response({"code": "invalid_input", "detail": str(exc)}, status=400)
    except CoverageGap as exc:
        return Response({"code": "coverage_gap", "detail": str(exc), "gap": exc.gap}, status=422)
    except OperationalError:
        return Response({"code": "station_data_unavailable",
                         "detail": "The active station prices are temporarily unavailable."}, status=503)
    except ProviderError as exc:
        return Response({"code": "provider_error", "detail": str(exc)}, status=503)
