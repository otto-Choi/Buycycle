import logging
import re
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from datetime import time as clock
from enum import StrEnum
from typing import assert_never

from buycycle.core.db.repository import (
    Carry,
    CarryRepository,
    ReservationRecord,
    ReservationRepository,
    RunnerSwitchRepository,
)
from buycycle.core.notify import Inbox, NotifyError
from buycycle.core.rebalance.quantity import RebalanceMode
from buycycle.services.orders import (
    Alerts,
    InsufficientCashError,
    OrderService,
    OrderStatus,
    OrderView,
    Side,
    TradeError,
    describe_error,
    now_kst,
    orders_text,
)
from buycycle.services.rebalance import (
    REBALANCE_MODE_LABELS,
    PastBuy,
    RebalancePlan,
    RebalanceService,
)
from buycycle.services.trading_hours import (
    KST,
    NEW_YEAR_ORDER_WINDOW_START,
    ORDER_WINDOW_END,
    ORDER_WINDOW_START,
    clock_text,
    market_open,
    order_window_start,
)

log = logging.getLogger(__name__)

EVENING_START = clock(18, 0)
PRE_ORDER_WAIT = timedelta(minutes=10)
FILL_CHECK_SECONDS = 30
FILL_WAIT = timedelta(minutes=5)
CANCEL_WAIT = timedelta(minutes=1)
MAX_REORDERS = 2
ORDERING_LEASE = timedelta(minutes=10)
COMMAND_POLL_SECONDS = 15
RUNNER_OFF_TEXT = "예약 실행기가 꺼져 있어 예약을 실행하지 않음"
STOPPED_TEXT = "주문 중에 실행이 끊겼습니다"
RUN_FAILED_TEXT = "예약 실행(run-reservations)이 멈췄습니다"
CANCEL_COMMAND = re.compile(r"/cancel(?:@\w+)?(?:\s+(\d+))?")
BUY_COMMAND = re.compile(r"/buy(?:@\w+)?(?:\s+(.*))?")
RETRY_COMMAND = re.compile(r"/retry(?:@\w+)?(?:\s+(\d+))?")
COMMANDS_TEXT = (
    "쓸 수 있는 명령은 /cancel 예약번호 (예약 거래 멈춤), /buy 금액 (다음 영업일 매수만 예약), "
    "/retry 예약번호 (주문 전에 실패한 임의 예약을 오늘 다시)"
)
PLAN_ALERT_TEXT = f"전날 {clock_text(EVENING_START)} 뒤 실행에서 계획 알림"
ORDER_STEP_TEXT = f"거래일 오전에 직전 알림 뒤 {PRE_ORDER_WAIT.seconds // 60}분 기다렸다가 주문"
ORDER_TIME_TEXT = (
    f"주문 예정: 거래일 {clock_text(ORDER_WINDOW_START)}. 실행기가 "
    f"{clock_text((datetime.combine(date.min, ORDER_WINDOW_START) - PRE_ORDER_WAIT).time())}"
    f"까지 돌면 이 시각에, 늦게 돌면 실행 {PRE_ORDER_WAIT.seconds // 60}분 뒤에 주문하고, "
    f"그 시각이 {clock_text(ORDER_WINDOW_END)} 뒤면 다음 영업일로 옮깁니다. "
    f"새해 첫 거래일은 장이 늦게 열려 {clock_text(NEW_YEAR_ORDER_WINDOW_START)}에 주문합니다"
)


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


class Stage(StrEnum):
    WAITING = "waiting"
    RUNNING = "running"
    FINISHED = "finished"
    CANCELLED = "cancelled"


def stage_of(status: ReservationStatus) -> Stage:
    match status:
        case ReservationStatus.SCHEDULED | ReservationStatus.PLAN_SENT:
            return Stage.WAITING
        case ReservationStatus.ORDERING:
            return Stage.RUNNING
        case ReservationStatus.DONE | ReservationStatus.PARTIAL | ReservationStatus.FAILED:
            return Stage.FINISHED
        case ReservationStatus.CANCELLED:
            return Stage.CANCELLED
        case _:
            assert_never(status)


def statuses_in(stage: Stage) -> tuple[ReservationStatus, ...]:
    return tuple(status for status in ReservationStatus if stage_of(status) is stage)


PENDING = statuses_in(Stage.WAITING)
MONTHLY_PREFIX = "monthly-"


class Resolution(StrEnum):
    CARRY = "carry"
    REBUY = "rebuy"


@dataclass(frozen=True)
class ResolutionOption:
    value: Resolution
    label: str


@dataclass(frozen=True)
class RunnerStatus:
    enabled: bool
    last_run_at: datetime | None
    last_run: list[str]
    monthly_amount: int
    carry_balance: int


class LeaseLostError(Exception):
    pass


