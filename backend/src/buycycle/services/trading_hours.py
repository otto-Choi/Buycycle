from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from buycycle.core.calendar import CalendarError, MarketCalendar

KST = ZoneInfo("Asia/Seoul")
ORDER_WINDOW_START = time(9, 30)
ORDER_WINDOW_END = time(15, 0)


def local_date(moment: datetime) -> date:
    return moment.astimezone(KST).date()


def is_trading_day(calendar: MarketCalendar, day: date) -> bool:
    try:
        return calendar.is_trading_day(day)
    except CalendarError:
        return False


def is_order_window(moment: datetime, calendar: MarketCalendar) -> bool:
    local = moment.astimezone(KST)
    if not ORDER_WINDOW_START <= local.time() <= ORDER_WINDOW_END:
        return False
    return is_trading_day(calendar, local.date())
