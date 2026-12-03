from datetime import date, datetime
from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from buycycle.core.broker.fake import FakeBroker
from buycycle.core.broker.models import (
    OrderAck,
    OrderFill,
    OrderRejectedError,
    OrderStatusUnknownError,
)
from buycycle.core.calendar import KrxCalendar
from buycycle.core.db.repository import BuyOrderRepository
from buycycle.core.notify.models import NotifyError
from buycycle.services.backup import backup_database
from buycycle.services.buy import BuyError, BuyService
from buycycle.services.trading_hours import KST

MARKET_OPEN = datetime(2026, 12, 3, 10, 0, tzinfo=KST)


class RecordingBackup:
    def __init__(self) -> None:
        self.calls: list[datetime] = []

    def __call__(self, now: datetime) -> None:
        self.calls.append(now)


class RecordingNotifier:
    def __init__(self, fail: bool = False) -> None:
        self.messages: list[str] = []
        self.fail = fail

    def send(self, text: str) -> None:
        if self.fail:
            raise NotifyError("전송 실패")
        self.messages.append(text)


class RejectingBroker(FakeBroker):
    def buy_market(self, stock_code: str, quantity: int) -> OrderAck:
        raise OrderRejectedError("[APBK0919] 주문가능금액을 초과 했습니다")


class SilentBroker(FakeBroker):
    def buy_market(self, stock_code: str, quantity: int) -> OrderAck:
        raise OrderStatusUnknownError("응답 없음")


class PartialBroker(FakeBroker):
    def get_fill(self, order_no: str, order_date: date) -> OrderFill | None:
        return OrderFill(order_no, 3, 1, 35_000, 2, 0)


def make_service(
    sessions: sessionmaker[Session],
    broker: FakeBroker | None = None,
    now: datetime = MARKET_OPEN,
    backup: RecordingBackup | None = None,
    notifier: RecordingNotifier | None = None,
) -> BuyService:
    return BuyService(
        broker or FakeBroker(prices={"069500": 35_000}),
        BuyOrderRepository(sessions),
        "paper",
        backup or RecordingBackup(),
        KrxCalendar(),
        notifier or RecordingNotifier(),
        now=lambda: now,
    )


def test_quote_computes_whole_shares_and_leftover(sessions: sessionmaker[Session]) -> None:
    quote = make_service(sessions).quote(" 069500 ", 100_000)

    assert (quote.stock_code, quote.price, quote.quantity) == ("069500", 35_000, 2)
    assert (quote.estimated_cost, quote.leftover) == (70_000, 30_000)


@pytest.mark.parametrize(("code", "amount"), [("69500", 100_000), ("069500", 0)])
def test_quote_rejects_bad_input(sessions: sessionmaker[Session], code: str, amount: int) -> None:
    with pytest.raises(BuyError):
        make_service(sessions).quote(code, amount)


def test_place_buy_saves_submitted_order(sessions: sessionmaker[Session]) -> None:
    backup = RecordingBackup()
    service = make_service(sessions, backup=backup)

    order = service.place_buy("069500", 100_000, "key-1")

    assert order.status == "submitted"
    assert (order.quantity, order.quoted_price, order.order_no) == (2, 35_000, "0000000001")
    assert order.mode == "paper"
    assert backup.calls == [MARKET_OPEN]
    assert service.list_orders() == [order]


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
        datetime(2026, 12, 25, 10, 0, tzinfo=KST),
    ],
)
def test_no_order_outside_window(sessions: sessionmaker[Session], moment: datetime) -> None:
    broker = FakeBroker(prices={"069500": 35_000})

    with pytest.raises(BuyError, match="9시 30분"):
        make_service(sessions, broker, now=moment).place_buy("069500", 100_000, "key")

    assert broker.orders == {}


def test_no_order_when_amount_below_one_share(sessions: sessionmaker[Session]) -> None:
    with pytest.raises(BuyError, match="1주"):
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
    assert not order.can_check_fill


