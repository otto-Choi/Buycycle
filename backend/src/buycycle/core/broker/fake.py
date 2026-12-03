from dataclasses import dataclass, field
from datetime import date

from buycycle.core.broker.models import (
    Holding,
    OrderAck,
    OrderFill,
    PriceUnavailableError,
)


@dataclass
class FakeOrder:
    stock_code: str
    quantity: int
    price: int
    filled: int
    canceled: int = 0


@dataclass
class FakeBroker:
    prices: dict[str, int] = field(default_factory=dict)
    default_price: int = 10_000
    fill_ratio_percent: int = 100
    slippage: int = 0
    cash: int = 100_000_000
    holdings: dict[str, int] = field(default_factory=dict)
    orders: dict[str, FakeOrder] = field(default_factory=dict)
    sells: list[tuple[str, int]] = field(default_factory=list)

    def get_price(self, stock_code: str) -> int:
        price = self.prices.get(stock_code, self.default_price)
        if price <= 0:
            raise PriceUnavailableError(f"{stock_code}: 현재가를 받지 못했습니다")
        return price

    def buy_market(self, stock_code: str, quantity: int) -> OrderAck:
        order_no = f"{len(self.orders) + 1:010d}"
        fill_price = self.get_price(stock_code) + self.slippage
        filled = quantity * self.fill_ratio_percent // 100
        self.orders[order_no] = FakeOrder(stock_code, quantity, fill_price, filled)
        self.holdings[stock_code] = self.holdings.get(stock_code, 0) + filled
        self.cash -= filled * fill_price
        return OrderAck(order_no=order_no, org_no="00950")

    def sell_market(self, stock_code: str, quantity: int) -> OrderAck:
        price = self.get_price(stock_code)
        self.holdings[stock_code] = self.holdings.get(stock_code, 0) - quantity
        self.cash += quantity * price
        self.sells.append((stock_code, quantity))
        return OrderAck(order_no=f"S{len(self.sells):09d}", org_no="00950")

    def get_fill(self, order_no: str, order_date: date) -> OrderFill | None:
        order = self.orders.get(order_no)
        return None if order is None else _fill(order_no, order)

    def list_buy_orders(self, order_date: date) -> list[OrderFill]:
        return [_fill(order_no, order) for order_no, order in self.orders.items()]

    def cancel_order(self, order_no: str, org_no: str) -> None:
        order = self.orders[order_no]
        order.canceled = order.quantity - order.filled

    def get_holdings(self) -> list[Holding]:
        return [
            Holding(code, quantity, self.get_price(code), quantity * self.get_price(code))
            for code, quantity in sorted(self.holdings.items())
            if quantity > 0
        ]

    def get_orderable_cash(self, stock_code: str, price: int) -> int:
        return self.cash


def _fill(order_no: str, order: FakeOrder) -> OrderFill:
    return OrderFill(
        order_no=order_no,
        ordered_quantity=order.quantity,
        filled_quantity=order.filled,
        filled_amount=order.filled * order.price,
        remaining_quantity=order.quantity - order.filled - order.canceled,
        rejected_quantity=0,
        canceled_quantity=order.canceled,
        stock_code=order.stock_code,
        org_no="00950",
    )
