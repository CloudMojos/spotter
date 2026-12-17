from decimal import Decimal

import pytest

from apps.stations.services.pricing import resolve_effective_price


@pytest.mark.parametrize(("prices", "expected"), [
    (["3.1"], "3.10000000"),
    (["3.2", "3.1", "3.8"], "3.20000000"),
    (["3.1", "3.1", "3.8", "3.8"], "3.45000000"),
    (["3.10000000", "3.10000001"], "3.10000001"),
])
def test_median_of_distinct_decimal_prices(prices, expected):
    result = resolve_effective_price(map(Decimal, prices))
    assert result == Decimal(expected)
    assert result.as_tuple().exponent == -8
