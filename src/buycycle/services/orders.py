import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from buycycle.core.broker.models import (
    Broker,
    BrokerError,
    OrderAck,
    OrderFill,
    OrderRejectedError,
)
from buycycle.core.db.repository import OrderRecord, OrderRepository
from buycycle.services.trading_hours import KST, is_order_window

STOCK_CODE_PATTERN = re.compile(r"^[0-9A-Z]{6}$")


class TradeError(Exception):
    pass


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


SIDE_LABELS = {Side.BUY: "매수", Side.SELL: "매도"}
STATUS_LABELS = {
    OrderStatus.ORDERING: "주문 중",
    OrderStatus.SUBMITTED: "접수(미체결)",
    OrderStatus.PARTIAL: "부분 체결",
    OrderStatus.FILLED: "체결 완료",
    OrderStatus.REJECTED: "거부",
    OrderStatus.UNKNOWN: "확인 필요",
}
CHECKABLE_STATUSES = frozenset({OrderStatus.SUBMITTED, OrderStatus.PARTIAL})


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
    status: str
    status_label: str
    filled_quantity: int
    filled_amount: int
    message: str | None
    can_check_fill: bool


def view(record: OrderRecord) -> OrderView:
    status = OrderStatus(record.status)
    side = Side(record.side)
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
        status=status.value,
        status_label=STATUS_LABELS[status],
        filled_quantity=record.filled_quantity,
        filled_amount=record.filled_amount,
        message=record.message,
        can_check_fill=status in CHECKABLE_STATUSES and record.order_no is not None,
    )


def normalize_code(stock_code: str) -> str:
    code = stock_code.strip().upper()
    if not STOCK_CODE_PATTERN.match(code):
        raise TradeError("종목코드는 6자리로 입력해 주세요 (예: 069500)")
    return code


def ensure_order_window(now: datetime) -> None:
    if not is_order_window(now):
        raise TradeError("주문은 평일 9시 30분부터 15시까지만 낼 수 있습니다")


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
        record = orders.update(
            record.id, now=now(), status=OrderStatus.REJECTED, message=str(error)
        )
    except BrokerError as error:
        record = orders.update(
            record.id,
            now=now(),
            status=OrderStatus.UNKNOWN,
            message=f"{error}. 재주문하지 않습니다. 증권사 앱에서 주문 내역을 확인해 주세요",
        )
    else:
        record = orders.update(
            record.id, now=now(), status=OrderStatus.SUBMITTED, order_no=ack.order_no
        )
    return view(record)


def _status_from_fill(fill: OrderFill) -> OrderStatus:
    if fill.filled_quantity >= fill.ordered_quantity > 0:
        return OrderStatus.FILLED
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
        self, broker: Broker, orders: OrderRepository, now: Callable[[], datetime] = now_kst
    ) -> None:
        self._broker = broker
        self._orders = orders
        self._now = now

    def refresh_fill(self, order_id: int) -> OrderView:
        record = self._orders.get(order_id)
        if record is None:
            raise TradeError(f"주문 {order_id}번을 찾을 수 없습니다")
        if record.order_no is None:
            return view(record)
        try:
            fill = self._broker.get_fill(record.order_no, record.created_at.astimezone(KST).date())
        except BrokerError as error:
            raise TradeError(f"체결 조회 실패: {error}") from error
        if fill is None:
            record = self._orders.update(
                record.id, now=self._now(), message="체결 내역에서 아직 주문을 찾지 못했습니다"
            )
            return view(record)
        record = self._orders.update(
            record.id,
            now=self._now(),
            status=_status_from_fill(fill),
            filled_quantity=fill.filled_quantity,
            filled_amount=fill.filled_amount,
            message=_fill_message(fill, record),
        )
        return view(record)

    def list_orders(self) -> list[OrderView]:
        return [view(record) for record in self._orders.list_recent()]
