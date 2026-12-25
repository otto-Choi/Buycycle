import logging
import re
from collections.abc import Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from typing import assert_never

from buycycle.config import TradingMode
from buycycle.core.broker.models import (
    LIVE_ORDERS_OFF_TEXT,
    Broker,
    BrokerError,
    OrderAck,
    OrderFill,
    OrderRejectedError,
)
from buycycle.core.db.repository import OrderRecord, OrderRepository
from buycycle.core.notify import Notifier, NotifyError
from buycycle.services.trading_hours import (
    KST,
    NEW_YEAR_ORDER_TEXT,
    ORDER_WINDOW_TEXT,
    is_order_window,
)

log = logging.getLogger(__name__)

STOCK_CODE_PATTERN = re.compile(r"[0-9A-Z]{6}")


class TradeError(Exception):
    pass


class InsufficientCashError(TradeError):
    pass


def describe_error(error: Exception) -> str:
    if isinstance(error, TradeError):
        return str(error)
    return f"예상하지 못한 오류 {type(error).__name__}: {error}"


class Side(StrEnum):
    BUY = "buy"
    SELL = "sell"


class OrderStatus(StrEnum):
    ORDERING = "ordering"
    SUBMITTED = "submitted"
    PARTIAL = "partial"
    FILLED = "filled"
    REJECTED = "rejected"
    UNKNOWN = "unknown"
    CANCELLED = "cancelled"
    NOT_PLACED = "not_placed"


SIDE_LABELS = {Side.BUY: "매수", Side.SELL: "매도"}
STATUS_LABELS = {
    OrderStatus.ORDERING: "주문 중",
    OrderStatus.SUBMITTED: "접수(미체결)",
    OrderStatus.PARTIAL: "부분 체결",
    OrderStatus.FILLED: "체결 완료",
    OrderStatus.REJECTED: "거부",
    OrderStatus.UNKNOWN: "확인 필요",
    OrderStatus.CANCELLED: "미체결 취소",
    OrderStatus.NOT_PLACED: "주문 없음 확인",
}
MODE_HEADERS = {"paper": "[모의투자]", "live": "[실전투자]"}
STATUS_ICONS = {
    OrderStatus.ORDERING: "❓",
    OrderStatus.SUBMITTED: "⏳",
    OrderStatus.PARTIAL: "⚠️",
    OrderStatus.FILLED: "✅",
    OrderStatus.REJECTED: "❌",
    OrderStatus.UNKNOWN: "❓",
    OrderStatus.CANCELLED: "⚠️",
    OrderStatus.NOT_PLACED: "🚫",
}
UNKNOWN_GRACE = timedelta(seconds=25)
STALE_ORDERING = timedelta(minutes=2)
SEND_RESULTS = frozenset({OrderStatus.SUBMITTED, OrderStatus.REJECTED, OrderStatus.UNKNOWN})
RECONCILE_RESULTS = frozenset({OrderStatus.SUBMITTED, OrderStatus.NOT_PLACED})
FILL_RESULTS = frozenset(
    {
        OrderStatus.SUBMITTED,
        OrderStatus.PARTIAL,
        OrderStatus.FILLED,
        OrderStatus.CANCELLED,
        OrderStatus.REJECTED,
    }
)


class Recovery(StrEnum):
    FILL = "fill"
    RECONCILE = "reconcile"


@dataclass(frozen=True)
class Open:
    recovery: Recovery
    next: frozenset[OrderStatus]


@dataclass(frozen=True)
class Closed:
    reorderable: bool


def status_rule(status: OrderStatus) -> Open | Closed:
    match status:
        case OrderStatus.ORDERING:
            return Open(Recovery.RECONCILE, SEND_RESULTS | RECONCILE_RESULTS)
        case OrderStatus.UNKNOWN:
            return Open(Recovery.RECONCILE, RECONCILE_RESULTS)
        case OrderStatus.SUBMITTED | OrderStatus.PARTIAL:
            return Open(Recovery.FILL, FILL_RESULTS)
        case OrderStatus.CANCELLED | OrderStatus.NOT_PLACED:
            return Closed(reorderable=True)
        case OrderStatus.FILLED | OrderStatus.REJECTED:
            return Closed(reorderable=False)
        case _:
            assert_never(status)


