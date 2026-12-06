import json
from datetime import datetime
from pathlib import Path

import pytest
import responses
from sqlalchemy.orm import Session, sessionmaker

from buycycle.core.broker.fake import FakeBroker
from buycycle.core.db.repository import OrderRepository
from buycycle.core.notify import (
    TELEGRAM_MAX_TEXT_LENGTH,
    FileNotifier,
    Notifier,
    NotifyError,
    TelegramInbox,
    TelegramNotifier,
    _chunks,
)
from buycycle.services.buy import BuyService
from buycycle.services.orders import Alerts, OrderService, TradeError
from buycycle.services.trading_hours import KST
from notifiers import ListNotifier

MARKET_OPEN = datetime(2026, 12, 4, 10, 0, tzinfo=KST)


class BrokenNotifier:
    def send(self, text: str) -> None:
        raise NotifyError("텔레그램 전송 실패(502)")


def services(
    sessions: sessionmaker[Session], broker: FakeBroker, notifier: Notifier
) -> tuple[BuyService, OrderService]:
    alerts = Alerts(notifier, "paper", 5_000_000)
    repository = OrderRepository(sessions)
    now = lambda: MARKET_OPEN  # noqa: E731
    return (
        BuyService(broker, repository, "paper", alerts, lambda moment: None, now=now),
        OrderService(broker, repository, "paper", alerts, lambda moment: None, now=now),
    )


def test_buy_sends_pre_order_and_result_alerts(sessions: sessionmaker[Session]) -> None:
    notifier = ListNotifier()
    buy, _ = services(sessions, FakeBroker(), notifier)

    buy.place_buy("069500", 30_000, "k")

    assert notifier.sent[0].splitlines()[:2] == ["[모의투자]", "매수 직전"]
    assert "069500 3주 시장가" in notifier.sent[0]
    assert notifier.sent[1] == "[모의투자]\n매수 결과\n\n⏳ 069500 매수 3주 접수(미체결) (주문 1번)"


def test_failed_pre_order_alert_blocks_the_order(sessions: sessionmaker[Session]) -> None:
    broker = FakeBroker()
    buy, orders = services(sessions, broker, BrokenNotifier())

    with pytest.raises(TradeError, match="주문하지 않았습니다"):
        buy.place_buy("069500", 30_000, "k")
    assert broker.orders == {}
    assert orders.list_orders() == []


def test_fill_change_is_alerted_once(sessions: sessionmaker[Session]) -> None:
    notifier = ListNotifier()
    buy, orders = services(sessions, FakeBroker(), notifier)
    order = buy.place_buy("069500", 30_000, "k")

    orders.refresh_fill(order.id)
    orders.refresh_fill(order.id)

    assert ["체결 상태 변경" in text for text in notifier.sent] == [False, False, True]
    assert notifier.sent[2].endswith("✅ 069500 매수 3주 체결 완료 30,000원 (주문 1번)")


def test_cancel_then_reorder_the_cancelled_quantity_once(
    sessions: sessionmaker[Session],
) -> None:
    broker = FakeBroker(fill_ratio_percent=50)
    buy, orders = services(sessions, broker, ListNotifier())
    order = buy.place_buy("069500", 40_000, "k")

    cancelled = orders.cancel(order.id)
    reordered = orders.reorder(order.id)

    assert (cancelled.status, cancelled.filled_quantity, cancelled.can_reorder) == (
        "cancelled",
        2,
        True,
    )
    assert (reordered.side, reordered.quantity, reordered.requested_amount) == ("buy", 2, 20_000)
    assert orders.reorder(order.id) == reordered
    assert len(broker.orders) == 2


def test_only_open_orders_can_be_cancelled(sessions: sessionmaker[Session]) -> None:
    buy, orders = services(sessions, FakeBroker(), ListNotifier())
    order = buy.place_buy("069500", 30_000, "k")
    orders.refresh_fill(order.id)

    with pytest.raises(TradeError, match="취소할 미체결 주문이 아닙니다"):
        orders.cancel(order.id)
    with pytest.raises(TradeError, match="재주문할 수 없습니다"):
        orders.reorder(order.id)


