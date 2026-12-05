from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

from buycycle.core.broker.models import (
    Balance,
    Holding,
    OrderAck,
    OrderFill,
    PriceUnavailableError,
)


@dataclass
class FakeBroker:
    prices: dict[str, int] = field(default_factory=dict)
    default_price: int = 10_000
    fill_ratio_percent: int = 100
    slippage: int = 0
    holdings: dict[str, int] = field(default_factory=dict)
    cash: int = 10_000_000
    orders: dict[str, tuple[str, int, int]] = field(default_factory=dict)
    cancelled: set[str] = field(default_factory=set)
    sell_orders: set[str] = field(default_factory=set)
    order_dates: dict[str, date] = field(default_factory=dict)
    today: Callable[[], date] = date.today

    def get_price(self, stock_code: str) -> int:
        price = self.prices.get(stock_code, self.default_price)
        if price <= 0:
            raise PriceUnavailableError(f"{stock_code}: 현재가를 받지 못했습니다")
        return price

    def buy_market(self, stock_code: str, quantity: int) -> OrderAck:
        return self._order(stock_code, quantity, self.get_price(stock_code) + self.slippage)

    def sell_market(self, stock_code: str, quantity: int) -> OrderAck:
        ack = self._order(stock_code, quantity, self.get_price(stock_code) - self.slippage)
        self.sell_orders.add(ack.order_no)
        self.holdings[stock_code] = self.holdings.get(stock_code, 0) - quantity
        return ack

    def get_balance(self) -> Balance:
        holdings = tuple(
            Holding(
                stock_code=code,
                name=code,
                quantity=quantity,
                sellable_quantity=quantity,
                price=self.get_price(code),
                value=quantity * self.get_price(code),
            )
            for code, quantity in sorted(self.holdings.items())
            if quantity > 0
        )
        return Balance(holdings, self.cash, self.cash + sum(h.value for h in holdings))

    def get_orderable_cash(self) -> int:
        return self.cash

    def get_fill(self, order_no: str, order_date: date) -> OrderFill | None:
        if order_no not in self.orders:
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
            branch_no="00950",
        )

    def cancel_order(self, order_no: str, branch_no: str) -> None:
        self.cancelled.add(order_no)

    def find_orders(self, order_date: date, stock_code: str, *, buy: bool) -> list[tuple[str, int]]:
        return [
            (no, qty)
            for no, (code, qty, _) in self.orders.items()
            if code == stock_code
            and (no in self.sell_orders) != buy
            and self.order_dates.get(no) == order_date
        ]

    def _order(self, stock_code: str, quantity: int, fill_price: int) -> OrderAck:
        order_no = f"{len(self.orders) + 1:010d}"
        self.orders[order_no] = (stock_code, quantity, fill_price)
        self.order_dates[order_no] = self.today()
        return OrderAck(order_no=order_no)