class Lease:
    def __init__(
        self, reservations: ReservationRepository, record: ReservationRecord, held_at: datetime
    ) -> None:
        self._reservations = reservations
        self.record = record
        self._held_at = held_at

    def renew(self, now: datetime) -> None:
        if not self.leave(ReservationStatus.ORDERING, now):
            raise LeaseLostError
        self._held_at = now

    def leave(
        self,
        status: ReservationStatus,
        now: datetime,
        message: str | None = None,
        trade_date: date | None = None,
        carry: Carry | None = None,
    ) -> bool:
        return self._reservations.move(
            self.record.id,
            from_statuses=[ReservationStatus.ORDERING],
            to_status=status,
            now=now,
            message=message,
            trade_date=trade_date,
            carry=carry,
            unchanged_since=self._held_at,
        )


@dataclass(frozen=True)
class ReservationView:
    id: int
    trade_date: date
    mode: RebalanceMode
    mode_label: str
    amount: int | None
    status: ReservationStatus
    status_label: str
    message: str | None
    monthly: bool
    can_cancel: bool
    resolutions: list[ResolutionOption]


def resolution_options(record: ReservationRecord) -> list[ResolutionOption]:
    carry = "남은 금액 이월" if record.monthly_key else "그대로 끝냄"
    options = [ResolutionOption(Resolution.CARRY, carry)]
    if record.mode == RebalanceMode.BUY and record.amount is not None:
        options.append(ResolutionOption(Resolution.REBUY, "못 산 금액 다시 매수"))
    return options


def reservation_view(record: ReservationRecord, placed: bool = False) -> ReservationView:
    mode = RebalanceMode(record.mode)
    status = ReservationStatus(record.status)
    return ReservationView(
        id=record.id,
        trade_date=record.trade_date,
        mode=mode,
        mode_label=REBALANCE_MODE_LABELS[mode],
        amount=record.amount,
        status=status,
        status_label=STATUS_LABELS[status],
        message=record.message,
        monthly=record.monthly_key is not None,
        can_cancel=status in PENDING,
        resolutions=resolution_options(record)
        if placed and status is ReservationStatus.FAILED
        else [],
    )


def resolve_hint(reservation_id: int, options: list[ResolutionOption]) -> str:
    flags = " 또는 ".join(f"--{option.value}({option.label})" for option in options)
    return (
        f"확인: buycycle resolve-reservation {reservation_id} {flags}, "
        "또는 화면 예약 거래의 확인 버튼"
    )


def describe_reservation(reservation: ReservationView) -> str:
    amount = "" if reservation.amount is None else f" {reservation.amount:,}원"
    kind = " (정기)" if reservation.monthly else ""
    return (
        f"예약 {reservation.id}번{kind}: {reservation.trade_date} "
        f"{reservation.mode_label}{amount}, {reservation.status_label} {reservation.message or ''}"
    ).rstrip()


def _next_month(month: date) -> date:
    return (month + timedelta(days=31)).replace(day=1)


