from collections.abc import Mapping
from dataclasses import dataclass

from buycycle.core.rebalance.plan import WEIGHT_SCALE, PlanError


@dataclass(frozen=True)
class Position:
    quantity: int
    price: int
    sellable: int


def plan_sells(
    targets: Mapping[str, int],
    positions: Mapping[str, Position],
    cash: int,
    *,
    sell_all: bool,
) -> dict[str, int]:
    if any(p.price <= 0 for p in positions.values() if p.quantity > 0):
        raise PlanError("주당 가격은 0보다 커야 합니다")
    total = sum(p.quantity * p.price for p in positions.values()) + cash
    sells: dict[str, int] = {}
    for code, position in sorted(positions.items()):
        if position.quantity <= 0:
            continue
        if sell_all:
            quantity = position.quantity
        else:
            target_value = total * targets.get(code, 0) // WEIGHT_SCALE
            excess = position.quantity * position.price - target_value
            quantity = max(excess, 0) // position.price
        quantity = min(quantity, position.sellable)
        if quantity > 0:
            sells[code] = quantity
    return sells
