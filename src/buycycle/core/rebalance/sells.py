from collections.abc import Mapping
from dataclasses import dataclass

WEIGHT_SCALE = 10_000


@dataclass(frozen=True)
class Position:
    quantity: int
    price: int
    sellable: int


def rebalance_sells(
    targets: Mapping[str, int], positions: Mapping[str, Position], cash: int
) -> dict[str, int]:
    if sum(targets.values()) != WEIGHT_SCALE:
        raise ValueError(f"목표 비중의 합은 {WEIGHT_SCALE}이어야 합니다")
    held = {code: p for code, p in positions.items() if p.quantity > 0}
    if any(held[code].price <= 0 for code in held.keys() & targets.keys()):
        raise ValueError("목표 종목의 주당 가격은 0보다 커야 합니다")
    total = sum(p.quantity * p.price for code, p in held.items() if code in targets) + cash
    sells: dict[str, int] = {}
    for code, position in sorted(held.items()):
        if code in targets:
            excess = position.quantity * position.price * WEIGHT_SCALE - total * targets[code]
            quantity = max(excess, 0) // (position.price * WEIGHT_SCALE)
        else:
            quantity = position.quantity
        quantity = min(quantity, position.sellable)
        if quantity > 0:
            sells[code] = quantity
    return sells


def sell_all(positions: Mapping[str, Position]) -> dict[str, int]:
    return {code: p.sellable for code, p in sorted(positions.items()) if p.sellable > 0}