class ReservationService:
    def __init__(
        self,
        rebalance: RebalanceService,
        orders: OrderService,
        reservations: ReservationRepository,
        carry: CarryRepository,
        runner: RunnerSwitchRepository,
        alerts: Alerts,
        trading_day: Callable[[date], bool],
        next_trading_day: Callable[[date], date],
        monthly_amount: int = 0,
        now: Callable[[], datetime] = now_kst,
        sleep: Callable[[float], None] = time.sleep,
        inbox: Inbox | None = None,
    ) -> None:
        self._rebalance = rebalance
        self._orders = orders
        self._reservations = reservations
        self._carry = carry
        self._runner = runner
        self._alerts = alerts
        self._trading_day = trading_day
        self._next_trading_day = next_trading_day
        self._monthly_amount = monthly_amount
        self._now = now
        self._sleep = sleep
        self._inbox = inbox

    def reserve(
        self, mode: RebalanceMode, amount: int | None, trade_date: date | None = None
    ) -> tuple[ReservationView, RebalancePlan]:
        now = self._now()
        day = self._reservable_day(trade_date)
        plan = self._rebalance.plan(mode, amount)
        record = self._reservations.create(
            trade_date=day,
            mode=mode.value,
            amount=amount,
            status=ReservationStatus.SCHEDULED,
            now=now,
        )
        return reservation_view(record), plan

    def edit(
        self,
        reservation_id: int,
        mode: RebalanceMode,
        amount: int | None,
        trade_date: date | None = None,
    ) -> tuple[ReservationView, RebalancePlan]:
        record = self._reservations.get(reservation_id)
        if record is None:
            raise TradeError(f"예약 {reservation_id}번을 찾을 수 없습니다")
        today = self._now().astimezone(KST).date()
        kept = record.trade_date if record.trade_date > today else None
        day = self._reservable_day(trade_date or kept)
        if record.monthly_key:
            if mode is not RebalanceMode.BUY or not amount:
                raise TradeError("정기 예약은 매수만 방식에 금액이 있어야 합니다")
            if not record.monthly_key.endswith(f"{day:%Y-%m}"):
                raise TradeError(f"정기 예약의 거래일은 {record.monthly_key[-7:]} 안이어야 합니다")
        plan = self._rebalance.plan(mode, amount)
        old = reservation_view(record)
        old_amount = "" if old.amount is None else f" {old.amount:,}원"
        before = f"{old.trade_date} {old.mode_label}{old_amount}"
        edited = replace(
            record,
            trade_date=day,
            mode=mode.value,
            amount=amount,
            status=ReservationStatus.SCHEDULED.value,
            message=f"수정 전: {before}",
        )
        if not self._reservations.edit(
            reservation_id,
            from_statuses=PENDING,
            to_status=edited.status,
            now=self._now(),
            trade_date=day,
            mode=edited.mode,
            amount=amount,
            message=edited.message or "",
        ):
            current = reservation_view(self._reservations.get(reservation_id) or record)
            raise TradeError(
                f"예약 {reservation_id}번은 {current.status_label} 상태라 수정할 수 없습니다"
            )
        return reservation_view(edited), plan

    def _reservable_day(self, trade_date: date | None) -> date:
        today = self._now().astimezone(KST).date()
        day = trade_date or self._following(today)
        if day <= today:
            raise TradeError("거래일은 내일 이후 영업일이어야 합니다")
        if not self._is_trading_day(day):
            raise TradeError(f"{day}는 영업일이 아닙니다")
        return day

    def list_reservations(self) -> list[ReservationView]:
        return [
            reservation_view(
                record, record.status == ReservationStatus.FAILED and self._placed(record)
            )
            for record in self._reservations.list_recent()
        ]

    def resolve(self, reservation_id: int, resolution: Resolution) -> ReservationView:
        record = self._reservations.get(reservation_id)
        if record is None:
            raise TradeError(f"예약 {reservation_id}번을 찾을 수 없습니다")
        if record.status != ReservationStatus.FAILED or not self._placed(record):
            raise TradeError(
                f"예약 {reservation_id}번은 주문이 나간 뒤 실패한 예약이 아니라 "
                "확인할 것이 없습니다"
            )
        option = next((o for o in resolution_options(record) if o.value is resolution), None)
        if option is None:
            raise TradeError(
                f"예약 {reservation_id}번은 매수만 예약이 아니라 다시 매수할 수 없습니다"
            )
        orders = self._orders.refresh_orders(f"reservation-{record.id}:")
        bought = sum(o.filled_amount for o in orders if o.side == Side.BUY)
        rebuy = (record.amount or 0) - bought
        if resolution is Resolution.REBUY and rebuy <= 0:
            raise TradeError(
                f"예약 {reservation_id}번은 매수 체결 {bought:,}원으로 못 산 금액이 없습니다. "
                f"{resolution_options(record)[0].label}을 골라 주세요"
            )
        retry = self._following(self._now().astimezone(KST).date())
        choice = (
            f"못 산 {rebuy:,}원은 {retry}에 다시 매수"
            if resolution is Resolution.REBUY
            else option.label
        )
        unsettled = ", ".join(f"주문 {o.id}번" for o in orders if o.can_check_fill)
        notes = (
            [f"체결이 끝나지 않은 주문: {unsettled}, 증권사 앱에서 확인해 주세요"]
            if unsettled
            else []
        )
        message = ". ".join(
            [f"확인: 매수 체결 {bought:,}원, {choice}", *notes, f"실패 때: {record.message}"]
        )
        carry = None if resolution is Resolution.REBUY else self._month_left(record, bought)
        if not self._reservations.move(
            record.id,
            from_statuses=[ReservationStatus.FAILED],
            to_status=ReservationStatus.PARTIAL,
            now=self._now(),
            message=message,
            carry=carry,
        ):
            raise TradeError(f"예약 {reservation_id}번은 이미 확인했습니다")
        if resolution is Resolution.REBUY:
            new = self._reservations.create(
                trade_date=retry,
                mode=RebalanceMode.BUY.value,
                amount=rebuy,
                status=ReservationStatus.SCHEDULED,
                now=self._now(),
            )
            notes.append(f"예약 {new.id}번: {retry} 매수만 {rebuy:,}원 예약")
        elif carry:
            notes.append(self._carry_text())
        self._alerts.after(
            orders_text(f"예약 {record.id}번 확인 ({option.label})", orders)
            + "".join(f"\n{note}" for note in notes)
        )
        return reservation_view(
            replace(record, status=ReservationStatus.PARTIAL.value, message=message)
        )

    def cancel(self, reservation_id: int) -> ReservationView:
        record = self._reservations.get(reservation_id)
        if record is None:
            raise TradeError(f"예약 {reservation_id}번을 찾을 수 없습니다")
        moved = self._reservations.move(
            reservation_id,
            from_statuses=PENDING,
            to_status=ReservationStatus.CANCELLED,
            now=self._now(),
            carry=self._whole_month(record, "취소한 달의 월 금액"),
        )
        record = self._reservations.get(reservation_id) or record
        if not moved:
            raise TradeError(
                f"예약 {reservation_id}번은 {reservation_view(record).status_label} 상태라 "
                "취소할 수 없습니다"
            )
        return reservation_view(record)

    def retry(self, reservation_id: int) -> ReservationView:
        record = self._reservations.get(reservation_id)
        if record is None:
            raise TradeError(f"예약 {reservation_id}번을 찾을 수 없습니다")
        if record.status != ReservationStatus.FAILED or record.monthly_key or self._placed(record):
            raise TradeError(
                f"예약 {reservation_id}번은 주문 전에 실패한 임의 예약이 아니라 다시 할 수 없습니다"
            )
        day = self._next_chance(self._now().astimezone(KST))
        message = f"다시 함: {day}. 실패 때: {record.message}"
        if not self._reservations.move(
            reservation_id,
            from_statuses=[ReservationStatus.FAILED],
            to_status=ReservationStatus.SCHEDULED,
            now=self._now(),
            message=message,
            trade_date=day,
            unchanged_since=record.updated_at,
        ):
            raise TradeError(f"예약 {reservation_id}번이 그사이 바뀌어 다시 하지 않았습니다")
        return reservation_view(
            replace(
                record, status=ReservationStatus.SCHEDULED.value, trade_date=day, message=message
            )
        )

    def carry_balance(self) -> int:
        return self._carry.balance()

    @property
    def monthly_amount(self) -> int:
        return self._monthly_amount

    def _budget(self, record: ReservationRecord) -> int | None:
        if record.monthly_key is None or record.amount is None:
            return record.amount
        return record.amount + self._carry.balance()

    def _budget_text(self, record: ReservationRecord) -> str:
        carry = self._carry.balance() if record.monthly_key else 0
        if not carry or record.amount is None:
            return ""
        return f", 월 {record.amount:,}원 + 이월 {carry:,}원"

    def runner_enabled(self) -> bool:
        return self._runner.enabled()

    def set_runner(self, enabled: bool) -> None:
        self._runner.set(enabled, self._now())

    def runner_status(self) -> RunnerStatus:
        record = self._runner.get()
        return RunnerStatus(
            enabled=record.enabled,
            last_run_at=None if record.last_run_at is None else record.last_run_at.astimezone(KST),
            last_run=record.last_run_lines,
            monthly_amount=self._monthly_amount,
            carry_balance=self._carry.balance(),
        )

    def run(self) -> list[str]:
        try:
            lines = self._run()
        except Exception as error:
            self._runner.record_run([f"{RUN_FAILED_TEXT}: {describe_error(error)}"], self._now())
            raise
        self._runner.record_run(lines, self._now())
        return lines

    def _run(self) -> list[str]:
        now = self._now().astimezone(KST)
        today = now.date()
        lines = self.handle_commands()
        if not self._runner.enabled():
            return [*lines, RUNNER_OFF_TEXT]
        lines += self._resume_stopped(now) + self._ensure_monthly(now)
        lines += self._reschedule_missed(now)
        if now.time() >= EVENING_START:
            tomorrow = self._following(today)
            for record in self._reservations.list_with_status([ReservationStatus.SCHEDULED]):
                if record.trade_date == tomorrow:
                    lines.append(self._send_plan(record, "내일 예약 거래 계획")[1])
        if not self._is_trading_day(today):
            return lines
        start = self._order_start(now)
        if now.time() < market_open(today) or start.time() > ORDER_WINDOW_END:
            return lines
        ready = []
        for record in self._reservations.list_with_status(PENDING):
            if record.trade_date > today:
                continue
            if record.status == ReservationStatus.SCHEDULED:
                sent, line = self._send_plan(record, "오늘 예약 거래 계획")
                lines.append(line)
                if not sent:
                    continue
            late = "" if record.trade_date == today else f" (예정일 {record.trade_date}, 늦게 실행)"
            try:
                self._alerts.send(
                    f"{describe_reservation(reservation_view(record))}{late}\n"
                    f"{start:%H:%M}에 주문합니다. 멈추려면 텔레그램 /cancel {record.id}, "
                    f"buycycle cancel-reservation {record.id} 또는 화면의 예약 취소"
                )
            except TradeError as error:
                lines.append(
                    f"예약 {record.id}번: 직전 알림 실패로 주문하지 않음, "
                    f"다음 실행에서 다시. {error}"
                )
                continue
            ready.append(record)
        if not ready:
            return lines
        wait = (start - self._now()).total_seconds()
        while wait > 0:
            self._sleep(min(wait, COMMAND_POLL_SECONDS) if self._inbox else wait)
            lines += self.handle_commands()
            if not self._runner.enabled():
                with suppress(TradeError):
                    self._alerts.send(f"{RUNNER_OFF_TEXT}: 직전 알림의 주문을 보내지 않았습니다")
                return [*lines, RUNNER_OFF_TEXT]
            wait = (start - self._now()).total_seconds()
        monthly_first = sorted(ready, key=lambda record: record.monthly_key is None)
        return lines + [self._execute(record) for record in monthly_first]

    def handle_commands(self) -> list[str]:
        if self._inbox is None:
            return []
        try:
            texts = self._inbox.read()
        except NotifyError as error:
            log.warning("텔레그램 명령 확인 실패: %s", error)
            return []
        replies = []
        for text in (text.strip() for text in texts):
            if not text.startswith("/"):
                continue
            reply = self._command_reply(text)
            self._alerts.after(reply)
            replies.append(reply)
        return replies

    def _command_reply(self, text: str) -> str:
        if cancel := CANCEL_COMMAND.fullmatch(text):
            if cancel.group(1) is None:
                return "텔레그램 /cancel: 멈출 예약 번호를 붙여 보내 주세요 (예: /cancel 1)"
            try:
                return (
                    f"텔레그램 /cancel: {describe_reservation(self.cancel(int(cancel.group(1))))}"
                )
            except TradeError as error:
                return f"텔레그램 /cancel: {error}"
        if buy := BUY_COMMAND.fullmatch(text):
            amount = (buy.group(1) or "").replace(",", "")
            if not (amount.isascii() and amount.isdigit() and int(amount) > 0):
                return "텔레그램 /buy: 매수 금액(원)을 붙여 보내 주세요 (예: /buy 1000000)"
            try:
                reservation, _ = self.reserve(RebalanceMode.BUY, int(amount))
            except TradeError as error:
                return f"텔레그램 /buy: {error}"
            return (
                f"텔레그램 /buy: {describe_reservation(reservation)}. {PLAN_ALERT_TEXT}, "
                f"{ORDER_STEP_TEXT}합니다. 멈추려면 /cancel {reservation.id}"
            )
        if retry := RETRY_COMMAND.fullmatch(text):
            if retry.group(1) is None:
                return "텔레그램 /retry: 다시 할 예약 번호를 붙여 보내 주세요 (예: /retry 2)"
            try:
                reservation = self.retry(int(retry.group(1)))
            except TradeError as error:
                return f"텔레그램 /retry: {error}"
            return (
                f"텔레그램 /retry: {describe_reservation(reservation)}. "
                f"{reservation.trade_date} 실행에서 계획 알림과 직전 알림을 보내고 "
                f"{PRE_ORDER_WAIT.seconds // 60}분 뒤 주문합니다. 멈추려면 /cancel {reservation.id}"
            )
        return f"텔레그램 {text.split()[0]}: 모르는 명령입니다. {COMMANDS_TEXT}"

    def _resume_stopped(self, now: datetime) -> list[str]:
        lines = []
        for record in self._reservations.list_with_status([ReservationStatus.ORDERING]):
            if now - record.updated_at <= ORDERING_LEASE:
                continue
            lease = Lease(self._reservations, record, record.updated_at)
            try:
                lease.renew(self._now())
                lines.append(self._resume(lease))
            except LeaseLostError:
                lines.append(self._closed_by_other_run(record, STOPPED_TEXT))
        return lines

    def _resume(self, lease: Lease) -> str:
        record = lease.record
        now = self._now().astimezone(KST)
        if not self._placed(record):
            return self._resume_unplaced(lease, now)
        chains = self._orders.chains(f"reservation-{record.id}:")
        day = max(chain[0].created_at.date() for chain in chains)
        chains = [chain for chain in chains if chain[0].created_at.date() == day]
        if day == now.date():
            chains, unsettled = self._settle(chains, lease)
        else:
            chains, unsettled = self._check_past_fills(chains)
        if unsettled:
            return self._fail(lease, TradeError(f"{STOPPED_TEXT}. {'. '.join(unsettled)}"))
        note = f"{STOPPED_TEXT}. 이미 낸 주문의 체결만 이어서 확인했습니다"
        if record.mode == RebalanceMode.BOTH:
            note += ". 판 돈이 남았으면 '매수만'으로 다시 실행해 주세요"
        return self._close(lease, chains, [note], self._budget(record))

    def _resume_unplaced(self, lease: Lease, now: datetime) -> str:
        record = lease.record
        tried = self._orders.order_count(f"reservation-{record.id}:")
        retry = self._following(now.date()) if tried else self._next_chance(now)
        if record.monthly_key and not record.monthly_key.endswith(f"{retry:%Y-%m}"):
            return self._fail(lease, TradeError(STOPPED_TEXT))
        message = f"{STOPPED_TEXT}. 산 것이 없어 {retry}에 다시 합니다"
        if not lease.leave(ReservationStatus.SCHEDULED, self._now(), message, retry):
            raise LeaseLostError
        self._alerts.after(f"예약 {record.id}번 {message}")
        return f"예약 {record.id}번: {message}"

    def _check_past_fills(
        self, chains: list[list[OrderView]]
    ) -> tuple[list[list[OrderView]], list[str]]:
        try:
            for chain in chains:
                chain[-1] = self._orders.refresh_fill(chain[-1].id)
        except TradeError as error:
            return chains, [str(error)]
        if any(chain[-1].can_check_fill for chain in chains):
            return chains, [
                "지난 거래일에 끝나지 않은 주문이 있습니다. 증권사 앱에서 확인해 주세요"
            ]
        return chains, []

    def _order_start(self, now: datetime) -> datetime:
        day = now.date()
        return max(now + PRE_ORDER_WAIT, datetime.combine(day, order_window_start(day), KST))

    def _ensure_monthly(self, now: datetime) -> list[str]:
        if self._monthly_amount <= 0:
            return []
        today = now.date()
        last_day = self._following(today) if now.time() >= EVENING_START else today
        next_chance = self._next_chance(now)
        latest = self._reservations.latest_monthly_key()
        month = (
            today.replace(day=1)
            if latest is None
            else _next_month(date.fromisoformat(f"{latest.removeprefix(MONTHLY_PREFIX)}-01"))
        )
        lines = []
        while month <= last_day:
            if month < next_chance.replace(day=1):
                if latest is not None:
                    lines += self._record_missed_month(month, now)
            else:
                lines += self._reserve_month(month, next_chance, now)
            month = _next_month(month)
        return lines

    def _record_missed_month(self, month: date, now: datetime) -> list[str]:
        message = (
            f"{month:%Y-%m} 정기 매수를 하지 못했습니다. 예약 실행기가 그 달에 돌지 않았습니다. "
            f"월 금액 {self._monthly_amount:,}원은 이월하지 않았으니 사려면 따로 예약해 주세요"
        )
        record = self._reservations.create_monthly(
            f"{MONTHLY_PREFIX}{month:%Y-%m}",
            trade_date=month,
            mode=RebalanceMode.BUY.value,
            amount=self._monthly_amount,
            status=ReservationStatus.FAILED,
            now=now,
            message=message,
        )
        if record is None:
            return []
        self._alerts.after(f"⚠️ 정기 예약 {record.id}번 {message}")
        return [f"예약 {record.id}번: {message}"]

    def _reserve_month(self, month: date, next_chance: date, now: datetime) -> list[str]:
        first = month if self._is_trading_day(month) else self._following(month)
        trade_date = max(first, next_chance)
        record = self._reservations.create_monthly(
            f"{MONTHLY_PREFIX}{month:%Y-%m}",
            trade_date=trade_date,
            mode=RebalanceMode.BUY.value,
            amount=self._monthly_amount,
            status=ReservationStatus.SCHEDULED,
            now=now,
        )
        if record is None:
            return []
        return [
            f"예약 {record.id}번: {month:%Y-%m} 정기 매수 예약 "
            f"({trade_date}, {self._monthly_amount:,}원)"
        ]

    def _next_chance(self, now: datetime) -> date:
        today = now.date()
        if self._is_trading_day(today) and self._order_start(now).time() <= ORDER_WINDOW_END:
            return today
        return self._following(today)

    def _reschedule_missed(self, now: datetime) -> list[str]:
        retry = self._next_chance(now)
        if retry == now.date():
            return []
        lines = []
        for record in self._reservations.list_with_status(PENDING):
            if record.trade_date >= retry:
                continue
            if record.monthly_key and not record.monthly_key.endswith(f"{retry:%Y-%m}"):
                message = (
                    f"{record.trade_date}에 주문하지 못했고 그 달 안에 남은 거래일이 없어 멈춤"
                )
                status, trade_date = ReservationStatus.FAILED, None
                carry = self._whole_month(record, "주문하지 못한 달의 월 금액")
            else:
                message = f"{record.trade_date}에 주문하지 못해 {retry}에 다시 합니다"
                status, trade_date, carry = ReservationStatus.SCHEDULED, retry, None
            if not self._reservations.move(
                record.id,
                from_statuses=PENDING,
                to_status=status,
                now=self._now(),
                message=message,
                trade_date=trade_date,
                carry=carry,
            ):
                continue
            if carry:
                message += f". {self._carry_text()}"
            kind = "정기 " if record.monthly_key else ""
            self._alerts.after(f"⚠️ {kind}예약 {record.id}번 {message}")
            lines.append(f"예약 {record.id}번: {message}")
        return lines

    def _send_plan(self, record: ReservationRecord, title: str) -> tuple[bool, str]:
        kind = "정기 " if record.monthly_key else ""
        try:
            self._rebalance.notify_plan(
                RebalanceMode(record.mode),
                self._budget(record),
                f"{title} ({kind}예약 {record.id}번, 거래일 {record.trade_date}"
                f"{self._budget_text(record)})",
                self._past_monthly_buys() if record.monthly_key else (),
            )
        except TradeError as error:
            return False, f"예약 {record.id}번: 계획 알림 실패, 다음 실행에서 다시. {error}"
        if not self._reservations.move(
            record.id,
            from_statuses=[ReservationStatus.SCHEDULED],
            to_status=ReservationStatus.PLAN_SENT,
            now=self._now(),
            unchanged_since=record.updated_at,
        ):
            return False, (
                f"예약 {record.id}번: 계획 알림을 보내는 사이 취소되거나 바뀌어 주문하지 않음"
            )
        return True, f"예약 {record.id}번: 계획 알림 보냄"

    def _past_monthly_buys(self) -> list[PastBuy]:
        finished = self._reservations.list_with_status(statuses_in(Stage.FINISHED))
        monthly = sorted(
            (record for record in finished if record.monthly_key),
            key=lambda record: record.trade_date,
            reverse=True,
        )
        return [
            PastBuy(record.trade_date, self._orders.bought_codes(f"reservation-{record.id}:"))
            for record in monthly
        ]

    def _execute(self, record: ReservationRecord) -> str:
        held_at = self._now()
        if not self._reservations.move(
            record.id,
            from_statuses=[ReservationStatus.PLAN_SENT],
            to_status=ReservationStatus.ORDERING,
            now=held_at,
        ):
            return f"예약 {record.id}번: 취소되었거나 다른 실행이 맡아 주문하지 않음"
        lease = Lease(self._reservations, record, held_at)
        try:
            return self._order(lease)
        except LeaseLostError:
            return self._closed_by_other_run(record, "이 실행이 오래 멈춰 있었습니다")

    def _order(self, lease: Lease) -> str:
        record = lease.record
        mode = RebalanceMode(record.mode)
        budget = self._budget(record)
        try:
            plan = self._rebalance.plan(mode, budget)
            if not plan.sell_amount and not plan.buy_amount:
                message = "사거나 팔 종목이 없어 주문하지 않았습니다"
                lease.leave(
                    ReservationStatus.DONE,
                    self._now(),
                    message,
                    carry=self._month_left(record, 0),
                )
                return self._result(record, ReservationStatus.DONE, message)
            result = self._rebalance.place(
                mode,
                budget,
                plan.confirmation,
                self._request_key(record),
                lambda: lease.renew(self._now()),
            )
        except LeaseLostError:
            raise
        except Exception as error:
            if not isinstance(error, TradeError):
                log.exception("예약 %s번 주문 단계 오류", record.id)
            return self._fail(lease, error)
        chains, unsettled = self._settle([[order] for order in result.orders], lease)
        notes = [result.note, *unsettled]
        if mode is RebalanceMode.BUY and result.note and self._all_filled(chains):
            left = (budget or 0) - sum(o.filled_amount for chain in chains for o in chain)
            try:
                added = self._rebalance.top_up(
                    left, self._request_key(record), lambda: lease.renew(self._now())
                )
            except LeaseLostError:
                raise
            except TradeError as error:
                notes.append(f"남은 돈으로 더 사지 못함: {error}")
            except Exception as error:
                log.exception("예약 %s번 추가 매수 단계 오류", record.id)
                return self._fail(lease, error)
            else:
                if added:
                    more, unsettled = self._settle([[order] for order in added.orders], lease)
                    chains += more
                    notes = [added.note, *unsettled]
        notes = [note for note in notes if note]
        return self._close(lease, chains, notes, budget, settled=not unsettled)

    def _all_filled(self, chains: list[list[OrderView]]) -> bool:
        return bool(chains) and all(chain[-1].status == OrderStatus.FILLED for chain in chains)

    def _close(
        self,
        lease: Lease,
        chains: list[list[OrderView]],
        notes: list[str],
        budget: int | None,
        settled: bool = True,
    ) -> str:
        record = lease.record
        mode = RebalanceMode(record.mode)
        orders = [order for chain in chains for order in chain]
        bought = sum(o.filled_amount for o in orders if o.side == Side.BUY)
        overrun = (
            [f"⚠️ 체결 금액 {bought:,}원이 투입 금액 {budget:,}원을 넘었습니다"]
            if mode is RebalanceMode.BUY and budget is not None and bought > budget
            else []
        )
        if settled and not bought and (retried := self._retry_unbought(lease, orders)):
            return retried
        unfilled = [chain for chain in chains if chain[-1].status != OrderStatus.FILLED]
        status = ReservationStatus.PARTIAL if notes or unfilled else ReservationStatus.DONE
        summary = ", ".join(f"주문 {o.id}번 {o.status_label}" for o in orders)
        message = " ".join([summary, *notes])
        left = self._month_left(record, bought) if settled else None
        if not lease.leave(status, self._now(), message, carry=left):
            raise LeaseLostError
        if not settled and record.monthly_key:
            carry = ["체결을 알 수 없어 이월은 기록하지 않았습니다"]
        else:
            carry = [self._carry_text()] if left else []
        self._alerts.after(
            orders_text(f"예약 {record.id}번 체결 결과 ({REBALANCE_MODE_LABELS[mode]})", orders)
            + "".join(f"\n{note}" for note in [*notes, *overrun, *carry])
        )
        return self._result(record, status, message)

    def _request_key(self, record: ReservationRecord) -> str:
        key = f"reservation-{record.id}"
        earlier = self._orders.order_count(f"{key}:")
        return f"{key}:{earlier}" if earlier else key

    def _retry_unbought(self, lease: Lease, orders: list[OrderView]) -> str | None:
        record = lease.record
        retry = self._following(self._now().astimezone(KST).date())
        if not record.monthly_key or not record.monthly_key.endswith(f"{retry:%Y-%m}"):
            return None
        summary = ", ".join(f"주문 {o.id}번 {o.status_label}" for o in orders)
        message = f"한 주도 사지 못해 {retry}에 다시 합니다: {summary}"
        if not lease.leave(ReservationStatus.SCHEDULED, self._now(), message, retry):
            raise LeaseLostError
        self._alerts.after(orders_text(f"⚠️ 정기 예약 {record.id}번 {message}", orders))
        return f"예약 {record.id}번: {message}"

    def _month_left(self, record: ReservationRecord, bought: int) -> Carry | None:
        if record.monthly_key is None or record.amount is None:
            return None
        return Carry(record.amount - bought, f"{record.monthly_key} 남은 금액")

    def _whole_month(self, record: ReservationRecord, note: str) -> Carry | None:
        return Carry(record.amount, note) if record.monthly_key and record.amount else None

    def _carry_text(self) -> str:
        return f"다음 정기 매수로 이월: {self._carry.balance():,}원"

    def _fail(self, lease: Lease, error: Exception) -> str:
        record = lease.record
        reason = describe_error(error)
        if isinstance(error, InsufficientCashError):
            reason = f"이체 확인: {reason}"
        today = self._now().astimezone(KST).date()
        retry = self._following(today)
        placed = self._placed(record)
        if record.monthly_key and not placed and record.monthly_key.endswith(f"{retry:%Y-%m}"):
            message = f"주문 전 실패, {retry}에 다시 합니다: {reason}"
            if not lease.leave(ReservationStatus.SCHEDULED, self._now(), message, retry):
                return self._closed_by_other_run(record, reason)
            self._alerts.after(f"정기 예약 {record.id}번 {message}")
            return f"예약 {record.id}번: {message}"
        message = f"주문 단계에서 멈춤: {reason}"
        carry = None if placed else self._whole_month(record, "주문하지 못한 달의 월 금액")
        if record.monthly_key and placed:
            message += ". 체결을 알 수 없어 이월은 기록하지 않았습니다"
        elif carry:
            message += f". 그 달 안에 남은 거래일이 없어 월 금액 {carry.amount:,}원 이월"
        if not lease.leave(ReservationStatus.FAILED, self._now(), message, carry=carry):
            return self._closed_by_other_run(record, reason)
        hint = f"\n{resolve_hint(record.id, resolution_options(record))}" if placed else ""
        self._alerts.after(f"예약 {record.id}번 실패. {message}{hint}")
        return self._result(record, ReservationStatus.FAILED, message)

    def _settle(
        self, chains: list[list[OrderView]], lease: Lease
    ) -> tuple[list[list[OrderView]], list[str]]:
        try:
            asked: set[int] = set()
            for round_no in range(MAX_REORDERS + 1):
                self._poll(chains, FILL_WAIT, lease)
                to_cancel = [c for c in chains if c[-1].can_cancel and c[-1].id not in asked]
                for chain in to_cancel:
                    asked.add(chain[-1].id)
                    lease.renew(self._now())
                    chain[-1] = self._orders.cancel(chain[-1].id)
                if to_cancel:
                    self._poll(to_cancel, CANCEL_WAIT, lease)
                if round_no == MAX_REORDERS:
                    break
                to_reorder = [c for c in chains if c[-1].can_reorder and len(c) <= MAX_REORDERS]
                if not to_reorder and not any(c[-1].can_check_fill for c in chains):
                    return chains, []
                for chain in to_reorder:
                    lease.renew(self._now())
                    chain.append(self._orders.reorder(chain[-1].id))
        except LeaseLostError:
            raise
        except Exception as error:
            if not isinstance(error, TradeError):
                log.exception("체결 확인 단계 오류")
            return chains, [f"체결 확인·재주문 단계에서 멈춤: {describe_error(error)}"]
        if any(chain[-1].can_check_fill for chain in chains):
            return chains, ["취소가 확인되지 않은 주문이 있습니다. 증권사 앱에서 확인해 주세요"]
        return chains, []

    def _poll(self, chains: list[list[OrderView]], limit: timedelta, lease: Lease) -> None:
        deadline = self._now() + limit
        while any(chain[-1].can_check_fill for chain in chains) and self._now() < deadline:
            self._sleep(FILL_CHECK_SECONDS)
            lease.renew(self._now())
            for chain in chains:
                if chain[-1].can_check_fill:
                    chain[-1] = self._orders.refresh_fill(chain[-1].id)

    def _closed_by_other_run(self, record: ReservationRecord, reason: str) -> str:
        return f"예약 {record.id}번: 다른 실행이 이 예약을 이어받아 여기서 멈춤. {reason}"

    def _result(self, record: ReservationRecord, status: ReservationStatus, message: str) -> str:
        return f"예약 {record.id}번: {STATUS_LABELS[status]} {message}".rstrip()

    def _placed(self, record: ReservationRecord) -> bool:
        return self._orders.may_have_traded(f"reservation-{record.id}:")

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
