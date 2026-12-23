from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from buycycle.core.broker.fake import FakeBroker
from buycycle.core.broker.models import (
    BrokerError,
    OrderAck,
    OrderFill,
    OrderRejectedError,
    OrderStatusUnknownError,
)
from buycycle.core.db.repository import OrderRepository
from buycycle.services.backup import backup_database
from buycycle.services.buy import BuyService
from buycycle.services.orders import OrderService, TradeError
from buycycle.services.trading_hours import KST
from notifiers import list_alerts

MARKET_OPEN = datetime(2026, 12, 3, 10, 0, tzinfo=KST)


class RecordingBackup:
    def __init__(self) -> None:
        self.calls: list[datetime] = []

    def __call__(self, now: datetime) -> None:
        self.calls.append(now)


class RejectingBroker(FakeBroker):
    def buy_market(self, stock_code: str, quantity: int) -> OrderAck:
        raise OrderRejectedError("[APBK0919] 주문가능금액을 초과 했습니다")


class SilentBroker(FakeBroker):
    def buy_market(self, stock_code: str, quantity: int) -> OrderAck:
        raise OrderStatusUnknownError("응답 없음")


@dataclass
class LostReplyBroker(FakeBroker):
    reaches_broker: bool = True

    def buy_market(self, stock_code: str, quantity: int) -> OrderAck:
        if self.reaches_broker:
            super().buy_market(stock_code, quantity)
        raise OrderStatusUnknownError("응답 없음")


class PartialBroker(FakeBroker):
    def get_fill(self, order_no: str, order_date: date) -> OrderFill | None:
        return OrderFill(order_no, 3, 1, 35_000, 2, 0)


def make_service(
    sessions: sessionmaker[Session],
    broker: FakeBroker | None = None,
    now: datetime = MARKET_OPEN,
    backup: RecordingBackup | None = None,
) -> BuyService:
    return BuyService(
        broker or FakeBroker(prices={"069500": 35_000}),
        OrderRepository(sessions),
        "paper",
        list_alerts()[0],
        backup or RecordingBackup(),
        now=lambda: now,
    )


def order_service(
    sessions: sessionmaker[Session], broker: FakeBroker, now: datetime = MARKET_OPEN
) -> OrderService:
    return OrderService(
        broker,
        OrderRepository(sessions),
        "paper",
        list_alerts()[0],
        lambda moment: None,
        now=lambda: now,
    )


def test_quote_computes_whole_shares_and_leftover(sessions: sessionmaker[Session]) -> None:
    quote = make_service(sessions).quote(" 069500 ", 100_000)

    assert (quote.stock_code, quote.price, quote.quantity) == ("069500", 35_000, 2)
    assert (quote.estimated_cost, quote.leftover) == (70_000, 30_000)


@pytest.mark.parametrize(("code", "amount"), [("69500", 100_000), ("069500", 0)])
def test_quote_rejects_bad_input(sessions: sessionmaker[Session], code: str, amount: int) -> None:
    with pytest.raises(TradeError):
        make_service(sessions).quote(code, amount)


def test_place_buy_saves_submitted_order(sessions: sessionmaker[Session]) -> None:
    backup = RecordingBackup()
    service = make_service(sessions, backup=backup)

    order = service.place_buy("069500", 100_000, "key-1")

    assert order.status == "submitted"
    assert (order.quantity, order.quoted_price, order.order_no) == (2, 35_000, "0000000001")
    assert order.mode == "paper"
    assert backup.calls == [MARKET_OPEN]
    assert [o.id for o in order_service(sessions, FakeBroker()).list_orders()] == [order.id]


def test_same_request_key_orders_once(sessions: sessionmaker[Session]) -> None:
    broker = FakeBroker(prices={"069500": 35_000})
    service = make_service(sessions, broker)

    first = service.place_buy("069500", 100_000, "key-1")
    second = service.place_buy("069500", 100_000, "key-1")

    assert first.id == second.id
    assert len(broker.orders) == 1


@pytest.mark.parametrize(
    "moment",
    [
        datetime(2026, 12, 3, 9, 29, tzinfo=KST),
        datetime(2026, 12, 3, 15, 1, tzinfo=KST),
        datetime(2026, 12, 5, 10, 0, tzinfo=KST),
    ],
)
def test_no_order_outside_window(sessions: sessionmaker[Session], moment: datetime) -> None:
    broker = FakeBroker(prices={"069500": 35_000})

    with pytest.raises(TradeError, match="9시 30분"):
        make_service(sessions, broker, now=moment).place_buy("069500", 100_000, "key")

    assert broker.orders == {}


