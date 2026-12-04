import pytest

from buycycle.core.rebalance.sells import Position, rebalance_sells, sell_all

TARGETS = {"069500": 6000, "360750": 4000}


def test_sells_only_the_excess_rounded_down() -> None:
    positions = {"069500": Position(80, 10_000, 80), "360750": Position(20, 10_000, 20)}

    assert rebalance_sells(TARGETS, positions, cash=0) == {"069500": 20}


def test_cash_counts_toward_total_so_less_is_sold() -> None:
    positions = {"069500": Position(80, 10_000, 80), "360750": Position(20, 10_000, 20)}

    assert rebalance_sells(TARGETS, positions, cash=200_000) == {"069500": 8}


def test_untargeted_holding_is_sold_entirely_and_left_out_of_total() -> None:
    positions = {
        "069500": Position(60, 10_000, 60),
        "360750": Position(40, 10_000, 40),
        "999999": Position(3, 1_000_000, 3),
    }

    assert rebalance_sells(TARGETS, positions, cash=0) == {"999999": 3}


def test_sell_is_capped_by_sellable_quantity() -> None:
    positions = {"069500": Position(100, 10_000, 5), "360750": Position(0, 10_000, 0)}

    assert rebalance_sells(TARGETS, positions, cash=0) == {"069500": 5}


def test_targets_must_sum_to_ten_thousand() -> None:
    with pytest.raises(ValueError, match="10000"):
        rebalance_sells({"069500": 5000}, {}, cash=0)


def test_sell_all_uses_sellable_quantity() -> None:
    positions = {"069500": Position(10, 1, 7), "360750": Position(3, 1, 0)}

    assert sell_all(positions) == {"069500": 7}
