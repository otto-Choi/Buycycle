from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime

from buycycle.config import TradingMode
from buycycle.core.broker.models import Balance, Broker, BrokerError, Holding
from buycycle.core.db.repository import OrderRepository
from buycycle.core.rebalance.quantity import Position, sell_all, shares_for_amount
from buycycle.services.orders import (
    Alerts,
    NewOrder,
    OrderView,
    Side,
    TradeError,
    ensure_order_window,
    normalize_code,
    now_kst,
    orders_text,
    submit_order,
    view,
)


@dataclass(frozen=True)
class SellQuote:
    stock_code: str
    name: str
    price: int
    quantity: int
    sellable_quantity: int
    estimated_amount: int
    requested_amount: int | None


@dataclass(frozen=True)
class SellLine:
    stock_code: str
    name: str
    held_quantity: int
    sellable_quantity: int
    price: int
    quantity: int
    estimated_amount: int


@dataclass(frozen=True)
class SellPlan:
    lines: tuple[SellLine, ...]
    confirmation: str


def confirmation_of(quantities: Mapping[str, int]) -> str:
    return ",".join(f"{code}={quantity}" for code, quantity in sorted(quantities.items()))


class SellService:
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

    def quote(
        self, stock_code: str, *, quantity: int | None = None, amount: int | None = None
    ) -> SellQuote:
        code = normalize_code(stock_code)
        if (quantity is None) == (amount is None):
            raise TradeError("매도 수량과 금액 중 하나만 입력해 주세요")
        if (quantity or amount or 0) <= 0:
            raise TradeError("매도 수량이나 금액은 0보다 커야 합니다")
        holding = next((h for h in self._balance().holdings if h.stock_code == code), None)
        if holding is None:
            raise TradeError(f"{code}: 보유하지 않은 종목입니다")
        price = holding.price if holding.price > 0 else self._price(code)
        shares = quantity if quantity is not None else shares_for_amount(amount or 0, price)
        if shares < 1:
            raise TradeError(f"{amount:,}원으로는 1주({price:,}원)도 팔 수 없습니다")
        if shares > holding.sellable_quantity:
            raise TradeError(
                f"{code}: 매도가능수량 {holding.sellable_quantity}주보다 많이 팔 수 없습니다"
            )
        return SellQuote(
            code, holding.name, price, shares, holding.sellable_quantity, shares * price, amount
        )

    def place_sell(
        self,
        stock_code: str,
        request_key: str,
        *,
        quantity: int | None = None,
        amount: int | None = None,
    ) -> OrderView:
        existing = self._orders.find_by_request_key(request_key)
        if existing is not None:
            return view(existing)
        now = self._now()
        ensure_order_window(now)
        quote = self.quote(stock_code, quantity=quantity, amount=amount)
        self._alerts.before_order(
            f"매도 직전\n{quote.stock_code} {quote.quantity}주 시장가, 조회가 {quote.price:,}원, "
            f"예상 {quote.estimated_amount:,}원",
            quote.estimated_amount,
        )
        self._backup(now)
        order = NewOrder(
            request_key,
            Side.SELL,
            quote.stock_code,
            quote.requested_amount,
            quote.price,
            quote.quantity,
        )
        placed = submit_order(self._orders, self.mode, order, self._broker.sell_market, self._now)
        self._alerts.after(orders_text("매도 결과", [placed]))
        return placed

    def plan_all(self) -> SellPlan:
        balance = self._balance()
        positions = {
            h.stock_code: Position(h.quantity, h.price, h.sellable_quantity)
            for h in balance.holdings
        }
        quantities = sell_all(positions)
        by_code = {h.stock_code: h for h in balance.holdings}
        lines = tuple(_line(by_code[code], qty) for code, qty in sorted(quantities.items()))
        return SellPlan(lines, confirmation_of(quantities))

    def place_all(self, confirmation: str, request_key: str) -> list[OrderView]:
        done = self._orders.find_by_request_key_prefix(f"{request_key}:")
        if done:
            return [view(record) for record in done]
        now = self._now()
        ensure_order_window(now)
        plan = self.plan_all()
        if not plan.lines:
            raise TradeError("팔 종목이 없습니다")
        if plan.confirmation != confirmation:
            raise TradeError(
                "확인한 목록과 지금 잔고로 계산한 목록이 달라 주문하지 않았습니다. "
                f"목록을 다시 확인해 주세요 (확인: {confirmation}, 현재: {plan.confirmation})"
            )
        self._alerts.before_order(
            "전량 매도 직전\n"
            + "\n".join(
                f"{line.stock_code} {line.quantity}주 시장가, 예상 {line.estimated_amount:,}원"
                for line in plan.lines
            ),
            sum(line.estimated_amount for line in plan.lines),
        )
        self._backup(now)
        placed = [
            submit_order(
                self._orders,
                self.mode,
                NewOrder(
                    f"{request_key}:{line.stock_code}",
                    Side.SELL,
                    line.stock_code,
                    None,
                    line.price,
                    line.quantity,
                ),
                self._broker.sell_market,
                self._now,
            )
            for line in plan.lines
        ]
        self._alerts.after(orders_text("전량 매도 결과", placed))
        return placed

    def _balance(self) -> Balance:
        try:
            return self._broker.get_balance()
        except BrokerError as error:
            raise TradeError(f"잔고 조회 실패: {error}") from error

    def _price(self, code: str) -> int:
        try:
            return self._broker.get_price(code)
        except BrokerError as error:
            raise TradeError(f"시세 조회 실패: {error}") from error


def _line(holding: Holding, quantity: int) -> SellLine:
    return SellLine(
        holding.stock_code,
        holding.name,
        holding.quantity,
        holding.sellable_quantity,
        holding.price,
        quantity,
        quantity * holding.price,
    )
