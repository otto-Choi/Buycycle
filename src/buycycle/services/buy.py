from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from buycycle.config import TradingMode
from buycycle.core.broker.models import Broker, BrokerError
from buycycle.core.db.repository import OrderRepository
from buycycle.core.rebalance.quantity import shares_for_amount
from buycycle.services.orders import (
    Alerts,
    NewOrder,
    OrderView,
    Side,
    TradeError,
    buyable_quantity,
    ensure_order_window,
    normalize_code,
    now_kst,
    orders_text,
    submit_order,
    view,
)


@dataclass(frozen=True)
class Quote:
    stock_code: str
    amount: int
    price: int
    quantity: int
    estimated_cost: int
    leftover: int


class BuyService:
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

    def quote(self, stock_code: str, amount: int) -> Quote:
        code = normalize_code(stock_code)
        if amount <= 0:
            raise TradeError("매수 금액은 0원보다 커야 합니다")
        try:
            price = self._broker.get_price(code)
        except BrokerError as error:
            raise TradeError(f"시세 조회 실패: {error}") from error
        quantity = shares_for_amount(amount, price)
        cost = quantity * price
        return Quote(code, amount, price, quantity, cost, amount - cost)

    def place_buy(self, stock_code: str, amount: int, request_key: str) -> OrderView:
        existing = self._orders.find_by_request_key(request_key)
        if existing is not None:
            return view(existing)

        now = self._now()
        ensure_order_window(now)

        quote = self.quote(stock_code, amount)
        if quote.quantity < 1:
            raise TradeError(f"{quote.amount:,}원으로는 1주({quote.price:,}원)도 살 수 없습니다")
        if quote.estimated_cost > amount:
            raise TradeError("주문 금액이 입력 금액을 넘어 주문하지 않았습니다")
        quantity = buyable_quantity(self._broker, quote.stock_code, quote.quantity)
        if quantity < 1:
            raise TradeError(f"{quote.stock_code}: 주문가능 수량이 0주라 주문하지 않았습니다")
        cut = (
            f" (주문가능 수량에 맞춰 {quote.quantity}주에서 줄임)"
            if quantity < quote.quantity
            else ""
        )

        self._alerts.before_order(
            f"매수 직전\n{quote.stock_code} {quantity}주 시장가, 조회가 {quote.price:,}원, "
            f"예상 {quantity * quote.price:,}원 (입력 {amount:,}원){cut}",
            quantity * quote.price,
        )
        self._backup(now)
        order = NewOrder(request_key, Side.BUY, quote.stock_code, amount, quote.price, quantity)
        placed = submit_order(self._orders, self.mode, order, self._broker.buy_market, self._now)
        self._alerts.after(orders_text("매수 결과", [placed]))
        return placed