def waits_for_fill(status: str) -> bool:
    rule = status_rule(OrderStatus(status))
    return isinstance(rule, Open) and rule.recovery is Recovery.FILL


@dataclass(frozen=True)
class OrderView:
    id: int
    created_at: datetime
    mode: str
    side: str
    side_label: str
    stock_code: str
    requested_amount: int | None
    quoted_price: int
    quantity: int
    order_no: str | None
    status: OrderStatus
    status_label: str
    filled_quantity: int
    filled_amount: int
    message: str | None
    can_check_fill: bool
    can_cancel: bool
    can_reorder: bool


def view(record: OrderRecord) -> OrderView:
    status = OrderStatus(record.status)
    side = Side(record.side)
    rule = status_rule(status)
    can_cancel = waits_for_fill(status) and record.order_no is not None
    can_check_fill = isinstance(rule, Open) and (
        rule.recovery is Recovery.RECONCILE or record.order_no is not None
    )
    return OrderView(
        id=record.id,
        created_at=record.created_at.astimezone(KST),
        mode=record.mode,
        side=side.value,
        side_label=SIDE_LABELS[side],
        stock_code=record.stock_code,
        requested_amount=record.requested_amount,
        quoted_price=record.quoted_price,
        quantity=record.quantity,
        order_no=record.order_no,
        status=status,
        status_label=STATUS_LABELS[status],
        filled_quantity=record.filled_quantity,
        filled_amount=record.filled_amount,
        message=record.message,
        can_check_fill=can_check_fill,
        can_cancel=can_cancel,
        can_reorder=isinstance(rule, Closed)
        and rule.reorderable
        and record.quantity > record.filled_quantity,
    )


def describe_order(order: OrderView) -> str:
    return (
        f"주문 {order.id}번: {order.side_label} {order.status_label} "
        f"({order.stock_code} {order.quantity}주, 주문번호 {order.order_no or '-'}, "
        f"체결 {order.filled_quantity}주 {order.filled_amount:,}원) {order.message or ''}"
    ).rstrip()


def order_line(order: OrderView) -> str:
    status = OrderStatus(order.status)
    if status is OrderStatus.FILLED:
        result = f"{order.quantity}주 체결 완료 {order.filled_amount:,}원"
    elif order.filled_quantity:
        result = (
            f"{order.quantity}주 중 {order.filled_quantity}주 체결 {order.filled_amount:,}원, "
            f"{order.status_label}"
        )
    else:
        result = f"{order.quantity}주 {order.status_label}"
    line = (
        f"{STATUS_ICONS[status]} {order.stock_code} {order.side_label} {result} (주문 {order.id}번)"
    )
    return f"{line}\n  {order.message}" if order.message else line


def orders_text(title: str, orders: Sequence[OrderView]) -> str:
    totals: dict[str, int] = {}
    for order in orders:
        totals[order.side_label] = totals.get(order.side_label, 0) + order.filled_amount
    summary = " · ".join(f"{side} {amount:,}원" for side, amount in totals.items())
    head = [title, f"체결 합계 {summary}"] if any(totals.values()) else [title]
    return "\n".join([*head, "", *(order_line(o) for o in orders)])


class Alerts:
    def __init__(
        self,
        notifier: Notifier,
        mode: TradingMode,
        max_amount: int,
        orders_enabled: bool = True,
    ) -> None:
        self._notifier = notifier
        self.orders_enabled = orders_enabled
        self._header = MODE_HEADERS[mode]
        self._max_amount = max_amount

    def send(self, text: str, amount: int | None = None) -> None:
        try:
            self._notifier.send(self._compose(text, amount))
        except NotifyError as error:
            raise TradeError(f"알림을 보내지 못했습니다: {error}") from error

    def before_order(self, text: str, amount: int) -> None:
        if not self.orders_enabled:
            raise TradeError(LIVE_ORDERS_OFF_TEXT)
        try:
            self.send(text, amount)
        except TradeError as error:
            raise TradeError(f"{error}. 주문하지 않았습니다") from error

    def after(self, text: str) -> None:
        try:
            self._notifier.send(self._compose(text, None))
        except NotifyError as error:
            log.warning("알림 전송 실패: %s", error)

    def _compose(self, text: str, amount: int | None) -> str:
        if amount is None or amount <= self._max_amount:
            return f"{self._header}\n{text}"
        return (
            f"{self._header}\n⚠️ 예상 주문 금액 {amount:,}원이 1회 상한 "
            f"{self._max_amount:,}원을 넘습니다\n{text}"
        )