@responses.activate
def test_telegram_notifier_posts_text_and_reports_failure() -> None:
    url = "https://api.telegram.org/botTOKEN/sendMessage"
    responses.post(url, json={"ok": True})
    responses.post(url, status=401, json={"ok": False, "description": "Unauthorized"})
    notifier = TelegramNotifier("TOKEN", "42")

    notifier.send("[모의투자]\n안녕")
    with pytest.raises(NotifyError, match="401"):
        notifier.send("다시")

    body = responses.calls[0].request.body
    assert isinstance(body, bytes)
    assert json.loads(body) == {"chat_id": "42", "text": "[모의투자]\n안녕"}


@responses.activate
def test_telegram_inbox_reads_owner_texts_and_confirms_them() -> None:
    url = "https://api.telegram.org/botTOKEN/getUpdates"
    updates = [
        {"update_id": 7, "message": {"chat": {"id": 42}, "text": "/cancel 1"}},
        {"update_id": 8, "message": {"chat": {"id": 99}, "text": "/cancel 2"}},
        {"update_id": 9, "edited_message": {"chat": {"id": 42}, "text": "/cancel 3"}},
    ]
    responses.get(url, json={"ok": True, "result": updates})
    responses.get(url, json={"ok": True, "result": []})
    responses.get(url, status=409, json={"ok": False, "description": "Conflict"})
    inbox = TelegramInbox("TOKEN", "42")

    assert inbox.read() == ["/cancel 1"]
    assert "offset=10" in str(responses.calls[1].request.url)
    with pytest.raises(NotifyError, match="409"):
        inbox.read()


def test_file_notifier_appends(tmp_path: Path) -> None:
    path = tmp_path / "logs" / "notifications.log"

    FileNotifier(path).send("[모의투자]\n하나")
    FileNotifier(path).send("[모의투자]\n둘")

    text = path.read_text(encoding="utf-8")
    assert "하나" in text and "둘" in text


def test_over_the_cap_is_warned_but_still_ordered(sessions: sessionmaker[Session]) -> None:
    notifier = ListNotifier()
    broker = FakeBroker()
    repository = OrderRepository(sessions)
    alerts = Alerts(notifier, "paper", 20_000)
    buy = BuyService(broker, repository, "paper", alerts, lambda m: None, now=lambda: MARKET_OPEN)

    buy.place_buy("069500", 30_000, "k")

    assert notifier.sent[0].splitlines()[:3] == [
        "[모의투자]",
        "⚠️ 예상 주문 금액 30,000원이 1회 상한 20,000원을 넘습니다",
        "매수 직전",
    ]
    assert len(broker.orders) == 1


def test_plan_alert_warns_only_above_the_cap() -> None:
    notifier = ListNotifier()
    alerts = Alerts(notifier, "paper", 100)

    alerts.send("계획", 100)
    alerts.send("계획", 101)

    assert ["상한" in text for text in notifier.sent] == [False, True]


def test_long_line_is_split_not_dropped() -> None:
    text = "x" * 5000 + "\n끝"

    chunks = _chunks(text)

    assert "".join(chunks) == text
    assert all(len(chunk) <= TELEGRAM_MAX_TEXT_LENGTH for chunk in chunks)


def test_live_query_only_mode_refuses_orders_before_anything_is_sent(
    sessions: sessionmaker[Session],
) -> None:
    notifier = ListNotifier()
    broker = FakeBroker()
    repository = OrderRepository(sessions)
    alerts = Alerts(notifier, "live", 5_000_000, orders_enabled=False)
    buy = BuyService(
        broker, repository, "live", alerts, lambda moment: None, now=lambda: MARKET_OPEN
    )

    with pytest.raises(TradeError, match="실전 주문이 꺼져 있습니다"):
        buy.place_buy("069500", 30_000, "k")

    assert notifier.sent == []
    assert broker.orders == {}
    assert repository.list_recent(10) == []
