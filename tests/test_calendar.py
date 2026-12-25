from datetime import date, datetime, time
from pathlib import Path

import pytest

from buycycle.core.calendar import is_trading_day, load_extra_closed, next_trading_day
from buycycle.services.trading_hours import KST, is_order_window, market_open


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(2026, 12, 4), True),
        (date(2026, 12, 5), False),
        (date(2026, 12, 25), False),
        (date(2026, 12, 31), False),
        (date(2027, 1, 1), False),
    ],
)
def test_krx_calendar_closes_weekends_and_holidays(day: date, expected: bool) -> None:
    assert is_trading_day(day) is expected


def test_extra_closed_days_are_added(tmp_path: Path) -> None:
    path = tmp_path / "market-holidays.txt"
    path.write_text("# 임시 휴장\n2026-12-07  # 예시\n\n", encoding="utf-8")

    extra = load_extra_closed(path)

    assert extra == {date(2026, 12, 7)}
    assert next_trading_day(date(2026, 12, 4), extra) == date(2026, 12, 8)


def test_unreadable_extra_day_is_reported(tmp_path: Path) -> None:
    path = tmp_path / "market-holidays.txt"
    path.write_text("2026-13-01\n", encoding="utf-8")

    with pytest.raises(ValueError, match="1번째 줄"):
        load_extra_closed(path)


def test_holiday_is_outside_the_order_window() -> None:
    assert is_order_window(datetime(2026, 12, 4, 10, 0, tzinfo=KST))
    assert not is_order_window(datetime(2026, 12, 25, 10, 0, tzinfo=KST))


def test_first_trading_day_of_the_year_opens_an_hour_late() -> None:
    assert market_open(date(2027, 1, 4)) == time(10, 0)
    assert not is_order_window(datetime(2027, 1, 4, 10, 29, tzinfo=KST))
    assert is_order_window(datetime(2027, 1, 4, 10, 30, tzinfo=KST))

    assert market_open(date(2027, 1, 5)) == time(9, 0)
    assert is_order_window(datetime(2027, 1, 5, 9, 30, tzinfo=KST))
