from datetime import datetime, time
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
ORDER_WINDOW_START = time(9, 30)
ORDER_WINDOW_END = time(15, 0)


def is_order_window(moment: datetime) -> bool:
    local = moment.astimezone(KST)
    if local.weekday() >= 5:
        return False
    return ORDER_WINDOW_START <= local.time() <= ORDER_WINDOW_END
