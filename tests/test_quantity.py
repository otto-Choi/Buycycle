import random
from fractions import Fraction

import pytest

from buycycle.core.rebalance.quantity import (
    WEIGHT_SCALE,
    Position,
    RebalanceMode,
    rebalance,
    sell_all,
    shares_for_amount,
)

TARGETS = {"069500": 6000, "360750": 4000}


def held(quantity: int, price: int = 10_000) -> Position:
    return Position(quantity, price, quantity)


@pytest.mark.parametrize(
    ("amount", "price", "expected"),
    [(100_000, 10_000, 10), (99_999, 10_000, 9), (9_999, 10_000, 0), (0, 10_000, 0)],
)
def test_shares_for_amount_rounds_down(amount: int, price: int, expected: int) -> None:
    assert shares_for_amount(amount, price) == expected


def test_shares_for_amount_rejects_non_positive_price() -> None:
    with pytest.raises(ValueError):
        shares_for_amount(10_000, 0)


def test_sell_all_uses_sellable_quantity() -> None:
    positions = {"069500": Position(10, 1, 7), "360750": Position(3, 1, 0)}

    assert sell_all(positions) == {"069500": 7}


def test_buy_only_fills_the_underweight_stock_and_ignores_untargeted() -> None:
    positions = {"069500": held(80), "360750": held(20), "999999": held(50)}

    result = rebalance(RebalanceMode.BUY, TARGETS, positions, 1_000_000)

    assert result.sells == {}
    assert result.buys == {"360750": 60, "069500": 40}


def test_buy_only_buys_a_target_not_held_yet() -> None:
    positions = {"069500": held(60), "360750": held(0)}

    result = rebalance(RebalanceMode.BUY, TARGETS, positions, 300_000)

    assert result.buys == {"360750": 30}


def test_buy_only_skips_shares_short_by_less_than_half_a_share() -> None:
    positions = {"069500": held(6), "360750": held(4)}

    result = rebalance(RebalanceMode.BUY, TARGETS, positions, 8_000)

    assert result.buys == {}


def test_sell_only_without_amount_sells_excess_and_untargeted() -> None:
    positions = {"069500": held(80), "360750": held(20), "999999": held(3, 100_000)}

    result = rebalance(RebalanceMode.SELL, TARGETS, positions, None)

    assert result.sells == {"069500": 2, "999999": 3}
    assert result.buys == {}


def test_sell_only_with_amount_reaches_it_with_one_percent_margin() -> None:
    positions = {"069500": held(80), "360750": held(20)}

    result = rebalance(RebalanceMode.SELL, TARGETS, positions, 300_000)

    assert result.sells == {"069500": 31}
    assert 31 * 10_000 * 99 // 100 >= 300_000


def test_sell_only_starts_with_untargeted_holdings() -> None:
    positions = {"069500": held(60), "360750": held(40), "999999": held(10)}

    result = rebalance(RebalanceMode.SELL, TARGETS, positions, 50_000)

    assert result.sells == {"999999": 6}


def test_sell_only_refuses_amount_beyond_sellable() -> None:
    positions = {"069500": Position(80, 10_000, 1), "360750": Position(20, 10_000, 0)}

    with pytest.raises(ValueError, match="매도가능수량"):
        rebalance(RebalanceMode.SELL, TARGETS, positions, 50_000)


def test_both_sells_excess_then_buys_the_underweight() -> None:
    positions = {"069500": held(30), "360750": held(70), "999999": held(5)}

    result = rebalance(RebalanceMode.BOTH, TARGETS, positions, 0)

    assert result.sells == {"360750": 28, "999999": 5}
    assert result.buys == {"069500": 32}


def test_both_never_buys_back_a_stock_it_sells() -> None:
    targets = {"A00000": 5000, "B00000": 3000, "C00000": 2000}
    positions = {
        "A00000": held(70),
        "B00000": held(10, 20_000),
        "C00000": held(2, 50_000),
        "X00000": held(1, 50_000),
    }

    result = rebalance(RebalanceMode.BOTH, targets, positions, 0)

    assert result.sells == {"A00000": 17, "X00000": 1}
    assert not result.sells.keys() & result.buys.keys()


