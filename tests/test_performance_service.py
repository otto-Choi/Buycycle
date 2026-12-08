from datetime import date, datetime

from sqlalchemy.orm import Session, sessionmaker

from buycycle.core.broker.fake import FakeBroker
from buycycle.core.db.repository import OrderRepository
from buycycle.services import Flow, PerformanceService, ValuePoint
from buycycle.services.trading_hours import KST

TODAY = date(2026, 3, 5)


def fill(
    orders: OrderRepository, day: int, side: str, code: str, quantity: int, amount: int
) -> None:
    now = datetime(2026, 3, day, 10, tzinfo=KST)
    record = orders.create(
        request_key=f"{side}-{code}-{day}",
        mode="paper",
        side=side,
        stock_code=code,
        requested_amount=None,
        quoted_price=amount // max(quantity, 1),
        quantity=quantity,
        status="filled" if quantity else "rejected",
        now=now,
    )
    orders.update(record.id, now=now, filled_quantity=quantity, filled_amount=amount)


def service(sessions: sessionmaker[Session], broker: FakeBroker) -> PerformanceService:
    return PerformanceService(broker, OrderRepository(sessions), lambda: TODAY)


def test_history_values_recorded_fills_at_daily_closes(sessions: sessionmaker[Session]) -> None:
    orders = OrderRepository(sessions)
    fill(orders, 2, "buy", "360750", 10, 100_000)
    fill(orders, 3, "buy", "411060", 0, 0)
    fill(orders, 4, "buy", "278530", 5, 100_000)
    fill(orders, 4, "sell", "360750", 2, 22_000)
    closes = {2: 10_000, 3: 10_500, 4: 11_000, 5: 11_500}
    broker = FakeBroker(
        prices={"360750": 12_000, "278530": 20_000},
        holdings={"360750": 8, "278530": 5},
        daily_prices={("360750", date(2026, 3, day)): price for day, price in closes.items()},
    )

    history = service(sessions, broker).history()

    assert history.flows == (Flow(date(2026, 3, 2), 100_000), Flow(date(2026, 3, 4), 78_000))
    assert history.points == (
        ValuePoint(date(2026, 3, 2), 100_000, 100_000),
        ValuePoint(date(2026, 3, 3), 105_000, 100_000),
        ValuePoint(date(2026, 3, 4), 188_000, 178_000),
        ValuePoint(TODAY, 8 * 12_000 + 5 * 20_000, 178_000),
    )
    assert history.mismatch is None


def test_history_warns_when_balance_has_trades_made_outside(
    sessions: sessionmaker[Session],
) -> None:
    fill(OrderRepository(sessions), 2, "buy", "360750", 10, 100_000)
    broker = FakeBroker(holdings={"360750": 10, "069500": 3})

    history = service(sessions, broker).history()

    assert history.points[-1] == ValuePoint(TODAY, 10 * 10_000, 100_000)
    assert history.mismatch is not None
    assert "069500(기록 0주, 잔고 3주)" in history.mismatch
    assert history.mismatch_codes == ("069500",)


def test_history_is_empty_without_fills(sessions: sessionmaker[Session]) -> None:
    history = service(sessions, FakeBroker()).history()

    assert (history.flows, history.points, history.mismatch) == ((), (), None)
