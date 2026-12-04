from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from buycycle.config import TradingMode
from buycycle.core.broker.models import Balance, Broker, BrokerError, Holding
from buycycle.core.db.repository import OrderRepository
from buycycle.core.rebalance.quantity import shares_for_amount
from buycycle.core.rebalance.sells import Position, rebalance_sells, sell_all
from buycycle.services.orders import (
    NewOrder,
    OrderView,
    Side,
    TradeError,
    ensure_order_window,
    normalize_code,
    now_kst,
    submit_order,
    view,
)


class SellKind(StrEnum):
    REBALANCE = "rebalance"
    ALL = "all"


SELL_KIND_LABELS = {SellKind.REBALANCE: "리밸런싱 매도", SellKind.ALL: "전량 매도"}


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
    kind: SellKind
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
        backup: Callable[[datetime], object],
        targets: Callable[[], Mapping[str, int]],
        now: Callable[[], datetime] = now_kst,
    ) -> None:
        self._broker = broker
        self._orders = orders
        self.mode = mode
        self._backup = backup
        self._targets = targets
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
        self._backup(now)
        order = NewOrder(
            request_key,
            Side.SELL,
            quote.stock_code,
            quote.requested_amount,
            quote.price,
            quote.quantity,
        )
        return submit_order(self._orders, self.mode, order, self._broker.sell_market, self._now)

    def plan(self, kind: SellKind) -> SellPlan:
        balance = self._balance()
        positions = {
            h.stock_code: Position(h.quantity, h.price, h.sellable_quantity)
            for h in balance.holdings
        }
        if kind is SellKind.ALL:
            quantities = sell_all(positions)
        else:
            try:
                quantities = rebalance_sells(self._targets(), positions, balance.cash)
            except ValueError as error:
                raise TradeError(f"리밸런싱 계산 실패: {error}") from error
        by_code = {h.stock_code: h for h in balance.holdings}
        lines = tuple(_line(by_code[code], qty) for code, qty in sorted(quantities.items()))
        return SellPlan(kind, lines, confirmation_of(quantities))

    def place_plan(self, kind: SellKind, confirmation: str, request_key: str) -> list[OrderView]:
        done = self._orders.find_by_request_key_prefix(f"{request_key}:")
        if done:
            return [view(record) for record in done]
        now = self._now()
        ensure_order_window(now)
        plan = self.plan(kind)
        if not plan.lines:
            raise TradeError(f"{SELL_KIND_LABELS[kind]}로 팔 종목이 없습니다")
        if plan.confirmation != confirmation:
            raise TradeError(
                "확인한 목록과 지금 잔고로 계산한 목록이 달라 주문하지 않았습니다. "
                f"목록을 다시 확인해 주세요 (확인: {confirmation}, 현재: {plan.confirmation})"
            )
        self._backup(now)
        return [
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
