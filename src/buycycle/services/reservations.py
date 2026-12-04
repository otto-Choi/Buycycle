import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from datetime import time as clock
from enum import StrEnum

from buycycle.core.db.repository import ReservationRecord, ReservationRepository
from buycycle.core.rebalance.quantity import RebalanceMode
from buycycle.services.orders import (
    Alerts,
    OrderService,
    OrderStatus,
    OrderView,
    TradeError,
    now_kst,
    orders_text,
)
from buycycle.services.rebalance import (
    REBALANCE_MODE_LABELS,
    RebalancePlan,
    RebalanceService,
)
from buycycle.services.trading_hours import KST, ORDER_WINDOW_END, ORDER_WINDOW_START

EVENING_START = clock(18, 0)
MORNING_START = clock(9, 0)
PRE_ORDER_WAIT = timedelta(minutes=10)
FILL_CHECK_SECONDS = 30
FILL_WAIT = timedelta(minutes=5)
CANCEL_WAIT = timedelta(minutes=1)
MAX_REORDERS = 2


class ReservationStatus(StrEnum):
    SCHEDULED = "scheduled"
    PLAN_SENT = "plan_sent"
    ORDERING = "ordering"
    DONE = "done"
    PARTIAL = "partial"
    FAILED = "failed"
    CANCELLED = "cancelled"


STATUS_LABELS = {
    ReservationStatus.SCHEDULED: "예약됨",
    ReservationStatus.PLAN_SENT: "계획 알림 보냄",
    ReservationStatus.ORDERING: "주문 중",
    ReservationStatus.DONE: "완료",
    ReservationStatus.PARTIAL: "일부 완료",
    ReservationStatus.FAILED: "실패",
    ReservationStatus.CANCELLED: "취소됨",
}
PENDING = (ReservationStatus.SCHEDULED, ReservationStatus.PLAN_SENT)


@dataclass(frozen=True)
class ReservationView:
    id: int
    trade_date: date
    mode: RebalanceMode
    mode_label: str
    amount: int | None
    status: str
    status_label: str
    message: str | None
    monthly: bool
    can_cancel: bool


def reservation_view(record: ReservationRecord) -> ReservationView:
    mode = RebalanceMode(record.mode)
    status = ReservationStatus(record.status)
    return ReservationView(
        id=record.id,
        trade_date=record.trade_date,
        mode=mode,
        mode_label=REBALANCE_MODE_LABELS[mode],
        amount=record.amount,
        status=status.value,
        status_label=STATUS_LABELS[status],
        message=record.message,
        monthly=record.monthly_key is not None,
        can_cancel=status in PENDING,
    )


def describe_reservation(reservation: ReservationView) -> str:
    amount = "" if reservation.amount is None else f" {reservation.amount:,}원"
    kind = " (정기)" if reservation.monthly else ""
    return (
        f"예약 {reservation.id}번{kind}: {reservation.trade_date} "
        f"{reservation.mode_label}{amount}, {reservation.status_label} {reservation.message or ''}"
    ).rstrip()


