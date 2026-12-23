from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta

from buycycle.core.broker.models import (
    Balance,
    Holding,
    OrderAck,
    OrderFill,
    OrderRejectedError,
    PriceUnavailableError,
)

FAKE_BRANCH = "00950"


@dataclass
class FakeBroker:
    prices: dict[str, int] = field(default_factory=dict)
    default_price: int = 10_000
    fill_ratio_percent: int = 100
    slippage: int = 0
    buy_margin_percent: int = 100
    holdings: dict[str, int] = field(default_factory=dict)
    cash: int = 10_000_000
    rp: int = 0
    orders: dict[str, tuple[str, int, int]] = field(default_factory=dict)
    cancelled: set[str] = field(default_factory=set)
    sell_orders: set[str] = field(default_factory=set)
    order_dates: dict[str, date] = field(default_factory=dict)
    today: Callable[[], date] | None = None
    daily_prices: dict[tuple[str, date], int] = field(default_factory=dict)
    names: dict[str, str] = field(default_factory=dict)
    purchase_prices: dict[str, int] = field(default_factory=dict)

    def get_price(self, stock_code: str) -> int:
        price = self.prices.get(stock_code, self.default_price)
        if price <= 0:
            raise PriceUnavailableError(f"{stock_code}: 현재가를 받지 못했습니다")
        return price

    def buy_market(self, stock_code: str, quantity: int) -> OrderAck:
        if quantity > self.get_max_buy_quantity(stock_code):
            raise OrderRejectedError("주문가능금액을 초과 했습니다")
        price = self.get_price(stock_code) + self.slippage
        self.cash -= quantity * price
        return self._order(stock_code, quantity, price)

    def sell_market(self, stock_code: str, quantity: int) -> OrderAck:
        ack = self._order(stock_code, quantity, self.get_price(stock_code) - self.slippage)
        self.sell_orders.add(ack.order_no)
        self.holdings[stock_code] = self.holdings.get(stock_code, 0) - quantity
        return ack

    def stock_names(self) -> dict[str, str]:
        return dict(self.names)

    def get_balance(self) -> Balance:
        holdings = tuple(
            Holding(
                stock_code=code,
                name=self.names.get(code, code),
                quantity=quantity,
                sellable_quantity=quantity,
                price=self.get_price(code),
                value=quantity * self.get_price(code),
                purchase_amount=quantity * self.purchase_prices.get(code, self.get_price(code)),
            )
            for code, quantity in sorted(self.holdings.items())
            if quantity > 0
        )
        return Balance(holdings, self.cash, self.cash + sum(h.value for h in holdings), self.rp)

    def get_orderable_cash(self) -> int:
        return self.cash

    def get_max_buy_quantity(self, stock_code: str) -> int:
        margin = -(-(self.get_price(stock_code) + self.slippage) * self.buy_margin_percent // 100)
        return max(self.cash, 0) // margin

    def get_fill(
        self,
        order_no: str,
        order_date: date,
    ) -> OrderFill | None:
        if order_no not in self.orders or not self._placed_on(order_no, order_date):
            return None
        _, quantity, price = self.orders[order_no]
        filled = quantity * self.fill_ratio_percent // 100
        cancelled = quantity - filled if order_no in self.cancelled else 0
        return OrderFill(
            order_no=order_no,
            ordered_quantity=quantity,
            filled_quantity=filled,
            filled_amount=filled * price,
            remaining_quantity=quantity - filled - cancelled,
            rejected_quantity=0,
            cancelled_quantity=cancelled,
            branch_no=FAKE_BRANCH,
        )

    def cancel_order(self, order_no: str, branch_no: str) -> None:
        if branch_no != FAKE_BRANCH:
            raise OrderRejectedError(
                f"주문 {order_no}의 지점은 {FAKE_BRANCH}입니다 (받은 값 {branch_no})"
            )
        self.cancelled.add(order_no)

    def find_orders(self, order_date: date, stock_code: str, *, buy: bool) -> list[tuple[str, int]]:
        return [
            (no, qty)
            for no, (code, qty, _) in self.orders.items()
            if code == stock_code
            and (no in self.sell_orders) != buy
            and self._placed_on(no, order_date)
        ]

    def get_daily_closes(self, stock_code: str, start: date, end: date) -> list[tuple[date, int]]:
        price = self.get_price(stock_code)
        days = (start + timedelta(days=offset) for offset in range((end - start).days + 1))
        return [
            (day, self.daily_prices.get((stock_code, day), price))
            for day in days
            if day.weekday() < 5
        ]

    def _order(self, stock_code: str, quantity: int, fill_price: int) -> OrderAck:
        order_no = f"{len(self.orders) + 1:010d}"
        self.orders[order_no] = (stock_code, quantity, fill_price)
        if self.today is not None:
            self.order_dates[order_no] = self.today()
        return OrderAck(order_no=order_no)

    def _placed_on(self, order_no: str, order_date: date) -> bool:
        return self.today is None or self.order_dates.get(order_no) == order_date
