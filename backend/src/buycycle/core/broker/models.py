from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol


@dataclass(frozen=True)
class OrderAck:
    order_no: str
    org_no: str = ""


@dataclass(frozen=True)
class OrderFill:
    order_no: str
    ordered_quantity: int
    filled_quantity: int
    filled_amount: int
    remaining_quantity: int
    rejected_quantity: int
    canceled_quantity: int = 0
    stock_code: str = ""
    org_no: str = ""

    @property
    def is_closed(self) -> bool:
        settled = self.filled_quantity + self.canceled_quantity + self.rejected_quantity
        return self.ordered_quantity > 0 and settled >= self.ordered_quantity

    @property
    def open_quantity(self) -> int:
        settled = self.filled_quantity + self.canceled_quantity + self.rejected_quantity
        return max(self.ordered_quantity - settled, 0)


@dataclass(frozen=True)
class Holding:
    stock_code: str
    quantity: int
    price: int
    value: int
    orderable_quantity: int | None = None

    @property
    def sellable_quantity(self) -> int:
        return self.quantity if self.orderable_quantity is None else self.orderable_quantity


@dataclass(frozen=True)
class CachedToken:
    access_token: str
    expires_at: datetime


class Broker(Protocol):
    def get_price(self, stock_code: str) -> int: ...

    def buy_market(self, stock_code: str, quantity: int) -> OrderAck: ...

    def sell_market(self, stock_code: str, quantity: int) -> OrderAck: ...

    def get_fill(self, order_no: str, order_date: date) -> OrderFill | None: ...

    def list_buy_orders(self, order_date: date) -> list[OrderFill]: ...

    def cancel_order(self, order_no: str, org_no: str) -> None: ...

    def get_holdings(self) -> list[Holding]: ...

    def get_orderable_cash(self, stock_code: str, price: int) -> int: ...


class TokenStore(Protocol):
    def load(self, mode: str) -> CachedToken | None: ...

    def save(self, mode: str, token: CachedToken) -> None: ...


class BrokerError(Exception):
    pass


class PriceUnavailableError(BrokerError):
    pass


class OrderRejectedError(BrokerError):
    pass


class OrderStatusUnknownError(BrokerError):
    pass
