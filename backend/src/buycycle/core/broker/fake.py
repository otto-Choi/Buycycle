from dataclasses import dataclass, field
from datetime import date

from buycycle.core.broker.models import OrderAck, OrderFill, PriceUnavailableError


@dataclass
class FakeBroker:
    prices: dict[str, int] = field(default_factory=dict)
    default_price: int = 10_000
    fill_ratio_percent: int = 100
    slippage: int = 0
    orders: dict[str, tuple[str, int, int]] = field(default_factory=dict)

    def get_price(self, stock_code: str) -> int:
        price = self.prices.get(stock_code, self.default_price)
        if price <= 0:
            raise PriceUnavailableError(f"{stock_code}: 현재가를 받지 못했습니다")
        return price

    def buy_market(self, stock_code: str, quantity: int) -> OrderAck:
        order_no = f"{len(self.orders) + 1:010d}"
        fill_price = self.get_price(stock_code) + self.slippage
        self.orders[order_no] = (stock_code, quantity, fill_price)
        return OrderAck(order_no=order_no)

    def get_fill(self, order_no: str, order_date: date) -> OrderFill | None:
        if order_no not in self.orders:
            return None
        _, quantity, price = self.orders[order_no]
        filled = quantity * self.fill_ratio_percent // 100
        return OrderFill(
            order_no=order_no,
            ordered_quantity=quantity,
            filled_quantity=filled,
            filled_amount=filled * price,
            remaining_quantity=quantity - filled,
            rejected_quantity=0,
        )
