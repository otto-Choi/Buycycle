from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from buycycle.core.broker.fake import FakeBroker
from buycycle.core.broker.models import OrderAck, OrderRejectedError, OrderStatusUnknownError
from buycycle.core.db.repository import OrderRepository
from buycycle.services.orders import TradeError
from buycycle.services.sell import SellService
from buycycle.services.targets import load_targets
from buycycle.services.trading_hours import KST
from notifiers import list_alerts

MARKET_OPEN = datetime(2026, 12, 4, 10, 0, tzinfo=KST)
TARGETS = {"069500": 6000, "360750": 4000}


def test_fake_broker_finds_orders_by_side() -> None:
    broker = FakeBroker(holdings={"069500": 5}, today=MARKET_OPEN.date)
    buy = broker.buy_market("069500", 2).order_no
    sell = broker.sell_market("069500", 2).order_no
    today = MARKET_OPEN.date()

    assert broker.find_orders(today, "069500", buy=True) == [(buy, 2)]
    assert broker.find_orders(today, "069500", buy=False) == [(sell, 2)]
    assert broker.find_orders(today - timedelta(days=1), "069500", buy=True) == []
    assert broker.get_fill(buy, today - timedelta(days=1)) is None
    with pytest.raises(OrderRejectedError, match="지점"):
        broker.cancel_order(buy, "00000")


def make_service(
    sessions: sessionmaker[Session], broker: FakeBroker, now: datetime = MARKET_OPEN
) -> SellService:
    return SellService(
        broker,
        OrderRepository(sessions),
        "paper",
        list_alerts()[0],
        lambda moment: None,
        now=lambda: now,
    )


def broker() -> FakeBroker:
    return FakeBroker(
        prices={"069500": 10_000, "360750": 10_000}, holdings={"069500": 80, "360750": 20}, cash=0
    )


def test_sell_by_quantity_records_sell_order(sessions: sessionmaker[Session]) -> None:
    fake = broker()

    order = make_service(sessions, fake).place_sell("069500", "k", quantity=3)

    assert (order.side, order.status, order.quantity, order.requested_amount) == (
        "sell",
        "submitted",
        3,
        None,
    )
    assert fake.holdings["069500"] == 77


def test_sell_by_amount_rounds_down(sessions: sessionmaker[Session]) -> None:
    quote = make_service(sessions, broker()).quote("069500", amount=35_000)

    assert (quote.quantity, quote.estimated_amount, quote.requested_amount) == (3, 30_000, 35_000)


@pytest.mark.parametrize(
    ("code", "kwargs", "message"),
    [
        ("069500", {"quantity": 81}, "매도가능수량 80주"),
        ("123456", {"quantity": 1}, "보유하지 않은"),
        ("069500", {"amount": 9_999}, "1주"),
        ("069500", {"quantity": 1, "amount": 10_000}, "하나만"),
    ],
)
def test_invalid_sell_is_refused(
    sessions: sessionmaker[Session], code: str, kwargs: dict[str, int], message: str
) -> None:
    with pytest.raises(TradeError, match=message):
        make_service(sessions, broker()).quote(code, **kwargs)


def test_sell_outside_order_window_is_refused(sessions: sessionmaker[Session]) -> None:
    evening = datetime(2026, 12, 4, 16, 0, tzinfo=KST)

    with pytest.raises(TradeError, match="9시 30분"):
        make_service(sessions, broker(), now=evening).place_sell("069500", "k", quantity=1)


def test_unknown_sell_response_is_not_retried(sessions: sessionmaker[Session]) -> None:
    class SilentBroker(FakeBroker):
        def sell_market(self, stock_code: str, quantity: int) -> OrderAck:
            raise OrderStatusUnknownError("응답 없음")

    service = make_service(sessions, SilentBroker(holdings={"069500": 5}))

    first = service.place_sell("069500", "k", quantity=1)
    again = service.place_sell("069500", "k", quantity=1)

    assert first.status == "unknown"
    assert again.id == first.id


def test_sell_all_plan_and_confirmed_sell(sessions: sessionmaker[Session]) -> None:
    fake = broker()
    service = make_service(sessions, fake)

    plan = service.plan_all()
    orders = service.place_all(plan.confirmation, "batch")

    assert plan.confirmation == "069500=80,360750=20"
    assert [(o.stock_code, o.quantity) for o in orders] == [("069500", 80), ("360750", 20)]
    assert service.place_all(plan.confirmation, "batch") == orders
    assert len(fake.orders) == 2


def test_changed_holdings_cancel_confirmed_sell_all(sessions: sessionmaker[Session]) -> None:
    fake = broker()
    service = make_service(sessions, fake)
    plan = service.plan_all()
    fake.holdings["360750"] = 19

    with pytest.raises(TradeError, match="목록이 달라"):
        service.place_all(plan.confirmation, "batch")
    assert fake.orders == {}


def test_targets_file_is_validated(tmp_path: Path) -> None:
    path = tmp_path / "targets.csv"
    path.write_text("﻿종목코드,비중\n069500,6000\n360750,4000\n", encoding="utf-8")
    assert load_targets(path) == TARGETS

    path.write_text("종목코드,비중\n069500,6000\n", encoding="utf-8")
    with pytest.raises(TradeError, match="합계"):
        load_targets(path)
    with pytest.raises(TradeError, match=r"targets.example.csv"):
        load_targets(tmp_path / "missing.csv")