def normalize_code(stock_code: str) -> str:
    code = stock_code.strip().upper()
    if not STOCK_CODE_PATTERN.fullmatch(code):
        raise TradeError("종목코드는 6자리로 입력해 주세요 (예: 069500)")
    return code


def ensure_order_window(now: datetime) -> None:
    try:
        open_now = is_order_window(now)
    except ValueError as error:
        raise TradeError(f"휴장일 확인 실패: {error}") from error
    if not open_now:
        raise TradeError(
            f"주문은 {ORDER_WINDOW_TEXT}만 낼 수 있습니다 (주말·휴장일 제외, {NEW_YEAR_ORDER_TEXT})"
        )


def now_kst() -> datetime:
    return datetime.now(KST)


@dataclass(frozen=True)
class NewOrder:
    request_key: str
    side: Side
    stock_code: str
    requested_amount: int | None
    quoted_price: int
    quantity: int


def set_status(
    orders: OrderRepository,
    record: OrderRecord,
    status: OrderStatus,
    now: datetime,
    *,
    order_no: str | None = None,
    filled_quantity: int | None = None,
    filled_amount: int | None = None,
    message: str | None = None,
) -> OrderRecord:
    rule = status_rule(OrderStatus(record.status))
    if status != record.status and (isinstance(rule, Closed) or status not in rule.next):
        raise TradeError(
            f"주문 {record.id}번 상태를 {record.status}에서 {status}로 바꿀 수 없습니다"
        )
    return orders.update(
        record.id,
        now=now,
        status=status,
        order_no=order_no,
        filled_quantity=filled_quantity,
        filled_amount=filled_amount,
        message=message,
    )


def buyable_quantity(broker: Broker, stock_code: str, quantity: int) -> int:
    try:
        return min(quantity, broker.get_max_buy_quantity(stock_code))
    except BrokerError:
        return quantity


def submit_order(
    orders: OrderRepository,
    mode: str,
    order: NewOrder,
    send: Callable[[str, int], OrderAck],
    now: Callable[[], datetime],
) -> OrderView:
    record = orders.create(
        request_key=order.request_key,
        mode=mode,
        side=order.side,
        stock_code=order.stock_code,
        requested_amount=order.requested_amount,
        quoted_price=order.quoted_price,
        quantity=order.quantity,
        status=OrderStatus.ORDERING,
        now=now(),
    )
    try:
        ack = send(order.stock_code, order.quantity)
    except OrderRejectedError as error:
        record = set_status(orders, record, OrderStatus.REJECTED, now(), message=str(error))
    except BrokerError as error:
        record = set_status(
            orders,
            record,
            OrderStatus.UNKNOWN,
            now(),
            message=f"{error}. 체결 확인 때 그날 주문 내역과 대조합니다",
        )
    else:
        record = set_status(orders, record, OrderStatus.SUBMITTED, now(), order_no=ack.order_no)
    return view(record)


def _status_from_fill(fill: OrderFill) -> OrderStatus:
    if fill.filled_quantity >= fill.ordered_quantity > 0:
        return OrderStatus.FILLED
    if fill.cancelled_quantity > 0 and fill.remaining_quantity == 0:
        return OrderStatus.CANCELLED
    if fill.filled_quantity > 0:
        return OrderStatus.PARTIAL
    if fill.rejected_quantity > 0:
        return OrderStatus.REJECTED
    return OrderStatus.SUBMITTED


def _fill_message(fill: OrderFill, record: OrderRecord) -> str:
    notes = []
    if fill.remaining_quantity:
        notes.append(f"미체결 {fill.remaining_quantity}주")
    budget = record.requested_amount
    if record.side == Side.BUY and budget is not None and fill.filled_amount > budget:
        notes.append(f"입력 금액보다 {fill.filled_amount - budget:,}원 많이 체결")
    return ", ".join(notes)