def test_no_order_when_amount_below_one_share(sessions: sessionmaker[Session]) -> None:
    with pytest.raises(TradeError, match="1주"):
        make_service(sessions).place_buy("069500", 30_000, "key")


def test_rejection_is_saved(sessions: sessionmaker[Session]) -> None:
    order = make_service(sessions, RejectingBroker()).place_buy("069500", 100_000, "key")

    assert order.status == "rejected"
    assert order.message is not None and "주문가능금액" in order.message
    assert not order.can_check_fill


def test_unknown_result_is_saved_without_retry(sessions: sessionmaker[Session]) -> None:
    order = make_service(sessions, SilentBroker()).place_buy("069500", 100_000, "key")

    assert order.status == "unknown"
    assert order.order_no is None
    assert order.can_check_fill and not order.can_cancel and not order.can_reorder


def test_refresh_fill_marks_filled(sessions: sessionmaker[Session]) -> None:
    broker = FakeBroker(prices={"069500": 35_000})
    order = make_service(sessions, broker).place_buy("069500", 100_000, "key")

    updated = order_service(sessions, broker).refresh_fill(order.id)

    assert updated.status == "filled"
    assert (updated.filled_quantity, updated.filled_amount) == (2, 70_000)
    assert not updated.can_check_fill


def test_refresh_fill_marks_partial(sessions: sessionmaker[Session]) -> None:
    broker = PartialBroker(prices={"069500": 35_000})
    order = make_service(sessions, broker).place_buy("069500", 110_000, "key")

    updated = order_service(sessions, broker).refresh_fill(order.id)

    assert updated.status == "partial"
    assert updated.message == "미체결 2주"
    assert updated.can_check_fill


def test_backup_copies_database(database_path: Path, tmp_path: Path) -> None:
    target = backup_database(database_path, tmp_path / "backup", date(2026, 12, 3))

    assert target.name == "buycycle-20261203.db"
    assert target.stat().st_size > 0


def test_fill_above_requested_amount_is_noted(sessions: sessionmaker[Session]) -> None:
    broker = FakeBroker(prices={"069500": 35_000}, slippage=20_000)
    order = make_service(sessions, broker).place_buy("069500", 100_000, "key")

    updated = order_service(sessions, broker).refresh_fill(order.id)

    assert updated.filled_amount == 110_000
    assert updated.message == "입력 금액보다 10,000원 많이 체결"


def test_unknown_order_found_in_the_daily_orders_is_tracked(
    sessions: sessionmaker[Session],
) -> None:
    broker = LostReplyBroker(prices={"069500": 35_000}, today=MARKET_OPEN.date)
    order = make_service(sessions, broker).place_buy("069500", 100_000, "key")

    updated = order_service(sessions, broker).refresh_fill(order.id)

    assert (updated.status, updated.order_no) == ("filled", "0000000001")
    assert updated.filled_amount == 70_000


def test_unknown_order_missing_from_the_daily_orders_becomes_reorderable(
    sessions: sessionmaker[Session],
) -> None:
    broker = LostReplyBroker(prices={"069500": 35_000}, today=MARKET_OPEN.date)
    broker.reaches_broker = False
    make_service(sessions, FakeBroker(prices={"069500": 35_000})).place_buy("069500", 100_000, "a")
    broker.orders = {"0000000001": ("069500", 2, 35_000)}
    order = make_service(sessions, broker).place_buy("069500", 100_000, "b")

    soon = order_service(sessions, broker, MARKET_OPEN + timedelta(seconds=10))
    assert soon.refresh_fill(order.id).status == "unknown"

    later = order_service(sessions, broker, MARKET_OPEN + timedelta(seconds=30))
    missing = later.refresh_fill(order.id)
    assert (missing.status, missing.status_label) == ("not_placed", "주문 없음 확인")
    assert missing.can_reorder and not missing.can_check_fill

    broker.reaches_broker = True
    assert later.reorder(order.id).status == "unknown"
    assert later.refresh_fill(order.id + 1).order_no == "0000000002"


def test_stale_ordering_order_is_reconciled(sessions: sessionmaker[Session]) -> None:
    broker = FakeBroker(prices={"069500": 35_000}, today=MARKET_OPEN.date)
    order_no = broker.buy_market("069500", 2).order_no
    record = OrderRepository(sessions).create(
        request_key="k",
        mode="paper",
        side="buy",
        stock_code="069500",
        requested_amount=70_000,
        quoted_price=35_000,
        quantity=2,
        status="ordering",
        now=MARKET_OPEN,
    )

    soon = order_service(sessions, broker, MARKET_OPEN + timedelta(minutes=1))
    later = order_service(sessions, broker, MARKET_OPEN + timedelta(minutes=3))

    waiting = soon.refresh_fill(record.id)
    assert (waiting.status, waiting.can_check_fill) == ("ordering", True)
    found = later.refresh_fill(record.id)
    assert (found.status, found.order_no) == ("filled", order_no)


