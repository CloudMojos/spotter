from bisect import bisect_left
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from itertools import pairwise

MILE = Decimal("1609.344")
ZERO = Decimal(0)


@dataclass(frozen=True)
class Vehicle:
    mpg: Decimal
    capacity: Decimal
    starting: Decimal
    safety_buffer_miles: Decimal = Decimal(10)

    @property
    def maximum_range(self):
        return self.capacity * self.mpg

    @property
    def full_range(self):
        return self.maximum_range - self.safety_buffer_miles

    @property
    def starting_range(self):
        return self.starting * self.mpg - self.safety_buffer_miles


@dataclass(frozen=True)
class Node:
    name: str
    xy: tuple
    route_miles: Decimal = ZERO

    detour_miles = ZERO
    price_per_gallon = ZERO

    def location(self):
        return {"name": self.name, "latitude": self.xy[1], "longitude": self.xy[0]}


class CoverageGap(Exception):
    def __init__(self, node, available):
        self.gap = {**node.location(), "route_mile": node.route_miles,
                    "available_range_miles": max(ZERO, available)}
        super().__init__(f"No reachable priced station or destination after {node.name} "
                         f"near route mile {node.route_miles:.1f}.")


@dataclass(frozen=True)
class Label:
    # Cost is scaled by MPG, common to all paths in a trip.
    cost: Decimal
    distance: Decimal
    purchases: tuple

    @property
    def rank(self):
        return self.cost, len(self.purchases), self.distance


def estimate_distance(origin, destination):
    return (
        Decimal(str(destination.route_miles))
        - Decimal(str(origin.route_miles))
        + Decimal(str(origin.detour_miles))
        + Decimal(str(destination.detour_miles))
    )


def reachable_legs(nodes, start, available):
    origin = nodes[start]
    position = Decimal(str(origin.route_miles))
    limit = max(ZERO, available)
    for j in range(start + 1, len(nodes)):
        destination = nodes[j]
        progress = Decimal(str(destination.route_miles)) - position
        if progress > limit:
            break
        if progress == 0 and start and j < len(nodes) - 1:
            continue
        leg = estimate_distance(origin, destination)
        if leg == 0 or leg <= available:
            yield j, leg


def cheapest_path(nodes, vehicle):
    end = len(nodes) - 1
    labels = [{} for _ in nodes]
    labels[0][vehicle.starting_range] = Label(ZERO, ZERO, ())
    furthest = 0
    for i in range(end):
        states = labels[i]
        if not states:
            continue
        # For any departure level, choose among arrivals below it. The
        # departure cost term is common, so keep the best prefix in fuel order.
        balances = sorted(states)
        best_arrivals = []
        price = nodes[i].price_per_gallon
        best_rank = None
        for balance in balances:
            label = states[balance]
            rank = (label.cost - balance * price, len(label.purchases), label.distance)
            if best_rank is None or rank < best_rank:
                best_rank, best_balance = rank, balance
            best_arrivals.append(best_balance)

        available = vehicle.full_range if i else vehicle.starting_range
        for j, leg in reachable_legs(nodes, i, available):
            if i:
                # Consecutive purchases either leave full for a dearer stop
                # or buy just enough to reach an equally priced or cheaper one.
                departure = available if price < nodes[j].price_per_gallon else leg
                if departure > available:
                    continue
                index = bisect_left(balances, departure)
                if index == 0:
                    continue
                remaining = best_arrivals[index - 1]
            else:
                departure = remaining = vehicle.starting_range

            label = states[remaining]
            bought = departure - remaining
            # Completed plans compete in one slot regardless of remaining fuel.
            arrival = ZERO if j == end else departure - leg
            purchases = (*label.purchases, (i, bought)) if i else label.purchases
            new = Label(label.cost + bought * price, label.distance + leg, purchases)
            old = labels[j].get(arrival)
            if old is None or new.rank < old.rank:
                labels[j][arrival] = new
            furthest = max(furthest, j)
        states.clear()

    if not labels[end]:
        raise CoverageGap(nodes[furthest], vehicle.full_range if furthest else vehicle.starting_range)
    return labels[end][ZERO]


def fuel_plan(nodes, winner, vehicle):
    remaining = vehicle.starting * vehicle.mpg
    purchased = ZERO
    stops = []
    path = [(0, ZERO), *winner.purchases, (len(nodes) - 1, ZERO)]
    for (i, _), (j, buy) in pairwise(path):
        node = nodes[j]
        leg = estimate_distance(nodes[i], node)
        remaining -= leg
        if buy:
            stops.append({
                **node.location(), "station_identity": node.identity, "opis_id": node.opis_id,
                "price_per_gallon": str(node.price_per_gallon), "incoming_leg_miles": leg,
                "arrival_fuel_gallons": remaining / vehicle.mpg,
                "gallons_to_buy": buy / vehicle.mpg,
                "purchase_cost_usd": money(buy * node.price_per_gallon / vehicle.mpg),
                "attribution": node.attribution,
            })
            remaining += buy
            purchased += buy
    return {
        "road_miles": winner.distance, "maximum_range_miles": vehicle.maximum_range,
        "effective_planning_range_miles": max(ZERO, vehicle.full_range),
        "gallons_consumed": winner.distance / vehicle.mpg,
        "gallons_purchased": purchased / vehicle.mpg,
        "fuel_remaining_gallons": remaining / vehicle.mpg,
        "total_cost_usd": money(winner.cost / vehicle.mpg), "stops": stops,
    }


def money(amount):
    return str(amount.quantize(Decimal(".01"), rounding=ROUND_HALF_UP))