def test_both_with_withdrawal_sells_at_least_the_amount() -> None:
    positions = {"069500": held(60), "360750": held(40)}

    result = rebalance(RebalanceMode.BOTH, TARGETS, positions, -200_000)

    proceeds = sum(qty * 10_000 for qty in result.sells.values())
    assert proceeds * 99 // 100 >= 200_000
    assert not result.sells.keys() & result.buys.keys()


def test_sells_are_capped_by_sellable_quantity() -> None:
    positions = {"069500": Position(100, 10_000, 5), "360750": held(0)}

    result = rebalance(RebalanceMode.SELL, TARGETS, positions, None)

    assert result.sells == {"069500": 5}


@pytest.mark.parametrize(
    ("targets", "positions", "message"),
    [
        ({"069500": 5000}, {"069500": held(1)}, "10000"),
        (TARGETS, {"069500": held(1)}, "현재가가 없습니다: 360750"),
    ],
)
def test_invalid_inputs_are_refused(
    targets: dict[str, int], positions: dict[str, Position], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        rebalance(RebalanceMode.BOTH, targets, positions, 0)


REPO_TARGETS = {"360750": 4500, "278530": 3000, "411060": 1500, "453850": 1000}


def relative_error_buys(positions: dict[str, Position], budget: int) -> dict[str, int]:
    total = sum(p.quantity * p.price for p in positions.values()) + budget
    values = {code: p.quantity * p.price for code, p in positions.items()}
    buys: dict[str, int] = {}
    while True:
        gains = {}
        for code, weight in sorted(REPO_TARGETS.items()):
            price = positions[code].price
            if price <= budget:
                shortfall = total * weight - values[code] * WEIGHT_SCALE
                gains[code] = Fraction(price * (2 * shortfall - price * WEIGHT_SCALE), weight**2)
        best = max(gains, key=gains.__getitem__, default=None)
        if best is None or gains[best] <= 0:
            return buys
        buys[best] = buys.get(best, 0) + 1
        values[best] += positions[best].price
        budget -= positions[best].price


def max_weight_gap(positions: dict[str, Position], buys: dict[str, int]) -> float:
    values = {code: (p.quantity + buys.get(code, 0)) * p.price for code, p in positions.items()}
    total = sum(values.values())
    return max(abs(values[code] / total - w / WEIGHT_SCALE) for code, w in REPO_TARGETS.items())


def sampled_buys() -> list[tuple[dict[str, Position], int]]:
    rng = random.Random(20261205)
    cases = []
    for start in ("empty", "on_target", "drifted"):
        for _ in range(200):
            prices = {code: rng.randrange(10_000, 100_001, 5) for code in REPO_TARGETS}
            budget = rng.choice([500_000, 1_000_000, 1_500_000, 3_000_000, 5_000_000])
            quantities = dict.fromkeys(REPO_TARGETS, 0)
            if start != "empty":
                value = rng.choice([5_000_000, 10_000_000, 30_000_000])
                for code, weight in REPO_TARGETS.items():
                    drift = rng.uniform(0.6, 1.4) if start == "drifted" else 1
                    quantities[code] = round(value * weight / WEIGHT_SCALE * drift / prices[code])
            cases.append(({c: held(q, prices[c]) for c, q in quantities.items()}, budget))
    return cases


def test_absolute_error_leaves_smaller_weight_gaps_than_relative_error() -> None:
    gaps = [
        (
            max_weight_gap(
                positions, rebalance(RebalanceMode.BUY, REPO_TARGETS, positions, budget).buys
            ),
            max_weight_gap(positions, relative_error_buys(positions, budget)),
        )
        for positions, budget in sampled_buys()
    ]

    absolute_better = sum(absolute < relative for absolute, relative in gaps)
    relative_better = sum(relative < absolute for absolute, relative in gaps)
    assert absolute_better > relative_better
    assert sum(a for a, _ in gaps) < sum(r for _, r in gaps)
