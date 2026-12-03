from collections.abc import Iterable
from datetime import date, timedelta
from pathlib import Path
from typing import Protocol

import holidays

MAX_LOOKAHEAD_DAYS = 31


class CalendarError(Exception):
    pass


class MarketCalendar(Protocol):
    def is_trading_day(self, day: date) -> bool: ...

    def next_trading_day(self, day: date) -> date: ...

    def first_trading_day(self, year: int, month: int) -> date: ...


class KrxCalendar:
    def __init__(self, extra_closed: Iterable[date] = ()) -> None:
        self._extra_closed = frozenset(extra_closed)
        self._closed = holidays.financial_holidays("XKRX")

    def is_trading_day(self, day: date) -> bool:
        if day.weekday() >= 5 or day in self._extra_closed:
            return False
        try:
            return day not in self._closed
        except (KeyError, NotImplementedError) as error:
            raise CalendarError(f"{day} 휴장일 정보를 확인하지 못했습니다: {error}") from error

    def next_trading_day(self, day: date) -> date:
        for offset in range(1, MAX_LOOKAHEAD_DAYS + 1):
            candidate = day + timedelta(days=offset)
            if self.is_trading_day(candidate):
                return candidate
        raise CalendarError(f"{day} 이후 {MAX_LOOKAHEAD_DAYS}일 안에 영업일이 없습니다")

    def first_trading_day(self, year: int, month: int) -> date:
        first = date(year, month, 1)
        if self.is_trading_day(first):
            return first
        candidate = self.next_trading_day(first)
        if candidate.month != month:
            raise CalendarError(f"{year}년 {month}월에 영업일이 없습니다")
        return candidate


def load_extra_closed_days(path: Path) -> list[date]:
    if not path.exists():
        return []
    days = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        text = line.split("#", 1)[0].strip()
        if not text:
            continue
        try:
            days.append(date.fromisoformat(text))
        except ValueError as error:
            raise CalendarError(
                f"{path.name} {number}번째 줄의 날짜를 읽지 못했습니다: {text}"
            ) from error
    return days
