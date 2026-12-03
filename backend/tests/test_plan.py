import pytest

from buycycle.core.rebalance.plan import PlanError, build_plan
from buycycle.core.rebalance.targets import parse_targets_csv


def test_all_short_buys_toward_targets() -> None:
    plan = build_plan(
        {"A00000": 5000, "B00000": 5000}, {}, {"A00000": 10_000, "B00000": 10_000}, 100_000
    )

    assert plan.quantities() == {"A00000": 5, "B00000": 5}
    assert (plan.total_cost, plan.leftover) == (100_000, 0)
    assert [item.expected_bp for item in plan.items] == [5000, 5000]


def test_overweight_stock_is_skipped() -> None:
    plan = build_plan(
        {"A00000": 5000, "B00000": 5000},
        {"A00000": 300_000},
        {"A00000": 10_000, "B00000": 10_000},
        100_000,
    )

    assert plan.quantities() == {"B00000": 10}


def test_no_buy_when_shortfall_below_half_price() -> None:
    plan = build_plan(
        {"A00000": 5000, "B00000": 5000},
        {"A00000": 51_000, "B00000": 45_000},
        {"A00000": 10_000, "B00000": 10_000},
        4_000,
    )

    assert plan.quantities() == {}
    assert plan.leftover == 4_000


def test_stops_when_cash_runs_out() -> None:
    plan = build_plan({"A00000": 10_000}, {}, {"A00000": 30_000}, 100_000)

    assert plan.quantities() == {"A00000": 3}
    assert plan.leftover == 10_000


def test_tie_breaks_by_stock_code() -> None:
    plan = build_plan(
        {"B00000": 5000, "A00000": 5000}, {}, {"A00000": 20_000, "B00000": 20_000}, 30_000
    )

    assert plan.quantities() == {"A00000": 1}


def test_expensive_share_above_target_is_not_bought() -> None:
    plan = build_plan(
        {"A00000": 1000, "B00000": 9000},
        {},
        {"A00000": 50_000, "B00000": 1_000},
        100_000,
    )

    assert plan.quantities()["B00000"] == 90
    assert "A00000" not in plan.quantities()


def test_stock_without_price_is_excluded() -> None:
    plan = build_plan({"A00000": 5000, "B00000": 5000}, {}, {"A00000": 10_000}, 100_000)

    assert plan.quantities() == {"A00000": 5}
    assert plan.items[1].excluded
    assert plan.leftover == 50_000


@pytest.mark.parametrize("targets", [{"A00000": 6000, "B00000": 3000}, {}])
def test_weights_must_sum_to_100_percent(targets: dict[str, int]) -> None:
    with pytest.raises(PlanError):
        build_plan(targets, {}, {}, 100_000)


def test_parse_targets_csv_with_header_and_bom() -> None:
    text = "﻿종목코드,비중\n069500,6000\n360750, 4000\n"

    assert parse_targets_csv(text) == {"069500": 6000, "360750": 4000}


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("069500,6000\n", "100%"),
        ("069500,60.5\n360750,4000\n", "정수"),
        ("69500,10000\n", "6자리"),
        ("069500,5000\n069500,5000\n", "중복"),
    ],
)
def test_parse_targets_csv_errors(text: str, message: str) -> None:
    with pytest.raises(PlanError, match=message):
        parse_targets_csv(text)