def test_refresh_fill_marks_filled(sessions: sessionmaker[Session]) -> None:
    service = make_service(sessions)
    order = service.place_buy("069500", 100_000, "key")

    updated = service.refresh_fill(order.id)

    assert updated.status == "filled"
    assert (updated.filled_quantity, updated.filled_amount) == (2, 70_000)
    assert not updated.can_check_fill


def test_refresh_fill_marks_partial(sessions: sessionmaker[Session]) -> None:
    service = make_service(sessions, PartialBroker(prices={"069500": 35_000}))
    order = service.place_buy("069500", 110_000, "key")

    updated = service.refresh_fill(order.id)

    assert updated.status == "partial"
    assert updated.message == "미체결 2주"
    assert updated.can_check_fill


def test_backup_copies_database(database_path: Path, tmp_path: Path) -> None:
    target = backup_database(database_path, tmp_path / "backup", date(2026, 12, 3))

    assert target.name == "buycycle-20261203.db"
    assert target.stat().st_size > 0


def test_fill_above_requested_amount_is_noted(sessions: sessionmaker[Session]) -> None:
    service = make_service(sessions, FakeBroker(prices={"069500": 35_000}, slippage=20_000))
    order = service.place_buy("069500", 100_000, "key")

    updated = service.refresh_fill(order.id)

    assert updated.filled_amount == 110_000
    assert updated.message == "입력 금액보다 10,000원 많이 체결"


def test_notifies_before_ordering_with_mode_header(sessions: sessionmaker[Session]) -> None:
    notifier = RecordingNotifier()

    make_service(sessions, notifier=notifier).place_buy("069500", 100_000, "key")

    assert notifier.messages[0].startswith("[모의투자] 곧 주문합니다")
    assert "069500 2주" in notifier.messages[0]
    assert "접수" in notifier.messages[1]


def test_no_order_when_notification_fails(sessions: sessionmaker[Session]) -> None:
    broker = FakeBroker(prices={"069500": 35_000})
    service = make_service(sessions, broker, notifier=RecordingNotifier(fail=True))

    with pytest.raises(BuyError, match="알림"):
        service.place_buy("069500", 100_000, "key")

    assert broker.orders == {}
    assert service.list_orders() == []


def test_cancel_unfilled_then_reorder_canceled_quantity(
    sessions: sessionmaker[Session],
) -> None:
    broker = FakeBroker(prices={"069500": 10_000}, fill_ratio_percent=50)
    service = make_service(sessions, broker)
    order = service.place_buy("069500", 100_000, "key")
    partial = service.refresh_fill(order.id)
    assert partial.status == "partial" and partial.can_cancel

    canceled = service.cancel_unfilled(order.id)

    assert canceled.status == "canceled"
    assert (canceled.filled_quantity, canceled.canceled_quantity) == (5, 5)
    assert canceled.reorder_quantity == 5

    broker.fill_ratio_percent = 100
    reorder = service.reorder_canceled(order.id)
    again = service.reorder_canceled(order.id)

    assert reorder.id == again.id
    assert (reorder.quantity, reorder.requested_amount) == (5, 50_000)
    assert len(broker.orders) == 2


def test_reorder_shrinks_quantity_to_remaining_amount(sessions: sessionmaker[Session]) -> None:
    broker = FakeBroker(prices={"069500": 10_000}, fill_ratio_percent=50)
    service = make_service(sessions, broker)
    order = service.place_buy("069500", 100_000, "key")
    service.cancel_unfilled(order.id)
    broker.prices["069500"] = 12_000

    reorder = service.reorder_canceled(order.id)

    assert reorder.quantity == 4


def test_cancel_refused_without_open_quantity(sessions: sessionmaker[Session]) -> None:
    service = make_service(sessions)
    order = service.place_buy("069500", 100_000, "key")
    service.refresh_fill(order.id)

    with pytest.raises(BuyError, match="미체결"):
        service.cancel_unfilled(order.id)
