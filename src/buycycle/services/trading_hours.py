from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from buycycle.config import HOLIDAYS_FILE
from buycycle.core.calendar import is_trading_day, load_extra_closed, next_trading_day

KST = ZoneInfo("Asia/Seoul")
ORDER_WINDOW_START = time(9, 30)
ORDER_WINDOW_END = time(15, 0)


def clock_text(moment: time) -> str:
    return f"{moment.hour}시 {moment.minute}분" if moment.minute else f"{moment.hour}시"


ORDER_WINDOW_TEXT = (
    f"영업일 {clock_text(ORDER_WINDOW_START)}부터 {clock_text(ORDER_WINDOW_END)}까지"
)


def trading_day(day: date) -> bool:
    return is_trading_day(day, load_extra_closed(HOLIDAYS_FILE))


def following_trading_day(day: date) -> date:
    return next_trading_day(day, load_extra_closed(HOLIDAYS_FILE))


def is_order_window(moment: datetime) -> bool:
    local = moment.astimezone(KST)
    if not ORDER_WINDOW_START <= local.time() <= ORDER_WINDOW_END:
        return False
    return trading_day(local.date())
