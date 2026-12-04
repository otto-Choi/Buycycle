import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from datetime import time as clock
from enum import StrEnum

from buycycle.core.db.repository import ReservationRecord, ReservationRepository
from buycycle.core.rebalance.quantity import RebalanceMode
from buycycle.services.orders import Alerts, OrderStatus, TradeError, now_kst
from buycycle.services.rebalance import (
    REBALANCE_MODE_LABELS,
    RebalancePlan,
    RebalanceService,
)
from buycycle.services.trading_hours import KST, ORDER_WINDOW_END, ORDER_WINDOW_START

EVENING_START = clock(18, 0)
MORNING_START = clock(9, 0)
PRE_ORDER_WAIT = timedelta(minutes=10)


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
        can_cancel=status in PENDING,
    )


def describe_reservation(reservation: ReservationView) -> str:
    amount = "" if reservation.amount is None else f" {reservation.amount:,}원"
    return (
        f"예약 {reservation.id}번: {reservation.trade_date} {reservation.mode_label}{amount}, "
        f"{reservation.status_label} {reservation.message or ''}"
    ).rstrip()


class ReservationService:
    def __init__(
        self,
        rebalance: RebalanceService,
        reservations: ReservationRepository,
        alerts: Alerts,
        trading_day: Callable[[date], bool],
        next_trading_day: Callable[[date], date],
        now: Callable[[], datetime] = now_kst,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._rebalance = rebalance
        self._reservations = reservations
        self._alerts = alerts
        self._trading_day = trading_day
        self._next_trading_day = next_trading_day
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
        log: list[str] = []
        if now.time() >= EVENING_START:
            tomorrow = self._following(today)
            for record in self._reservations.list_with_status([ReservationStatus.SCHEDULED]):
                if record.trade_date == tomorrow:
                    log.append(self._send_plan(record, "내일 예약 거래 계획"))
        if not self._is_trading_day(today):
            return log
        start = max(now + PRE_ORDER_WAIT, datetime.combine(today, ORDER_WINDOW_START, KST))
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

    def _send_plan(self, record: ReservationRecord, title: str) -> str:
        try:
            self._rebalance.notify_plan(
                RebalanceMode(record.mode),
                record.amount,
                f"{title} (예약 {record.id}번, 거래일 {record.trade_date})",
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
            self._alerts.after(f"예약 {record.id}번 실패: {error}")
            return self._close(record, ReservationStatus.FAILED, str(error))
        troubled = [
            o for o in result.orders if o.status in (OrderStatus.REJECTED, OrderStatus.UNKNOWN)
        ]
        status = ReservationStatus.PARTIAL if result.note or troubled else ReservationStatus.DONE
        orders = ", ".join(f"주문 {o.id}번 {o.status_label}" for o in result.orders)
        return self._close(record, status, " ".join(filter(None, [orders, result.note])))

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
