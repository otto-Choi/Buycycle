from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from buycycle.core.broker.models import Broker, BrokerError, Holding
from buycycle.core.db.repository import AccountSnapshot, AccountSnapshotRepository
from buycycle.services.orders import TradeError, now_kst
from buycycle.services.trading_hours import KST


@dataclass(frozen=True)
class Gain:
    purchase: int
    profit: int
    rate: float


@dataclass(frozen=True)
class AccountSummary:
    holdings: tuple[Holding, ...]
    cash: int
    orderable_cash: int
    total_value: int
    rp_value: int
    fetched_at: datetime
    gains: dict[str, Gain]
    total_gain: Gain | None


def gain_of(value: int, purchase: int | None) -> Gain | None:
    if not purchase:
        return None
    profit = value - purchase
    return Gain(purchase, profit, round(profit / purchase * 100, 2) + 0.0)


def _plus(text: str, value: float) -> str:
    return f"+{text}" if value > 0 else text


def profit_text(gain: Gain | None) -> str:
    if gain is None:
        return ""
    profit_part = _plus(f"{gain.profit:,}원", gain.profit)
    return f"매입 {gain.purchase:,}원, 손익 {profit_part} ({_plus(f'{gain.rate:.2f}%', gain.rate)})"


def total_profit_text(summary: AccountSummary) -> str:
    total = summary.total_gain
    if total is None:
        return ""
    known = len(summary.gains)
    label = "합계" if known == len(summary.holdings) else f"매입금액이 있는 {known}종목 합계"
    return f"{label} 평가 {total.purchase + total.profit:,}원, {profit_text(total)}"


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
    gains = {
        h.stock_code: gain
        for h in snapshot.holdings
        if (gain := gain_of(h.value, h.purchase_amount))
    }
    priced = [h for h in snapshot.holdings if h.stock_code in gains]
    return AccountSummary(
        snapshot.holdings,
        snapshot.cash,
        snapshot.orderable_cash,
        snapshot.total_value,
        snapshot.rp_value,
        snapshot.saved_at.astimezone(KST),
        gains,
        gain_of(sum(h.value for h in priced), sum(g.purchase for g in gains.values())),
    )
