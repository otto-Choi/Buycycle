from datetime import datetime

import pytest
from sqlalchemy.orm import Session, sessionmaker

from buycycle.core.broker.fake import FakeBroker
from buycycle.core.db.repository import OrderRepository
from buycycle.core.rebalance.quantity import RebalanceMode
from buycycle.services.orders import TradeError
from buycycle.services.rebalance import RebalanceService
from buycycle.services.trading_hours import KST
from notifiers import list_alerts

MARKET_OPEN = datetime(2026, 12, 4, 10, 0, tzinfo=KST)
TARGETS = {"069500": 6000, "360750": 4000}


def make_service(sessions: sessionmaker[Session], broker: FakeBroker) -> RebalanceService:
    return RebalanceService(
        broker,
        OrderRepository(sessions),
        "paper",
        list_alerts()[0],
        lambda moment: None,
        lambda: TARGETS,
        now=lambda: MARKET_OPEN,
        sleep=lambda seconds: None,
    )


def orders_of(fake: FakeBroker) -> list[tuple[str, int]]:
    return [(code, quantity) for code, quantity, _ in fake.orders.values()]


def test_buy_only_lists_weights_then_buys_confirmed_quantities(
    sessions: sessionmaker[Session],
) -> None:
    fake = FakeBroker(holdings={"069500": 80})
    service = make_service(sessions, fake)

    plan = service.plan(RebalanceMode.BUY, 1_000_000)
    result = service.place(RebalanceMode.BUY, 1_000_000, plan.confirmation, "k")

    assert plan.confirmation == "b069500=28,b360750=72"
    line = next(line for line in plan.lines if line.stock_code == "360750")
    assert (line.held_quantity, line.weight_before, line.weight_after) == (0, 0, 4000)
    assert orders_of(fake) == [("069500", 28), ("360750", 72)]
    assert [o.side for o in result.orders] == ["buy", "buy"]
    assert service.place(RebalanceMode.BUY, 1_000_000, plan.confirmation, "k").orders == (
        result.orders
    )


def test_buy_only_beyond_orderable_cash_is_refused(sessions: sessionmaker[Session]) -> None:
    fake = FakeBroker(holdings={"069500": 80}, cash=500_000)
    service = make_service(sessions, fake)
    plan = service.plan(RebalanceMode.BUY, 1_000_000)

    with pytest.raises(TradeError, match="주문가능금액"):
        service.place(RebalanceMode.BUY, 1_000_000, plan.confirmation, "k")
    assert fake.orders == {}


def test_sell_only_sells_the_amount_from_the_overweight(sessions: sessionmaker[Session]) -> None:
    fake = FakeBroker(holdings={"069500": 80, "360750": 20})
    service = make_service(sessions, fake)

    plan = service.plan(RebalanceMode.SELL, 300_000)
    service.place(RebalanceMode.SELL, 300_000, plan.confirmation, "k")

    assert orders_of(fake) == [("069500", 31)]


def test_both_sells_waits_for_fills_then_buys_from_fresh_balance(
    sessions: sessionmaker[Session],
) -> None:
    fake = FakeBroker(holdings={"069500": 30, "360750": 70, "999999": 5})
    service = make_service(sessions, fake)

    plan = service.plan(RebalanceMode.BOTH, 0)
    result = service.place(RebalanceMode.BOTH, 0, plan.confirmation, "k")

    assert plan.confirmation == "s360750=28,s999999=5"
    assert orders_of(fake) == [("360750", 28), ("999999", 5), ("069500", 32)]
    assert [o.status for o in result.orders[:2]] == ["filled", "filled"]
    assert result.note == ""


def test_both_does_not_buy_until_every_sell_fills(sessions: sessionmaker[Session]) -> None:
    fake = FakeBroker(holdings={"069500": 30, "360750": 70}, fill_ratio_percent=50)
    service = make_service(sessions, fake)

    plan = service.plan(RebalanceMode.BOTH, 0)
    result = service.place(RebalanceMode.BOTH, 0, plan.confirmation, "k")

    assert orders_of(fake) == [("360750", 30)]
    assert "매수하지 않았습니다" in result.note


def test_changed_holdings_cancel_rebalance(sessions: sessionmaker[Session]) -> None:
    fake = FakeBroker(holdings={"069500": 30, "360750": 70})
    service = make_service(sessions, fake)
    plan = service.plan(RebalanceMode.BOTH, 0)
    fake.holdings["360750"] = 60

    with pytest.raises(TradeError, match="목록이 달라"):
        service.place(RebalanceMode.BOTH, 0, plan.confirmation, "k")
    assert fake.orders == {}
