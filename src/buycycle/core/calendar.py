from collections.abc import Set
from datetime import date, timedelta
from pathlib import Path

import holidays

MAX_LOOKAHEAD_DAYS = 31
KRX_CLOSED = holidays.financial_holidays("XKRX")


def is_trading_day(day: date, extra_closed: Set[date] = frozenset()) -> bool:
    if day.weekday() >= 5 or day in extra_closed:
        return False
    try:
        return day not in KRX_CLOSED
    except (KeyError, NotImplementedError):
        return False


def next_trading_day(day: date, extra_closed: Set[date] = frozenset()) -> date:
    for offset in range(1, MAX_LOOKAHEAD_DAYS + 1):
        candidate = day + timedelta(days=offset)
        if is_trading_day(candidate, extra_closed):
            return candidate
    raise ValueError(f"{day} 뒤 {MAX_LOOKAHEAD_DAYS}일 안에 영업일이 없습니다")


def is_first_trading_day_of_year(day: date, extra_closed: Set[date] = frozenset()) -> bool:
    return next_trading_day(date(day.year - 1, 12, 31), extra_closed) == day


def load_extra_closed(path: Path) -> frozenset[date]:
    if not path.exists():
        return frozenset()
    days = set()
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        text = line.split("#", 1)[0].strip()
        if not text:
            continue
        try:
            days.add(date.fromisoformat(text))
        except ValueError as error:
            raise ValueError(
                f"{path.name} {number}번째 줄을 날짜로 읽지 못했습니다: {text}"
            ) from error
    return frozenset(days)
