import pytest

from buycycle.core.rebalance.quantity import shares_for_amount


@pytest.mark.parametrize(
    ("amount", "price", "expected"),
    [(100_000, 10_000, 10), (99_999, 10_000, 9), (9_999, 10_000, 0), (0, 10_000, 0)],
)
def test_shares_for_amount_rounds_down(amount: int, price: int, expected: int) -> None:
    assert shares_for_amount(amount, price) == expected


def test_shares_for_amount_rejects_non_positive_price() -> None:
    with pytest.raises(ValueError):
        shares_for_amount(10_000, 0)
