import csv

import pytest

from apps.stations.constants import CSV_HEADERS
from apps.stations.models import FuelStation

SAMPLE_ROW = (7, "WOODSHED OF BIG CABIN", "I-44, EXIT 283 & US-69", "Big Cabin", "OK", 12, "3.12345678")


@pytest.fixture
def csv_file(tmp_path):
    def write(*rows, headers=CSV_HEADERS, filename="prices.csv"):
        path = tmp_path / filename
        with path.open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            writer.writerow(headers)
            writer.writerows(rows)
        return path

    return write


@pytest.fixture
def station_factory():
    def create(opis_id=7, **overrides):
        values = {
            "identity": str(opis_id), "opis_id": opis_id, "name": SAMPLE_ROW[1],
            "address": SAMPLE_ROW[2], "city": SAMPLE_ROW[3], "state": SAMPLE_ROW[4],
            "effective_price": SAMPLE_ROW[6],
        }
        return FuelStation.objects.create(**(values | overrides))

    return create
