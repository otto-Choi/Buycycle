from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from buycycle.core.broker.models import Broker, BrokerError
from buycycle.core.db.repository import OrderRecord, OrderRepository
from buycycle.services.orders import Side, TradeError
from buycycle.services.trading_hours import KST


@dataclass(frozen=True)
class Flow:
    day: date
    amount: int


@dataclass(frozen=True)
class ValuePoint:
    day: date
    value: int
    invested: int


@dataclass(frozen=True)
class Performance:
    flows: tuple[Flow, ...]
    points: tuple[ValuePoint, ...]
    mismatch: str | None
    mismatch_codes: tuple[str, ...] = ()


def _fill_day(record: OrderRecord) -> date:
    return record.created_at.astimezone(KST).date()


def _signed(record: OrderRecord, value: int) -> int:
    return value if Side(record.side) is Side.BUY else -value


class PerformanceService:
    def __init__(self, broker: Broker, orders: OrderRepository, today: Callable[[], date]) -> None:
        self._broker = broker
        self._orders = orders
        self._today = today
        self._closes: dict[tuple[str, date, date], dict[date, int]] = {}

    def history(self) -> Performance:
        fills = self._orders.list_filled()
        if not fills:
            return Performance((), (), None)
        flows: dict[date, int] = defaultdict(int)
        changes: dict[date, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        last_price: dict[str, int] = {}
        for record in fills:
            day = _fill_day(record)
            flows[day] += _signed(record, record.filled_amount)
            changes[day][record.stock_code] += _signed(record, record.filled_quantity)
            last_price.setdefault(record.stock_code, record.filled_amount // record.filled_quantity)

        start, today = min(flows), self._today()
        codes = sorted(last_price)
        try:
            closes = {code: self._daily_closes(code, start, today) for code in codes}
            balance = self._broker.get_balance()
        except BrokerError as error:
            raise TradeError(f"성과 조회 실패: {error}") from error

        days = sorted({day for by_day in closes.values() for day in by_day} | set(flows))
        held: dict[str, int] = defaultdict(int)
        invested = 0
        points: list[ValuePoint] = []
        for day in days:
            for code, quantity in changes.get(day, {}).items():
                held[code] += quantity
            invested += flows.get(day, 0)
            for code in codes:
                last_price[code] = closes[code].get(day, last_price[code])
            value = sum(quantity * last_price[code] for code, quantity in held.items())
            points.append(ValuePoint(day, value, invested))

        live = sum(h.value for h in balance.holdings if h.stock_code in last_price)
        if points[-1].day == today:
            points[-1] = ValuePoint(today, live, invested)
        else:
            points.append(ValuePoint(today, live, invested))
        on_hand = {h.stock_code: h.quantity for h in balance.holdings}
        differ = tuple(
            code
            for code in sorted(set(held) | set(on_hand))
            if held.get(code, 0) != on_hand.get(code, 0)
        )
        return Performance(
            tuple(Flow(day, amount) for day, amount in sorted(flows.items())),
            tuple(points),
            _mismatch(differ, held, on_hand),
            differ,
        )

    def _daily_closes(self, code: str, start: date, end: date) -> dict[date, int]:
        key = (code, start, end)
        if key not in self._closes:
            self._closes[key] = dict(self._broker.get_daily_closes(code, start, end))
        return self._closes[key]


def _mismatch(
    codes: tuple[str, ...], recorded: dict[str, int], balance: dict[str, int]
) -> str | None:
    differences = [
        f"{code}(기록 {recorded.get(code, 0)}주, 잔고 {balance.get(code, 0)}주)" for code in codes
    ]
    if not differences:
        return None
    return (
        "Buycycle 주문 기록과 잔고가 다릅니다. 앱 밖에서 매매한 종목은 그래프에 들어가지 않습니다: "
        + ", ".join(differences)
    )
