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
    cancelled_quantity: int = 0
    branch_no: str = ""


@dataclass(frozen=True)
class Holding:
    stock_code: str
    name: str
    quantity: int
    sellable_quantity: int
    price: int
    value: int
    purchase_amount: int | None = None


@dataclass(frozen=True)
class Balance:
    holdings: tuple[Holding, ...]
    cash: int
    total_value: int
    rp_value: int


@dataclass(frozen=True)
class CachedToken:
    access_token: str
    expires_at: datetime


LIVE_ORDERS_OFF_TEXT = "실전 주문이 꺼져 있습니다 (config/.env의 LIVE_ORDERS=true로 켭니다)"


class Broker(Protocol):
    def get_price(self, stock_code: str) -> int: ...

    def buy_market(self, stock_code: str, quantity: int) -> OrderAck: ...

    def sell_market(self, stock_code: str, quantity: int) -> OrderAck: ...

    def get_balance(self) -> Balance: ...

    def get_orderable_cash(self) -> int: ...

    def get_max_buy_quantity(self, stock_code: str) -> int: ...

    def get_fill(self, order_no: str, order_date: date) -> OrderFill | None: ...

    def cancel_order(self, order_no: str, branch_no: str) -> None: ...

    def find_orders(
        self, order_date: date, stock_code: str, *, buy: bool
    ) -> list[tuple[str, int]]: ...

    def get_daily_closes(
        self, stock_code: str, start: date, end: date
    ) -> list[tuple[date, int]]: ...

    def stock_names(self) -> dict[str, str]: ...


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
