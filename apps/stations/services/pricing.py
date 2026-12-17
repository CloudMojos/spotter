from decimal import ROUND_HALF_UP, Decimal
from statistics import median


def resolve_effective_price(prices):
    """Use the median of distinct prices because the CSV has no timestamps."""
    return median(set(prices)).quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP)
