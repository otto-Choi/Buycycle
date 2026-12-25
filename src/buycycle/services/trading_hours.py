from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from buycycle.config import HOLIDAYS_FILE
from buycycle.core.calendar import (
    is_first_trading_day_of_year,
    is_trading_day,
    load_extra_closed,
    next_trading_day,
)

KST = ZoneInfo("Asia/Seoul")
MARKET_OPEN = time(9, 0)
ORDER_WINDOW_START = time(9, 30)
# KRX는 새해 첫 거래일에 개장식 때문에 정규장을 1시간 늦게 연다. 마감은 같다.
NEW_YEAR_MARKET_OPEN = time(10, 0)
NEW_YEAR_ORDER_WINDOW_START = time(10, 30)
ORDER_WINDOW_END = time(15, 0)


def clock_text(moment: time) -> str:
    return f"{moment.hour}시 {moment.minute}분" if moment.minute else f"{moment.hour}시"


ORDER_WINDOW_TEXT = (
    f"영업일 {clock_text(ORDER_WINDOW_START)}부터 {clock_text(ORDER_WINDOW_END)}까지"
)
NEW_YEAR_ORDER_TEXT = f"새해 첫 거래일은 {clock_text(NEW_YEAR_ORDER_WINDOW_START)}부터"


def trading_day(day: date) -> bool:
    return is_trading_day(day, load_extra_closed(HOLIDAYS_FILE))


def following_trading_day(day: date) -> date:
    return next_trading_day(day, load_extra_closed(HOLIDAYS_FILE))


def _opens_late(day: date) -> bool:
    return is_first_trading_day_of_year(day, load_extra_closed(HOLIDAYS_FILE))


def market_open(day: date) -> time:
    return NEW_YEAR_MARKET_OPEN if _opens_late(day) else MARKET_OPEN


def order_window_start(day: date) -> time:
    return NEW_YEAR_ORDER_WINDOW_START if _opens_late(day) else ORDER_WINDOW_START


def is_order_window(moment: datetime) -> bool:
    local = moment.astimezone(KST)
    if not trading_day(local.date()):
        return False
    return order_window_start(local.date()) <= local.time() <= ORDER_WINDOW_END
