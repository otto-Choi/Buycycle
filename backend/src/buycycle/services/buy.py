import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from buycycle.config import TradingMode
from buycycle.core.broker.models import (
    Broker,
    BrokerError,
    OrderFill,
    OrderRejectedError,
)
from buycycle.core.db.repository import BuyOrderRecord, BuyOrderRepository
from buycycle.core.rebalance.quantity import shares_for_amount
from buycycle.services.trading_hours import KST, is_order_window

STOCK_CODE_PATTERN = re.compile(r"^[0-9A-Z]{6}$")


class OrderStatus(StrEnum):
    ORDERING = "ordering"
    SUBMITTED = "submitted"
    PARTIAL = "partial"
    FILLED = "filled"
    REJECTED = "rejected"
    UNKNOWN = "unknown"


STATUS_LABELS = {
    OrderStatus.ORDERING: "주문 중",
    OrderStatus.SUBMITTED: "접수(미체결)",
    OrderStatus.PARTIAL: "부분 체결",
    OrderStatus.FILLED: "체결 완료",
    OrderStatus.REJECTED: "거부",
    OrderStatus.UNKNOWN: "확인 필요",
}

CHECKABLE_STATUSES = frozenset({OrderStatus.SUBMITTED, OrderStatus.PARTIAL})


class BuyError(Exception):
    pass


@dataclass(frozen=True)
class Quote:
    stock_code: str
    amount: int
    price: int
    quantity: int
    estimated_cost: int
    leftover: int


@dataclass(frozen=True)
class BuyOrderView:
    id: int
    created_at: datetime
    mode: str
    stock_code: str
    requested_amount: int
    quoted_price: int
    quantity: int
    order_no: str | None
    status: str
    status_label: str
    filled_quantity: int
    filled_amount: int
    message: str | None
    can_check_fill: bool


def _view(record: BuyOrderRecord) -> BuyOrderView:
    status = OrderStatus(record.status)
    return BuyOrderView(
        id=record.id,
        created_at=record.created_at.astimezone(KST),
        mode=record.mode,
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


def _status_from_fill(fill: OrderFill) -> OrderStatus:
    if fill.filled_quantity >= fill.ordered_quantity > 0:
        return OrderStatus.FILLED
    if fill.filled_quantity > 0:
        return OrderStatus.PARTIAL
    if fill.rejected_quantity > 0:
        return OrderStatus.REJECTED
    return OrderStatus.SUBMITTED


def _fill_message(fill: OrderFill, requested_amount: int) -> str:
    notes = []
    if fill.remaining_quantity:
        notes.append(f"미체결 {fill.remaining_quantity}주")
    if fill.filled_amount > requested_amount:
        notes.append(f"입력 금액보다 {fill.filled_amount - requested_amount:,}원 많이 체결")
    return ", ".join(notes)


def _now_kst() -> datetime:
    return datetime.now(KST)


class BuyService:
    def __init__(
        self,
        broker: Broker,
        orders: BuyOrderRepository,
        mode: TradingMode,
        backup: Callable[[datetime], object],
        now: Callable[[], datetime] = _now_kst,
    ) -> None:
        self._broker = broker
        self._orders = orders
        self.mode = mode
        self._backup = backup
        self._now = now

    def quote(self, stock_code: str, amount: int) -> Quote:
        code = _normalize_code(stock_code)
        if amount <= 0:
            raise BuyError("매수 금액은 0원보다 커야 합니다")
        try:
            price = self._broker.get_price(code)
        except BrokerError as error:
            raise BuyError(f"시세 조회 실패: {error}") from error
        quantity = shares_for_amount(amount, price)
        cost = quantity * price
        return Quote(code, amount, price, quantity, cost, amount - cost)

    def place_buy(self, stock_code: str, amount: int, request_key: str) -> BuyOrderView:
        existing = self._orders.find_by_request_key(request_key)
        if existing is not None:
            return _view(existing)

        now = self._now()
        if not is_order_window(now):
            raise BuyError("주문은 평일 9시 30분부터 15시까지만 낼 수 있습니다")

        quote = self.quote(stock_code, amount)
        if quote.quantity < 1:
            raise BuyError(f"{quote.amount:,}원으로는 1주({quote.price:,}원)도 살 수 없습니다")
        if quote.estimated_cost > amount:
            raise BuyError("주문 금액이 입력 금액을 넘어 주문하지 않았습니다")

        self._backup(now)
        record = self._orders.create(
            request_key=request_key,
            mode=self.mode,
            stock_code=quote.stock_code,
            requested_amount=amount,
            quoted_price=quote.price,
            quantity=quote.quantity,
            status=OrderStatus.ORDERING,
            now=now,
        )
        try:
            ack = self._broker.buy_market(quote.stock_code, quote.quantity)
        except OrderRejectedError as error:
            record = self._orders.update(
                record.id, now=self._now(), status=OrderStatus.REJECTED, message=str(error)
            )
        except BrokerError as error:
            record = self._orders.update(
                record.id,
                now=self._now(),
                status=OrderStatus.UNKNOWN,
                message=f"{error}. 재주문하지 않습니다. 증권사 앱에서 주문 내역을 확인해 주세요",
            )
        else:
            record = self._orders.update(
                record.id, now=self._now(), status=OrderStatus.SUBMITTED, order_no=ack.order_no
            )
        return _view(record)

    def refresh_fill(self, order_id: int) -> BuyOrderView:
        record = self._orders.get(order_id)
        if record is None:
            raise BuyError(f"주문 {order_id}번을 찾을 수 없습니다")
        if record.order_no is None:
            return _view(record)
        try:
            fill = self._broker.get_fill(record.order_no, record.created_at.astimezone(KST).date())
        except BrokerError as error:
            raise BuyError(f"체결 조회 실패: {error}") from error
        if fill is None:
            record = self._orders.update(
                record.id, now=self._now(), message="체결 내역에서 아직 주문을 찾지 못했습니다"
            )
            return _view(record)
        record = self._orders.update(
            record.id,
            now=self._now(),
            status=_status_from_fill(fill),
            filled_quantity=fill.filled_quantity,
            filled_amount=fill.filled_amount,
            message=_fill_message(fill, record.requested_amount),
        )
        return _view(record)

    def list_orders(self) -> list[BuyOrderView]:
        return [_view(record) for record in self._orders.list_recent()]


def _normalize_code(stock_code: str) -> str:
    code = stock_code.strip().upper()
    if not STOCK_CODE_PATTERN.match(code):
        raise BuyError("종목코드는 6자리로 입력해 주세요 (예: 069500)")
    return code
