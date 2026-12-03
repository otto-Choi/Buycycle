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
from buycycle.core.calendar import MarketCalendar
from buycycle.core.db.repository import BuyOrderRecord, BuyOrderRepository
from buycycle.core.notify.models import Notifier, NotifyError
from buycycle.core.rebalance.quantity import shares_for_amount
from buycycle.services.messages import compose, won
from buycycle.services.trading_hours import KST, is_order_window

STOCK_CODE_PATTERN = re.compile(r"^[0-9A-Z]{6}$")


class OrderStatus(StrEnum):
    ORDERING = "ordering"
    SUBMITTED = "submitted"
    PARTIAL = "partial"
    FILLED = "filled"
    REJECTED = "rejected"
    UNKNOWN = "unknown"
    CANCELED = "canceled"


STATUS_LABELS = {
    OrderStatus.ORDERING: "주문 중",
    OrderStatus.SUBMITTED: "접수(미체결)",
    OrderStatus.PARTIAL: "부분 체결",
    OrderStatus.FILLED: "체결 완료",
    OrderStatus.REJECTED: "거부",
    OrderStatus.UNKNOWN: "확인 필요",
    OrderStatus.CANCELED: "취소 완료",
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
    canceled_quantity: int
    message: str | None
    can_check_fill: bool
    can_cancel: bool
    reorder_quantity: int


def _view(record: BuyOrderRecord) -> BuyOrderView:
    status = OrderStatus(record.status)
    open_quantity = record.quantity - record.filled_quantity - record.canceled_quantity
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
        canceled_quantity=record.canceled_quantity,
        message=record.message,
        can_check_fill=status in CHECKABLE_STATUSES and record.order_no is not None,
        can_cancel=status in CHECKABLE_STATUSES
        and record.order_no is not None
        and open_quantity > 0,
        reorder_quantity=record.canceled_quantity if status == OrderStatus.CANCELED else 0,
    )


def _status_from_fill(fill: OrderFill) -> OrderStatus:
    if fill.filled_quantity >= fill.ordered_quantity > 0:
        return OrderStatus.FILLED
    if fill.canceled_quantity > 0 and fill.is_closed:
        return OrderStatus.CANCELED
    if fill.filled_quantity > 0:
        return OrderStatus.PARTIAL
    if fill.rejected_quantity > 0:
        return OrderStatus.REJECTED
    return OrderStatus.SUBMITTED


