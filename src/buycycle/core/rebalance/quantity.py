from collections.abc import Mapping, Set
from dataclasses import dataclass
from enum import StrEnum

WEIGHT_SCALE = 10_000
CASH_USE_PERCENT = 99


class RebalanceMode(StrEnum):
    BUY = "buy"
    SELL = "sell"
    BOTH = "both"


@dataclass(frozen=True)
class Position:
    quantity: int
    price: int
    sellable: int


@dataclass(frozen=True)
class Rebalance:
    sells: dict[str, int]
    buys: dict[str, int]


def shares_for_amount(amount: int, price: int) -> int:
    if amount < 0:
        raise ValueError("amount must not be negative")
    if price <= 0:
        raise ValueError("price must be positive")
    return amount // price


def sell_all(positions: Mapping[str, Position]) -> dict[str, int]:
    return {code: p.sellable for code, p in sorted(positions.items()) if p.sellable > 0}


def rebalance(
    mode: RebalanceMode,
    targets: Mapping[str, int],
    positions: Mapping[str, Position],
    amount: int | None,
) -> Rebalance:
    _validate(targets, positions)
    held_value = sum(p.quantity * p.price for p in positions.values())
    if mode is RebalanceMode.BUY:
        if amount is None or amount <= 0:
            raise ValueError("매수 금액은 0보다 커야 합니다")
        targeted = {code: positions[code] for code in targets}
        total = sum(p.quantity * p.price for p in targeted.values()) + amount
        return Rebalance({}, _greedy_buys(targets, targeted, total, amount, set()))
    if mode is RebalanceMode.SELL:
        if amount is None:
            return Rebalance(_excess_sells(targets, positions, held_value), {})
        if amount <= 0:
            raise ValueError("매도 금액은 0보다 커야 합니다")
        if amount > held_value:
            raise ValueError(f"매도 금액이 보유 평가액 {held_value:,}원보다 큽니다")
        return Rebalance(_sell_until(targets, positions, held_value - amount, {}, amount), {})
    total = held_value + (amount or 0)
    if total < 0:
        raise ValueError(f"인출 금액이 보유 평가액 {held_value:,}원보다 큽니다")
    sells = _excess_sells(targets, positions, total)
    sells = _sell_until(targets, positions, total, sells, max(-(amount or 0), 0))
    after = {
        code: Position(p.quantity - sells.get(code, 0), p.price, p.sellable - sells.get(code, 0))
        for code, p in positions.items()
    }
    cash = sum(positions[code].price * qty for code, qty in sells.items()) + (amount or 0)
    return Rebalance(sells, buys_after_sells(targets, after, cash, set(sells)))


def buys_after_sells(
    targets: Mapping[str, int], positions: Mapping[str, Position], cash: int, sold: Set[str]
) -> dict[str, int]:
    _validate(targets, positions)
    total = sum(p.quantity * p.price for p in positions.values()) + cash
    budget = max(cash, 0) * CASH_USE_PERCENT // 100
    return _greedy_buys(targets, positions, total, budget, sold)


def _validate(targets: Mapping[str, int], positions: Mapping[str, Position]) -> None:
    if sum(targets.values()) != WEIGHT_SCALE:
        raise ValueError(f"목표 비중의 합은 {WEIGHT_SCALE}이어야 합니다")
    missing = targets.keys() - positions.keys()
    if missing:
        raise ValueError(f"목표 종목의 현재가가 없습니다: {', '.join(sorted(missing))}")
    if any(p.price <= 0 for code, p in positions.items() if code in targets or p.quantity > 0):
        raise ValueError("주당 가격은 0보다 커야 합니다")


def _excess(targets: Mapping[str, int], code: str, value: int, total: int) -> int:
    return value * WEIGHT_SCALE - total * targets.get(code, 0)


def _excess_sells(
    targets: Mapping[str, int], positions: Mapping[str, Position], total: int
) -> dict[str, int]:
    sells: dict[str, int] = {}
    for code, p in sorted(positions.items()):
        excess = _excess(targets, code, p.quantity * p.price, total)
        quantity = min(max(excess, 0) // (p.price * WEIGHT_SCALE), p.sellable) if p.price else 0
        if quantity > 0:
            sells[code] = quantity
    return sells


def _sell_until(
    targets: Mapping[str, int],
    positions: Mapping[str, Position],
    total: int,
    sells: dict[str, int],
    need: int,
) -> dict[str, int]:
    sells = dict(sells)

    def proceeds() -> int:
        return sum(positions[code].price * qty for code, qty in sells.items())

    while proceeds() * CASH_USE_PERCENT < need * 100:
        sellable = [code for code, p in positions.items() if p.sellable > sells.get(code, 0)]
        if not sellable:
            raise ValueError(f"매도가능수량으로는 {need:,}원을 만들 수 없습니다")
        code = max(
            sorted(sellable),
            key=lambda c: _excess(
                targets, c, (positions[c].quantity - sells.get(c, 0)) * positions[c].price, total
            ),
        )
        sells[code] = sells.get(code, 0) + 1
    return sells


def _greedy_buys(
    targets: Mapping[str, int],
    positions: Mapping[str, Position],
    total: int,
    budget: int,
    excluded: Set[str],
) -> dict[str, int]:
    values = {code: positions[code].quantity * positions[code].price for code in targets}
    buys: dict[str, int] = {}
    while True:
        best, best_gain = None, 0
        for code in sorted(targets.keys() - excluded):
            price = positions[code].price
            if price > budget:
                continue
            gain = price * (-2 * _excess(targets, code, values[code], total) - price * WEIGHT_SCALE)
            if gain > best_gain:
                best, best_gain = code, gain
        if best is None:
            return buys
        buys[best] = buys.get(best, 0) + 1
        values[best] += positions[best].price
        budget -= positions[best].price
