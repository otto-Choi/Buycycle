from datetime import date
from pathlib import Path

import pytest

from buycycle.core.calendar import CalendarError, KrxCalendar, load_extra_closed_days


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(2026, 12, 3), True),
        (date(2026, 12, 5), False),
        (date(2026, 12, 25), False),
        (date(2026, 12, 31), False),
        (date(2027, 2, 8), False),
    ],
)
def test_krx_trading_days(day: date, expected: bool) -> None:
    assert KrxCalendar().is_trading_day(day) is expected


def test_extra_closed_days_are_respected() -> None:
    assert not KrxCalendar([date(2026, 12, 3)]).is_trading_day(date(2026, 12, 3))


def test_first_and_next_trading_day() -> None:
    calendar = KrxCalendar()

    assert calendar.first_trading_day(2027, 1) == date(2027, 1, 4)
    assert calendar.next_trading_day(date(2026, 12, 24)) == date(2026, 12, 28)


def test_load_extra_closed_days(tmp_path: Path) -> None:
    path = tmp_path / "market-holidays.txt"
    path.write_text("# 임시공휴일\n2027-03-03\n\n2027-04-01  # 메모\n", encoding="utf-8")

    assert load_extra_closed_days(path) == [date(2027, 3, 3), date(2027, 4, 1)]
    assert load_extra_closed_days(tmp_path / "missing.txt") == []


def test_bad_extra_closed_day_line(tmp_path: Path) -> None:
    path = tmp_path / "market-holidays.txt"
    path.write_text("2027/03/03\n", encoding="utf-8")

    with pytest.raises(CalendarError, match="1번째 줄"):
        load_extra_closed_days(path)
