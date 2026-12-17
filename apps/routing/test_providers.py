from decimal import Decimal

import httpx

from apps.routing.fuel import Node
from apps.routing.providers import Routes


def test_directions_converts_integer_distance_once():
    response = {
        "Routes": [
            {
                "Legs": [
                    {
                        "Type": "Vehicle",
                        "VehicleLegDetails": {
                            "Summary": {"Overview": {"Distance": 314885}}
                        },
                        "Geometry": {
                            "LineString": [[-96.8, 32.8], [-97.7, 30.3]]
                        },
                    }
                ]
            }
        ]
    }

    def respond(request):
        return httpx.Response(200, json=response)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        route = Routes(client, "test-key", "us-east-1").directions(
            [Node("Dallas", (-96.8, 32.8)), Node("Austin", (-97.7, 30.3))]
        )

    assert route.legs == [Decimal(314885)]
    assert route.coordinates == [(-96.8, 32.8), (-97.7, 30.3)]
