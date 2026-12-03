from collections.abc import Mapping
from dataclasses import dataclass

WEIGHT_SCALE = 10_000


class PlanError(ValueError):
    pass


@dataclass(frozen=True)
class PlanItem:
    stock_code: str
    target_bp: int
    price: int | None
    held_value: int
    quantity: int
    cost: int
    current_bp: int
    expected_bp: int

    @property
    def excluded(self) -> bool:
        return self.price is None


@dataclass(frozen=True)
class Plan:
    items: tuple[PlanItem, ...]
    cash: int
    total_cost: int
    leftover: int

    def quantities(self) -> dict[str, int]:
        return {item.stock_code: item.quantity for item in self.items if item.quantity > 0}


def validate_targets(targets: Mapping[str, int]) -> None:
    if not targets:
        raise PlanError("목표 비중이 비어 있습니다")
    if any(weight < 0 for weight in targets.values()):
        raise PlanError("목표 비중은 0 이상이어야 합니다")
    total = sum(targets.values())
    if total != WEIGHT_SCALE:
        raise PlanError(f"목표 비중 합계가 100%가 아닙니다 (현재 {total / 100:.2f}%)")


def build_plan(
    targets: Mapping[str, int],
    holdings: Mapping[str, int],
    prices: Mapping[str, int],
    cash: int,
) -> Plan:
    validate_targets(targets)
    if cash < 0:
        raise PlanError("투입 현금은 0 이상이어야 합니다")
    if any(price <= 0 for price in prices.values()):
        raise PlanError("주당 가격은 0보다 커야 합니다")

    codes = sorted(targets)
    values = {code: holdings.get(code, 0) for code in codes}
    total = sum(values.values()) + cash
    scaled_targets = {code: total * targets[code] for code in codes}
    quantities = dict.fromkeys(codes, 0)
    remaining = cash

    while True:
        best_code: str | None = None
        best_gain = 0
        for code in codes:
            price = prices.get(code)
            if price is None or price > remaining:
                continue
            scaled_price = price * WEIGHT_SCALE
            shortfall = scaled_targets[code] - values[code] * WEIGHT_SCALE
            gain = scaled_price * (2 * shortfall - scaled_price)
            if gain > best_gain:
                best_code, best_gain = code, gain
        if best_code is None:
            break
        price = prices[best_code]
        quantities[best_code] += 1
        values[best_code] += price
        remaining -= price

    before_total = sum(holdings.get(code, 0) for code in codes)
    after_total = sum(values.values())
    items = tuple(
        PlanItem(
            stock_code=code,
            target_bp=targets[code],
            price=prices.get(code),
            held_value=holdings.get(code, 0),
            quantity=quantities[code],
            cost=quantities[code] * prices.get(code, 0),
            current_bp=_basis_points(holdings.get(code, 0), before_total),
            expected_bp=_basis_points(values[code], after_total),
        )
        for code in codes
    )
    return Plan(items=items, cash=cash, total_cost=cash - remaining, leftover=remaining)


def _basis_points(value: int, total: int) -> int:
    if total <= 0:
        return 0
    return (value * WEIGHT_SCALE + total // 2) // total