def _fill_message(fill: OrderFill, requested_amount: int) -> str:
    notes = []
    if fill.open_quantity:
        notes.append(f"미체결 {fill.open_quantity}주")
    if fill.canceled_quantity:
        notes.append(f"취소 {fill.canceled_quantity}주")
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
        calendar: MarketCalendar,
        notifier: Notifier,
        now: Callable[[], datetime] = _now_kst,
    ) -> None:
        self._broker = broker
        self._orders = orders
        self.mode = mode
        self._backup = backup
        self._calendar = calendar
        self._notifier = notifier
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
        if not is_order_window(now, self._calendar):
            raise BuyError("주문은 영업일 9시 30분부터 15시까지만 낼 수 있습니다")

        quote = self.quote(stock_code, amount)
        if quote.quantity < 1:
            raise BuyError(f"{quote.amount:,}원으로는 1주({quote.price:,}원)도 살 수 없습니다")
        if quote.estimated_cost > amount:
            raise BuyError("주문 금액이 입력 금액을 넘어 주문하지 않았습니다")

        self._notify_or_raise(
            "곧 주문합니다",
            [
                f"{quote.stock_code} {quote.quantity}주 시장가 매수",
                f"조회가 {won(quote.price)}, 예상 금액 {won(quote.estimated_cost)}",
            ],
        )
        self._backup(now)
        return self._submit(request_key, quote.stock_code, amount, quote.price, quote.quantity)

    def _submit(
        self, request_key: str, stock_code: str, amount: int, price: int, quantity: int
    ) -> BuyOrderView:
        now = self._now()
        record = self._orders.create(
            request_key=request_key,
            mode=self.mode,
            stock_code=stock_code,
            requested_amount=amount,
            quoted_price=price,
            quantity=quantity,
            status=OrderStatus.ORDERING,
            now=now,
        )
        try:
            ack = self._broker.buy_market(stock_code, quantity)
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
                record.id,
                now=self._now(),
                status=OrderStatus.SUBMITTED,
                order_no=ack.order_no,
                org_no=ack.org_no,
            )
        self._notify_quietly("주문 결과", [_order_line(_view(record))])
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
        previous_status = record.status
        record = self._orders.update(
            record.id,
            now=self._now(),
            status=_status_from_fill(fill),
            filled_quantity=fill.filled_quantity,
            filled_amount=fill.filled_amount,
            canceled_quantity=fill.canceled_quantity,
            org_no=fill.org_no or None,
            message=_fill_message(fill, record.requested_amount),
        )
        view = _view(record)
        if record.status != previous_status:
            self._notify_quietly("체결 확인", [_order_line(view)])
        return view

    def cancel_unfilled(self, order_id: int) -> BuyOrderView:
        record = self._orders.get(order_id)
        if record is None:
            raise BuyError(f"주문 {order_id}번을 찾을 수 없습니다")
        view = _view(record)
        if not view.can_cancel or record.order_no is None:
            raise BuyError(f"주문 {order_id}번은 취소할 미체결 수량이 없습니다")
        try:
            self._broker.cancel_order(record.order_no, record.org_no or "")
        except BrokerError as error:
            raise BuyError(f"미체결 취소 실패: {error}") from error
        return self.refresh_fill(order_id)

    def reorder_canceled(self, order_id: int) -> BuyOrderView:
        record = self._orders.get(order_id)
        if record is None:
            raise BuyError(f"주문 {order_id}번을 찾을 수 없습니다")
        quantity = _view(record).reorder_quantity
        if quantity < 1:
            raise BuyError(f"주문 {order_id}번은 다시 주문할 수량이 없습니다")
        request_key = f"reorder-{order_id}"
        existing = self._orders.find_by_request_key(request_key)
        if existing is not None:
            return _view(existing)
        now = self._now()
        if not is_order_window(now, self._calendar):
            raise BuyError("주문은 영업일 9시 30분부터 15시까지만 낼 수 있습니다")
        try:
            price = self._broker.get_price(record.stock_code)
        except BrokerError as error:
            raise BuyError(f"시세 조회 실패: {error}") from error
        budget = record.requested_amount - record.filled_amount
        if quantity * price > budget:
            quantity = shares_for_amount(max(budget, 0), price)
        if quantity < 1:
            raise BuyError("남은 금액으로는 1주도 살 수 없습니다")
        self._notify_or_raise(
            "곧 재주문합니다",
            [f"{record.stock_code} {quantity}주 시장가 매수 (주문 {order_id}번의 취소 수량)"],
        )
        self._backup(now)
        return self._submit(request_key, record.stock_code, budget, price, quantity)

    def _notify_or_raise(self, title: str, lines: list[str]) -> None:
        try:
            self._notifier.send(compose(self.mode, title, lines))
        except NotifyError as error:
            raise BuyError(f"알림을 보내지 못해 주문하지 않았습니다: {error}") from error

    def _notify_quietly(self, title: str, lines: list[str]) -> None:
        try:
            self._notifier.send(compose(self.mode, title, lines))
        except NotifyError:
            return

    def list_orders(self) -> list[BuyOrderView]:
        return [_view(record) for record in self._orders.list_recent()]


def _order_line(view: BuyOrderView) -> str:
    line = f"주문 {view.id}번 {view.stock_code} {view.quantity}주: {view.status_label}"
    if view.filled_quantity:
        line += f", 체결 {view.filled_quantity}주 {won(view.filled_amount)}"
    if view.message:
        line += f" ({view.message})"
    return line


def _normalize_code(stock_code: str) -> str:
    code = stock_code.strip().upper()
    if not STOCK_CODE_PATTERN.match(code):
        raise BuyError("종목코드는 6자리로 입력해 주세요 (예: 069500)")
    return code
