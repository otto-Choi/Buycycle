from dataclasses import dataclass

from buycycle.core.broker.models import Broker, BrokerError, Holding
from buycycle.services.orders import TradeError


@dataclass(frozen=True)
class AccountSummary:
    holdings: tuple[Holding, ...]
    cash: int
    orderable_cash: int
    total_value: int


class AccountService:
    def __init__(self, broker: Broker) -> None:
        self._broker = broker

    def summary(self) -> AccountSummary:
        try:
            balance = self._broker.get_balance()
            orderable_cash = self._broker.get_orderable_cash()
        except BrokerError as error:
            raise TradeError(f"잔고 조회 실패: {error}") from error
        return AccountSummary(balance.holdings, balance.cash, orderable_cash, balance.total_value)