def test_listing_orders_catches_up_on_fills_that_came_later(
    sessions: sessionmaker[Session],
) -> None:
    broker = FakeBroker(prices={"069500": 35_000}, fill_ratio_percent=0)
    order = make_service(sessions, broker).place_buy("069500", 100_000, "key-1")
    orders = order_service(sessions, broker)
    assert [o.status for o in orders.list_orders()] == ["submitted"]

    broker.fill_ratio_percent = 100

    listed = orders.list_orders()
    assert [(o.id, o.status, o.filled_quantity) for o in listed] == [(order.id, "filled", 2)]


def test_listing_orders_still_shows_them_when_fills_cannot_be_read(
    sessions: sessionmaker[Session],
) -> None:
    class DownBroker(FakeBroker):
        def get_fill(self, order_no: str, order_date: date) -> OrderFill | None:
            raise BrokerError("연결 실패")

    order = make_service(sessions).place_buy("069500", 100_000, "key-1")

    assert [o.status for o in order_service(sessions, DownBroker()).list_orders()] == [order.status]


def test_order_number_reused_from_an_earlier_day_still_matches(
    sessions: sessionmaker[Session],
) -> None:
    make_service(sessions, FakeBroker(prices={"069500": 35_000})).place_buy("069500", 100_000, "a")
    next_day = MARKET_OPEN + timedelta(days=1)
    broker = LostReplyBroker(prices={"069500": 35_000}, today=next_day.date)
    order = make_service(sessions, broker, now=next_day).place_buy("069500", 100_000, "b")

    later = order_service(sessions, broker, next_day + timedelta(seconds=30))
    found = later.refresh_fill(order.id)

    assert (found.status, found.order_no) == ("filled", "0000000001")


def test_unknown_order_with_several_candidates_is_left_for_the_user(
    sessions: sessionmaker[Session],
) -> None:
    broker = LostReplyBroker(prices={"069500": 35_000}, today=MARKET_OPEN.date)
    FakeBroker.buy_market(broker, "069500", 2)
    order = make_service(sessions, broker).place_buy("069500", 100_000, "key")

    later = order_service(sessions, broker, MARKET_OPEN + timedelta(seconds=30))
    unsure = later.refresh_fill(order.id)

    assert (unsure.status, unsure.order_no, unsure.can_reorder) == ("unknown", None, False)
    assert "0000000001, 0000000002" in (unsure.message or "")


def test_two_lost_orders_alike_each_get_their_own_number(
    sessions: sessionmaker[Session],
) -> None:
    broker = LostReplyBroker(prices={"069500": 35_000}, today=MARKET_OPEN.date)
    buy = make_service(sessions, broker)
    ids = [buy.place_buy("069500", 100_000, key).id for key in ("a", "b")]

    orders = order_service(sessions, broker)

    assert [orders.refresh_fill(i).order_no for i in ids] == ["0000000001", "0000000002"]


def test_unknown_order_waits_while_a_like_order_is_still_being_sent(
    sessions: sessionmaker[Session],
) -> None:
    broker = LostReplyBroker(prices={"069500": 35_000}, today=MARKET_OPEN.date)
    order = make_service(sessions, broker).place_buy("069500", 100_000, "a")
    OrderRepository(sessions).create(
        request_key="b",
        mode="paper",
        side="buy",
        stock_code="069500",
        requested_amount=100_000,
        quoted_price=35_000,
        quantity=2,
        status="ordering",
        now=MARKET_OPEN,
    )

    soon = order_service(sessions, broker, MARKET_OPEN + timedelta(minutes=1))
    assert soon.refresh_fill(order.id).order_no is None
    later = order_service(sessions, broker, MARKET_OPEN + timedelta(minutes=3))
    assert later.refresh_fill(order.id).order_no == "0000000001"


def test_place_buy_cuts_to_the_brokers_buyable_quantity(sessions: sessionmaker[Session]) -> None:
    broker = FakeBroker(prices={"069500": 35_000}, cash=80_000, buy_margin_percent=110)
    service = make_service(sessions, broker)

    assert service.place_buy("069500", 80_000, "key-1").quantity == 2

    broker.cash = 30_000
    with pytest.raises(TradeError, match="주문가능 수량이 0주"):
        service.place_buy("069500", 40_000, "key-2")
