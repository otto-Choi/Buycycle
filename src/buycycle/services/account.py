from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from buycycle.core.broker.models import Broker, BrokerError, Holding
from buycycle.core.db.repository import AccountSnapshot, AccountSnapshotRepository
from buycycle.services.orders import TradeError, now_kst
from buycycle.services.trading_hours import KST


@dataclass(frozen=True)
class AccountSummary:
    holdings: tuple[Holding, ...]
    cash: int
    orderable_cash: int
    total_value: int
    rp_value: int
    fetched_at: datetime


def profit_text(value: int, purchase: int | None) -> str:
    if not purchase:
        return ""
    profit = value - purchase
    return f"매입 {purchase:,}원, 손익 {profit:+,}원 ({profit / purchase:+.2%})"


def total_profit_text(holdings: tuple[Holding, ...]) -> str:
    known = [h for h in holdings if h.purchase_amount]
    purchase = sum(h.purchase_amount or 0 for h in known)
    if not purchase:
        return ""
    value = sum(h.value for h in known)
    return f"합계 평가 {value:,}원, {profit_text(value, purchase)}"


class AccountService:
    def __init__(
        self,
        broker: Broker,
        snapshots: AccountSnapshotRepository,
        now: Callable[[], datetime] = now_kst,
    ) -> None:
        self._broker = broker
        self._snapshots = snapshots
        self._now = now

    def summary(self) -> AccountSummary:
        try:
            balance = self._broker.get_balance()
            orderable_cash = self._broker.get_orderable_cash()
        except BrokerError as error:
            raise TradeError(f"잔고 조회 실패: {error}") from error
        snapshot = AccountSnapshot(
            self._now(),
            balance.holdings,
            balance.cash,
            orderable_cash,
            balance.total_value,
            balance.rp_value,
        )
        self._snapshots.save(snapshot)
        return _summary(snapshot)

    def last_summary(self) -> AccountSummary:
        snapshot = self._snapshots.latest()
        return self.summary() if snapshot is None else _summary(snapshot)


def _summary(snapshot: AccountSnapshot) -> AccountSummary:
    return AccountSummary(
        snapshot.holdings,
        snapshot.cash,
        snapshot.orderable_cash,
        snapshot.total_value,
        snapshot.rp_value,
        snapshot.saved_at.astimezone(KST),
    )