class OrderService:
    def __init__(
        self,
        broker: Broker,
        orders: OrderRepository,
        mode: TradingMode,
        alerts: Alerts,
        backup: Callable[[datetime], object],
        now: Callable[[], datetime] = now_kst,
    ) -> None:
        self._broker = broker
        self._orders = orders
        self.mode = mode
        self._alerts = alerts
        self._backup = backup
        self._now = now

    def refresh_fill(self, order_id: int) -> OrderView:
        record = self._record(order_id)
        rule = status_rule(OrderStatus(record.status))
        if isinstance(rule, Closed):
            return view(record)
        if rule.recovery is Recovery.RECONCILE:
            if self._is_sending(record):
                return view(record)
            return self._reconcile(record)
        if record.order_no is None:
            return view(record)
        fill = self._fill(record)
        if fill is None:
            record = self._orders.update(
                record.id, now=self._now(), message="체결 내역에서 아직 주문을 찾지 못했습니다"
            )
            return view(record)
        updated = view(
            set_status(
                self._orders,
                record,
                _status_from_fill(fill),
                self._now(),
                filled_quantity=fill.filled_quantity,
                filled_amount=fill.filled_amount,
                message=_fill_message(fill, record),
            )
        )
        if updated.status != record.status:
            self._alerts.after(f"체결 상태 변경\n{order_line(updated)}")
        return updated

    def cancel(self, order_id: int) -> OrderView:
        record = self._record(order_id)
        if not view(record).can_cancel or record.order_no is None:
            raise TradeError(f"주문 {order_id}번은 취소할 미체결 주문이 아닙니다")
        ensure_order_window(self._now())
        fill = self._fill(record)
        if fill is None or fill.remaining_quantity == 0:
            return self.refresh_fill(order_id)
        try:
            self._broker.cancel_order(record.order_no, fill.branch_no)
        except BrokerError as error:
            raise TradeError(
                f"취소 실패: {error}. 증권사 앱에서 주문 {record.order_no}의 상태를 확인해 주세요"
            ) from error
        return self.refresh_fill(order_id)

    def reorder(self, order_id: int) -> OrderView:
        record = self._record(order_id)
        request_key = f"reorder-{order_id}"
        existing = self._orders.find_by_request_key(request_key)
        if existing is not None:
            return view(existing)
        if not view(record).can_reorder:
            raise TradeError(
                f"주문 {order_id}번은 취소가 확인된 미체결 수량이 없어 재주문할 수 없습니다"
            )
        now = self._now()
        ensure_order_window(now)
        try:
            price = self._broker.get_price(record.stock_code)
        except BrokerError as error:
            raise TradeError(f"시세 조회 실패: {error}") from error
        side = Side(record.side)
        quantity = record.quantity - record.filled_quantity
        budget = None
        if side is Side.BUY and record.requested_amount is not None:
            budget = record.requested_amount - record.filled_amount
            quantity = min(quantity, max(budget, 0) // price)
        if quantity < 1:
            raise TradeError(f"남은 금액 {budget or 0:,}원으로는 1주({price:,}원)도 살 수 없습니다")
        order = NewOrder(request_key, side, record.stock_code, budget, price, quantity)
        self._alerts.before_order(
            f"재주문 직전 (주문 {order_id}번의 취소 수량)\n"
            f"{SIDE_LABELS[side]} {record.stock_code} {quantity}주 시장가, 조회가 {price:,}원",
            quantity * price,
        )
        self._backup(now)
        send = self._broker.buy_market if side is Side.BUY else self._broker.sell_market
        placed = submit_order(self._orders, self.mode, order, send, self._now)
        self._alerts.after(orders_text("재주문 결과", [placed]))
        return placed

    def _is_sending(self, record: OrderRecord) -> bool:
        return (
            record.status == OrderStatus.ORDERING
            and self._now() - record.created_at < STALE_ORDERING
        )

    def _reconcile(self, record: OrderRecord) -> OrderView:
        day = record.created_at.astimezone(KST).replace(hour=0, minute=0, second=0, microsecond=0)
        try:
            found = self._broker.find_orders(
                day.date(),
                record.stock_code,
                buy=record.side == Side.BUY,
            )
        except BrokerError as error:
            raise TradeError(f"주문 내역 조회 실패: {error}") from error
        same_day = self._orders.list_created_between(day, day + timedelta(days=1))
        known = {r.order_no.lstrip("0") for r in same_day if r.order_no}
        matches = [
            no for no, qty in found if qty == record.quantity and no.lstrip("0") not in known
        ]
        waiting = [
            r
            for r in same_day
            if r.order_no is None
            and (r.stock_code, r.side, r.quantity)
            == (record.stock_code, record.side, record.quantity)
            and isinstance(status_rule(OrderStatus(r.status)), Open)
        ]
        if matches and any(self._is_sending(r) for r in waiting):
            return view(record)
        if len(matches) > len(waiting):
            return view(
                set_status(
                    self._orders,
                    record,
                    OrderStatus.UNKNOWN,
                    self._now(),
                    message=f"종목과 수량이 같은 주문이 여럿이라({', '.join(matches)}) "
                    "어느 것인지 알 수 없습니다. 증권사 앱에서 확인해 주세요",
                )
            )
        if matches:
            set_status(
                self._orders,
                record,
                OrderStatus.SUBMITTED,
                self._now(),
                order_no=matches[0],
                message="응답이 끊겼지만 주문 내역에서 찾았습니다",
            )
            return self.refresh_fill(record.id)
        if self._now() - record.created_at < UNKNOWN_GRACE:
            return view(record)
        updated = view(
            set_status(
                self._orders,
                record,
                OrderStatus.NOT_PLACED,
                self._now(),
                message="주문 내역에 없어 증권사에 닿지 않은 주문으로 봅니다. 재주문할 수 있습니다",
            )
        )
        self._alerts.after(f"체결 상태 변경\n{order_line(updated)}")
        return updated

    def refresh_orders(self, request_key_prefix: str) -> list[OrderView]:
        return [self.refresh_fill(record.id) for record in self._with_reorders(request_key_prefix)]

    def order_count(self, request_key_prefix: str) -> int:
        return len(self._orders.find_by_request_key_prefix(request_key_prefix))

    def may_have_traded(self, request_key_prefix: str) -> bool:
        return any(
            record.filled_quantity > 0 or isinstance(status_rule(OrderStatus(record.status)), Open)
            for record in self._with_reorders(request_key_prefix)
        )

    def bought_codes(self, request_key_prefix: str) -> frozenset[str]:
        return frozenset(
            record.stock_code
            for record in self._with_reorders(request_key_prefix)
            if record.side == Side.BUY and record.filled_quantity > 0
        )

    def chains(self, request_key_prefix: str) -> list[list[OrderView]]:
        chains = []
        for record in self._orders.find_by_request_key_prefix(request_key_prefix):
            chain = [record]
            while (
                reorder := self._orders.find_by_request_key(f"reorder-{chain[-1].id}")
            ) is not None:
                chain.append(reorder)
            chains.append([view(r) for r in chain])
        return chains

    def _with_reorders(self, request_key_prefix: str) -> list[OrderRecord]:
        records = self._orders.find_by_request_key_prefix(request_key_prefix)
        for record in records:
            if (reorder := self._orders.find_by_request_key(f"reorder-{record.id}")) is not None:
                records.append(reorder)
        return records

    def list_orders(self) -> list[OrderView]:
        for record in self._orders.list_recent():
            if isinstance(status_rule(OrderStatus(record.status)), Open):
                with suppress(TradeError):
                    self.refresh_fill(record.id)
        records = self._orders.list_recent()
        keys = {record.request_key for record in records}
        return [
            replace(view(record), can_reorder=False)
            if f"reorder-{record.id}" in keys
            else view(record)
            for record in records
        ]

    def _record(self, order_id: int) -> OrderRecord:
        record = self._orders.get(order_id)
        if record is None:
            raise TradeError(f"주문 {order_id}번을 찾을 수 없습니다")
        return record

    def _fill(self, record: OrderRecord) -> OrderFill | None:
        assert record.order_no is not None
        try:
            return self._broker.get_fill(record.order_no, record.created_at.astimezone(KST).date())
        except BrokerError as error:
            raise TradeError(f"체결 조회 실패: {error}") from error