class ReservationService:
    def __init__(
        self,
        rebalance: RebalanceService,
        orders: OrderService,
        reservations: ReservationRepository,
        alerts: Alerts,
        trading_day: Callable[[date], bool],
        next_trading_day: Callable[[date], date],
        monthly_amount: int = 0,
        now: Callable[[], datetime] = now_kst,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._rebalance = rebalance
        self._orders = orders
        self._reservations = reservations
        self._alerts = alerts
        self._trading_day = trading_day
        self._next_trading_day = next_trading_day
        self._monthly_amount = monthly_amount
        self._now = now
        self._sleep = sleep

    def reserve(
        self, mode: RebalanceMode, amount: int | None, trade_date: date | None = None
    ) -> tuple[ReservationView, RebalancePlan]:
        now = self._now()
        today = now.astimezone(KST).date()
        day = trade_date or self._following(today)
        if day <= today:
            raise TradeError("거래일은 내일 이후 영업일이어야 합니다")
        if not self._is_trading_day(day):
            raise TradeError(f"{day}는 영업일이 아닙니다")
        plan = self._rebalance.plan(mode, amount)
        record = self._reservations.create(
            trade_date=day,
            mode=mode.value,
            amount=amount,
            status=ReservationStatus.SCHEDULED,
            now=now,
        )
        return reservation_view(record), plan

    def list_reservations(self) -> list[ReservationView]:
        return [reservation_view(record) for record in self._reservations.list_recent()]

    def cancel(self, reservation_id: int) -> ReservationView:
        moved = self._reservations.move(
            reservation_id,
            from_statuses=PENDING,
            to_status=ReservationStatus.CANCELLED,
            now=self._now(),
        )
        record = self._reservations.get(reservation_id)
        if record is None:
            raise TradeError(f"예약 {reservation_id}번을 찾을 수 없습니다")
        if not moved:
            raise TradeError(
                f"예약 {reservation_id}번은 {reservation_view(record).status_label} 상태라 "
                "취소할 수 없습니다"
            )
        return reservation_view(record)

    def run(self) -> list[str]:
        now = self._now().astimezone(KST)
        today = now.date()
        log = self._ensure_monthly(now)
        if now.time() >= EVENING_START:
            tomorrow = self._following(today)
            for record in self._reservations.list_with_status([ReservationStatus.SCHEDULED]):
                if record.trade_date == tomorrow:
                    log.append(self._send_plan(record, "내일 예약 거래 계획"))
        if not self._is_trading_day(today):
            return log
        start = self._order_start(now)
        if not now.time() >= MORNING_START or start.time() > ORDER_WINDOW_END:
            return log
        ready = []
        for record in self._reservations.list_with_status(PENDING):
            if record.trade_date > today:
                continue
            if record.status == ReservationStatus.SCHEDULED:
                line = self._send_plan(record, "오늘 예약 거래 계획")
                log.append(line)
                if "보냄" not in line:
                    continue
            late = "" if record.trade_date == today else f" (예정일 {record.trade_date}, 늦게 실행)"
            try:
                self._alerts.send(
                    f"{describe_reservation(reservation_view(record))}{late}\n"
                    f"{start:%H:%M}에 주문합니다. 멈추려면 buycycle cancel-reservation {record.id} "
                    "또는 화면의 예약 취소"
                )
            except TradeError as error:
                log.append(
                    f"예약 {record.id}번: 직전 알림 실패로 주문하지 않음, "
                    f"다음 실행에서 다시. {error}"
                )
                continue
            ready.append(record)
        if not ready:
            return log
        wait = (start - self._now()).total_seconds()
        if wait > 0:
            self._sleep(wait)
        return log + [self._execute(record) for record in ready]

    def _order_start(self, now: datetime) -> datetime:
        return max(now + PRE_ORDER_WAIT, datetime.combine(now.date(), ORDER_WINDOW_START, KST))

    def _ensure_monthly(self, now: datetime) -> list[str]:
        if self._monthly_amount <= 0:
            return []
        today = now.date()
        days = [today, self._following(today)] if now.time() >= EVENING_START else [today]
        can_order_today = (
            self._is_trading_day(today) and self._order_start(now).time() <= ORDER_WINDOW_END
        )
        next_chance = today if can_order_today else self._following(today)
        log = []
        for month in sorted({day.replace(day=1) for day in days}):
            key = f"monthly-{month:%Y-%m}"
            if self._reservations.has_monthly(key):
                continue
            first = month if self._is_trading_day(month) else self._following(month)
            trade_date = max(first, next_chance)
            if trade_date.replace(day=1) != month:
                continue
            record = self._reservations.create(
                trade_date=trade_date,
                mode=RebalanceMode.BUY.value,
                amount=self._monthly_amount,
                status=ReservationStatus.SCHEDULED,
                now=now,
                monthly_key=key,
            )
            log.append(
                f"예약 {record.id}번: {month:%Y-%m} 정기 매수 예약 "
                f"({trade_date}, {self._monthly_amount:,}원)"
            )
        return log

    def _send_plan(self, record: ReservationRecord, title: str) -> str:
        kind = "정기 " if record.monthly_key else ""
        try:
            self._rebalance.notify_plan(
                RebalanceMode(record.mode),
                record.amount,
                f"{title} ({kind}예약 {record.id}번, 거래일 {record.trade_date})",
            )
        except TradeError as error:
            return f"예약 {record.id}번: 계획 알림 실패, 다음 실행에서 다시. {error}"
        self._reservations.move(
            record.id,
            from_statuses=[ReservationStatus.SCHEDULED],
            to_status=ReservationStatus.PLAN_SENT,
            now=self._now(),
        )
        return f"예약 {record.id}번: 계획 알림 보냄"

    def _execute(self, record: ReservationRecord) -> str:
        if not self._reservations.move(
            record.id,
            from_statuses=[ReservationStatus.PLAN_SENT],
            to_status=ReservationStatus.ORDERING,
            now=self._now(),
        ):
            return f"예약 {record.id}번: 취소되었거나 다른 실행이 맡아 주문하지 않음"
        mode = RebalanceMode(record.mode)
        try:
            plan = self._rebalance.plan(mode, record.amount)
            if not plan.sell_amount and not plan.buy_amount:
                return self._close(
                    record, ReservationStatus.DONE, "사거나 팔 종목이 없어 주문하지 않았습니다"
                )
            result = self._rebalance.place(
                mode, record.amount, plan.confirmation, f"reservation-{record.id}"
            )
        except TradeError as error:
            return self._fail(record, error)
        chains, notes = self._settle(list(result.orders))
        orders = [order for chain in chains for order in chain]
        notes = [note for note in [result.note, *notes] if note]
        self._alerts.after(
            orders_text(f"예약 {record.id}번 체결 결과 ({REBALANCE_MODE_LABELS[mode]})", orders)
            + "".join(f"\n{note}" for note in notes)
        )
        unfilled = [chain for chain in chains if chain[-1].status != OrderStatus.FILLED]
        status = ReservationStatus.PARTIAL if notes or unfilled else ReservationStatus.DONE
        summary = ", ".join(f"주문 {o.id}번 {o.status_label}" for o in orders)
        return self._close(record, status, " ".join([summary, *notes]))

    def _fail(self, record: ReservationRecord, error: TradeError) -> str:
        today = self._now().astimezone(KST).date()
        retry = self._following(today)
        placed = self._orders.has_orders(f"reservation-{record.id}:")
        if record.monthly_key and not placed and record.monthly_key.endswith(f"{retry:%Y-%m}"):
            message = f"주문 전 실패, {retry}에 다시 합니다: {error}"
            self._reservations.move(
                record.id,
                from_statuses=[ReservationStatus.ORDERING],
                to_status=ReservationStatus.SCHEDULED,
                now=self._now(),
                message=message,
                trade_date=retry,
            )
            self._alerts.after(f"정기 예약 {record.id}번 {message}")
            return f"예약 {record.id}번: {message}"
        self._alerts.after(f"예약 {record.id}번 실패: {error}")
        return self._close(record, ReservationStatus.FAILED, str(error))

    def _settle(self, orders: list[OrderView]) -> tuple[list[list[OrderView]], list[str]]:
        chains = [[order] for order in orders]
        try:
            for round_no in range(MAX_REORDERS + 1):
                self._poll(chains, FILL_WAIT)
                open_chains = [chain for chain in chains if chain[-1].can_check_fill]
                if not open_chains:
                    return chains, []
                for chain in open_chains:
                    chain[-1] = self._orders.cancel(chain[-1].id)
                self._poll(open_chains, CANCEL_WAIT)
                if round_no == MAX_REORDERS:
                    break
                for chain in open_chains:
                    if chain[-1].can_reorder:
                        chain.append(self._orders.reorder(chain[-1].id))
        except TradeError as error:
            return chains, [f"체결 확인·재주문을 멈췄습니다: {error}"]
        if any(chain[-1].can_check_fill for chain in chains):
            return chains, ["취소가 확인되지 않은 주문이 있습니다. 증권사 앱에서 확인해 주세요"]
        return chains, []

    def _poll(self, chains: list[list[OrderView]], limit: timedelta) -> None:
        deadline = self._now() + limit
        while any(chain[-1].can_check_fill for chain in chains) and self._now() < deadline:
            self._sleep(FILL_CHECK_SECONDS)
            for chain in chains:
                if chain[-1].can_check_fill:
                    chain[-1] = self._orders.refresh_fill(chain[-1].id)

    def _close(self, record: ReservationRecord, status: ReservationStatus, message: str) -> str:
        self._reservations.move(
            record.id,
            from_statuses=[ReservationStatus.ORDERING],
            to_status=status,
            now=self._now(),
            message=message,
        )
        return f"예약 {record.id}번: {STATUS_LABELS[status]} {message}".rstrip()

    def _is_trading_day(self, day: date) -> bool:
        try:
            return self._trading_day(day)
        except ValueError as error:
            raise TradeError(f"휴장일 확인 실패: {error}") from error

    def _following(self, day: date) -> date:
        try:
            return self._next_trading_day(day)
        except ValueError as error:
            raise TradeError(f"휴장일 확인 실패: {error}") from error
