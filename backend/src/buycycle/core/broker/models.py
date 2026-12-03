from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol


@dataclass(frozen=True)
class OrderAck:
    order_no: str


@dataclass(frozen=True)
class OrderFill:
    order_no: str
    ordered_quantity: int
    filled_quantity: int
    filled_amount: int
    remaining_quantity: int
    rejected_quantity: int


@dataclass(frozen=True)
class CachedToken:
    access_token: str
    expires_at: datetime


class Broker(Protocol):
    def get_price(self, stock_code: str) -> int: ...

    def buy_limit(self, stock_code: str, quantity: int, price: int) -> OrderAck: ...

    def get_fill(self, order_no: str, order_date: date) -> OrderFill | None: ...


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
