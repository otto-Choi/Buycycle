from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import StrEnum
from pathlib import Path

from buycycle.config import TradingMode
from buycycle.core.broker.models import (
    Broker,
    BrokerError,
    Holding,
    OrderRejectedError,
    PriceUnavailableError,
)
from buycycle.core.calendar import CalendarError, MarketCalendar
from buycycle.core.db.runs import DuplicateRunError, RunOrderRecord, RunRecord, RunRepository
from buycycle.core.db.targets import TargetRepository
from buycycle.core.notify.models import Notifier, NotifyError
from buycycle.core.rebalance.plan import Plan, PlanError, validate_targets
from buycycle.services.messages import compose, plan_lines, won
from buycycle.services.portfolio import Snapshot, take_snapshot
from buycycle.services.trading_hours import (
    KST,
    ORDER_WINDOW_START,
    is_order_window,
    is_trading_day,
    local_date,
)

STOP_CHECK_SECONDS = 15
UNKNOWN_RECHECK_SECONDS = (5, 25)


class RunStatus(StrEnum):
    PLANNED = "planned"
    RESERVED = "reserved"
    WAITING = "waiting"
    ORDERING = "ordering"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED_BEFORE = "failed_before"
    FAILED_AFTER = "failed_after"
    STOPPED = "stopped"
    CANCELED = "canceled"


RUN_STATUS_LABELS = {
    RunStatus.PLANNED: "계획됨",
    RunStatus.RESERVED: "예약됨",
    RunStatus.WAITING: "주문 대기",
    RunStatus.ORDERING: "주문 중",
    RunStatus.COMPLETED: "완료",
    RunStatus.PARTIAL: "부분 완료",
    RunStatus.FAILED_BEFORE: "실패-주문 전",
    RunStatus.FAILED_AFTER: "실패-주문 후",
    RunStatus.STOPPED: "정지",
    RunStatus.CANCELED: "예약 취소",
}
KIND_LABELS = {"auto": "정기", "manual": "임의", "rebal": "차이 정리", "liquid": "전량 정리"}
REBALANCE_KINDS = frozenset({"rebal", "liquid"})
RESOLUTION_LABELS = {"carry": "이월", "rebuy": "다시 매수"}

MONTH_DONE = frozenset({RunStatus.COMPLETED, RunStatus.PARTIAL, RunStatus.STOPPED})
IN_FLIGHT = frozenset({RunStatus.WAITING, RunStatus.ORDERING})


class OrderState(StrEnum):
    ORDERING = "ordering"
    SUBMITTED = "submitted"
    PARTIAL = "partial"
    FILLED = "filled"
    CANCELED = "canceled"
    REJECTED = "rejected"
    UNKNOWN = "unknown"
    NOT_PLACED = "not_placed"


ORDER_STATE_LABELS = {
    OrderState.ORDERING: "주문 중",
    OrderState.SUBMITTED: "접수",
    OrderState.PARTIAL: "부분 체결",
    OrderState.FILLED: "체결 완료",
    OrderState.CANCELED: "취소",
    OrderState.REJECTED: "거부",
    OrderState.UNKNOWN: "확인 필요",
    OrderState.NOT_PLACED: "주문 없음 확인",
}
OPEN_ORDER_STATES = frozenset({OrderState.SUBMITTED, OrderState.PARTIAL})


class RunError(Exception):
    pass


@dataclass(frozen=True)
class RunPolicy:
    monthly_amount: int
    max_single_run_amount: int
    pre_order_wait: timedelta
    fill_check_interval: timedelta
    fill_timeout: timedelta
    max_reorders: int


@dataclass(frozen=True)
class OrderLine:
    id: int
    stock_code: str
    attempt: int
    quantity: int
    quoted_price: int
    order_no: str | None
    status: str
    status_label: str
    filled_quantity: int
    filled_amount: int
    canceled_quantity: int
    message: str | None


@dataclass(frozen=True)
class RunView:
    id: int
    kind: str
    kind_label: str
    month: str
    status: str
    status_label: str
    budget: int
    carry_in: int
    spent: int
    carry_out: int | None
    scheduled_on: date | None
    created_at: datetime
    resolution: str | None
    message: str | None
    can_cancel: bool
    can_stop: bool
    can_resolve: bool
    orders: tuple[OrderLine, ...] = field(default=())


@dataclass(frozen=True)
class PlanPreview:
    month: str
    budget: int
    monthly_amount: int
    carry: int
    plan: Plan
    excluded: dict[str, str]
    off_target: tuple[Holding, ...]
    note: str

    def lines(self) -> list[str]:
        return plan_lines(self.plan, excluded=self.excluded, off_target=self.off_target)


@dataclass(frozen=True)
class MonthState:
    done: bool
    blocked: RunRecord | None
    rebuy_amount: int | None
    active: RunRecord | None


class _StoppedError(Exception):
    pass


class _AbortError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def month_key(day: date) -> str:
    return f"{day:%Y-%m}"


def _auto_active_key(month: str) -> str:
    return f"auto-{month}"


def _now_kst() -> datetime:
    return datetime.now(KST)


def _no_sleep(seconds: float) -> None:
    return None


class RunService:
    def __init__(
        self,
        *,
        broker: Broker,
        runs: RunRepository,
        targets: TargetRepository,
        calendar: MarketCalendar,
        notifier: Notifier,
        mode: TradingMode,
        policy: RunPolicy,
        backup: Callable[[datetime], object],
        summary_dir: Path,
        now: Callable[[], datetime] = _now_kst,
        sleep: Callable[[float], None] = _no_sleep,
    ) -> None:
        self._broker = broker
        self._runs = runs
        self._targets = targets
        self._calendar = calendar
        self._notifier = notifier
        self.mode = mode
        self.policy = policy
        self._backup = backup
        self._summary_dir = summary_dir
        self._now = now
        self._sleep = sleep

    # 조회

    def month_state(self, month: str) -> MonthState:
        done = False
        blocked: RunRecord | None = None
        rebuy: int | None = None
        active: RunRecord | None = None
        for run in self._runs.list_month("auto", month):
            status = RunStatus(run.status)
            if status in MONTH_DONE:
                done = True
            elif status == RunStatus.FAILED_AFTER:
                if run.resolution is None:
                    blocked = run
                elif run.resolution == "carry":
                    done = True
                else:
                    rebuy = run.budget - run.spent
            elif status in IN_FLIGHT or status == RunStatus.PLANNED:
                active = run
        return MonthState(done, blocked, rebuy, active)

    def carry_balance(self) -> int:
        return self._runs.carry_balance()

    def pending_auto_budget(self) -> int:
        today = local_date(self._now())
        month = month_key(today)
        if not self._month_pending(month, today):
            return 0
        state = self.month_state(month)
        if state.blocked is not None:
            return 0
        return self._auto_budget(state)[0]

    def next_order_day(self) -> date:
        return self._next_order_day(self._now())

    def current_targets(self) -> dict[str, int]:
        return self._current_targets()

    def is_order_window_now(self) -> bool:
        return is_order_window(self._now(), self._calendar)

    def list_runs(self, limit: int = 30) -> list[RunView]:
        return [self._view(run) for run in self._runs.list_recent(limit)]

    def get_run(self, run_id: int) -> RunView:
        return self._view(self._get(run_id))

    def preview(self) -> PlanPreview:
        today = local_date(self._now())
        month = month_key(today)
        state = self.month_state(month)
        targets = self._current_targets()
        budget, carry = self._auto_budget(state)
        snapshot = self._snapshot(targets)
        note = ""
        if state.done:
            note = f"{month} 정기 매수는 끝났습니다. 다음 달 예상입니다."
            budget, carry = self.policy.monthly_amount + self.carry_balance(), self.carry_balance()
        elif state.blocked is not None:
            note = f"{month} 정기 매수가 '실패-주문 후'로 멈춰 확인을 기다립니다."
        return PlanPreview(
            month=month,
            budget=budget,
            monthly_amount=self.policy.monthly_amount,
            carry=carry,
            plan=snapshot.plan(budget),
            excluded=snapshot.excluded,
            off_target=snapshot.off_target,
            note=note,
        )

    # 전 영업일 저녁 계획 알림

    def notify_plan(self, as_month: str | None = None) -> str:
        self._check_rehearsal(as_month)
        now = self._now()
        today = local_date(now)
        if not is_trading_day(self._calendar, today):
            return "오늘은 영업일이 아니라 계획 알림을 보내지 않습니다"
        try:
            order_day = self._calendar.next_trading_day(today)
        except CalendarError as error:
            return f"다음 영업일을 확인하지 못했습니다: {error}"
        notes: list[str] = []
        this_month = month_key(today)
        if month_key(order_day) != this_month and self._month_pending(this_month, today):
            self._notify_quietly(
                "이번 달 정기 매수를 하지 못했습니다",
                [f"{this_month} 정기 매수가 끝나지 않은 채 마지막 영업일이 지났습니다."],
            )
            notes.append("이번 달 미실행 알림")
        month = as_month or month_key(order_day)
        state = self.month_state(month)
        if state.done:
            return "; ".join([*notes, f"{month} 정기 매수는 이미 끝났습니다"])
        if state.blocked is not None:
            self._notify_quietly(
                "정기 매수 확인이 필요합니다",
                [
                    f"실행 {state.blocked.id}번이 '실패-주문 후'로 멈춰 있습니다.",
                    "확인 처리(이월 또는 다시 매수) 전까지 이번 달 자동 매수를 하지 않습니다.",
                ],
            )
            return "; ".join([*notes, "확인 필요 알림"])
        run = self._ensure_auto_run(month, now)
        try:
            self._send_plan_notice(run, order_day, catching_up=today.month == order_day.month)
        except NotifyError as error:
            return f"계획 알림 전송 실패: {error}"
        except RunError as error:
            self._notify_quietly("매수 계획을 만들지 못했습니다", [str(error)])
            return f"계획 계산 실패: {error}"
        return "; ".join([*notes, f"실행 {run.id}번 계획 알림을 보냈습니다"])

    # 장중 실행

    def run_due(self, as_month: str | None = None) -> list[str]:
        self._check_rehearsal(as_month)
        now = self._now()
        if not is_order_window(now, self._calendar):
            return ["영업일 장중(9시 30분부터 15시)이 아니라 주문하지 않습니다"]
        today = local_date(now)
        results: list[str] = []
        month = as_month or month_key(today)
        state = self.month_state(month)
        if not state.done and state.blocked is None:
            run = self._recover(state.active) if state.active else None
            if run is None or RunStatus(run.status) != RunStatus.FAILED_AFTER:
                run = run or self._ensure_auto_run(month, now)
                results.append(self._execute(run))
        elif state.blocked is not None:
            results.append(f"실행 {state.blocked.id}번 확인 처리를 기다립니다")
        for run in self._runs.list_by_status([RunStatus.RESERVED], kind="manual"):
            if run.scheduled_on is not None and run.scheduled_on <= today:
                results.append(self._execute(run))
        for run in self._runs.list_by_status(IN_FLIGHT, kind="manual"):
            self._recover(run)
        return results or ["실행할 매수가 없습니다"]

    # 임의 매수

    def request_manual(self, amount: int, request_key: str, confirm_large: bool = False) -> RunView:
        existing = self._runs.find_by_request_key(request_key)
        if existing is not None:
            return self._view(existing)
        if amount <= 0:
            raise RunError("매수 금액은 0원보다 커야 합니다")
        if amount > self.policy.max_single_run_amount and not confirm_large:
            raise RunError(
                f"{won(amount)}은 1회 상한 {won(self.policy.max_single_run_amount)}을 넘습니다. "
                "확인 후 진행하려면 큰 금액 확인을 함께 보내 주세요"
            )
        targets = self._current_targets()
        now = self._now()
        scheduled_on = self._next_order_day(now)
        try:
            run = self._runs.create(
                kind="manual",
                month=month_key(scheduled_on),
                mode=self.mode,
                status=RunStatus.RESERVED,
                budget=amount,
                carry_in=0,
                targets=targets,
                now=now,
                request_key=request_key,
                scheduled_on=scheduled_on,
            )
        except DuplicateRunError:
            found = self._runs.find_by_request_key(request_key)
            if found is None:
                raise
            return self._view(found)
        when = "오늘 장중" if scheduled_on == local_date(now) else f"{scheduled_on} 장중"
        self._notify_quietly(
            "임의 매수 요청을 받았습니다",
            [f"실행 {run.id}번, {won(amount)}, {when}에 주문합니다"],
        )
        return self._view(run)

    def cancel_reservation(self, run_id: int) -> RunView:
        run = self._get(run_id)
        if run.kind not in {"manual", *REBALANCE_KINDS} or not self._runs.claim(
            run_id, [RunStatus.RESERVED], RunStatus.CANCELED, self._now()
        ):
            raise RunError(f"실행 {run_id}번은 취소할 수 있는 예약이 아닙니다")
        self._notify_quietly(f"{KIND_LABELS[run.kind]} 예약을 취소했습니다", [f"실행 {run_id}번"])
        return self.get_run(run_id)

    # 정지와 확인 처리

    def request_stop(self) -> list[RunView]:
        now = self._now()
        stopped: list[RunView] = []
        for run in self._runs.list_by_status([RunStatus.PLANNED, *IN_FLIGHT]):
            if RunStatus(run.status) == RunStatus.PLANNED:
                if self._runs.claim(run.id, [RunStatus.PLANNED], RunStatus.STOPPED, now):
                    self._finish(self._get(run.id), RunStatus.STOPPED, "주문 전에 정지했습니다")
            else:
                self._runs.update(run.id, now=now, stop_requested_at=now)
            stopped.append(self.get_run(run.id))
        return stopped

    def resolve(self, run_id: int, choice: str) -> RunView:
        run = self._get(run_id)
        if RunStatus(run.status) != RunStatus.FAILED_AFTER or run.resolution is not None:
            raise RunError(f"실행 {run_id}번은 확인 처리할 대상이 아닙니다")
        if choice not in RESOLUTION_LABELS:
            raise RunError("확인 처리는 carry(이월) 또는 rebuy(다시 매수)만 고를 수 있습니다")
        if choice == "rebuy" and run.kind != "auto":
            raise RunError(
                "다시 매수는 정기 매수에서만 고를 수 있습니다. 임의 매수는 새로 요청해 주세요"
            )
        now = self._now()
        unspent = run.budget - run.spent
        if choice == "carry":
            self._runs.add_carry(
                run_id=run.id,
                amount=unspent - run.carry_in,
                reason=f"실행 {run.id}번 확인 처리(이월)",
                now=now,
            )
        elif run.carry_in:
            self._runs.add_carry(
                run_id=run.id,
                amount=-run.carry_in,
                reason=f"실행 {run.id}번 확인 처리(다시 매수에 포함)",
                now=now,
            )
        self._runs.update(run.id, now=now, resolution=choice)
        label = RESOLUTION_LABELS[choice]
        self._notify_quietly(
            "실패한 실행을 확인 처리했습니다",
            [f"실행 {run.id}번: {label}, 못 산 금액 {won(unspent)}"],
        )
        return self.get_run(run_id)

    # 내부 - 실행 준비

    def _current_targets(self) -> dict[str, int]:
        targets = self._targets.current()
        try:
            validate_targets(targets)
        except PlanError as error:
            raise RunError(f"목표 비중을 먼저 등록해 주세요: {error}") from error
        return targets

    def _auto_budget(self, state: MonthState) -> tuple[int, int]:
        if state.rebuy_amount is not None:
            return state.rebuy_amount, 0
        carry = self.carry_balance()
        return self.policy.monthly_amount + carry, carry

    def _check_rehearsal(self, as_month: str | None) -> None:
        if as_month is not None and self.mode != "paper":
            raise RunError("정기 매수 월 지정은 모의투자에서만 쓸 수 있습니다")

    def _month_pending(self, month: str, today: date) -> bool:
        year, number = (int(part) for part in month.split("-"))
        try:
            first = self._calendar.first_trading_day(year, number)
        except CalendarError:
            return False
        state = self.month_state(month)
        return today >= first and not state.done

    def _ensure_auto_run(self, month: str, now: datetime) -> RunRecord:
        key = _auto_active_key(month)
        found = self._runs.find_active(key)
        if found is not None:
            return found
        state = self.month_state(month)
        budget, carry = self._auto_budget(state)
        try:
            return self._runs.create(
                kind="auto",
                month=month,
                mode=self.mode,
                status=RunStatus.PLANNED,
                budget=budget,
                carry_in=carry,
                targets=self._current_targets(),
                now=now,
                active_key=key,
            )
        except DuplicateRunError:
            found = self._runs.find_active(key)
            if found is None:
                raise
            return found

    def _next_order_day(self, now: datetime) -> date:
        today = local_date(now)
        local_time = now.astimezone(KST).time()
        if is_trading_day(self._calendar, today) and (
            local_time < ORDER_WINDOW_START or is_order_window(now, self._calendar)
        ):
            return today
        try:
            return self._calendar.next_trading_day(today)
        except CalendarError as error:
            raise RunError(f"다음 영업일을 확인하지 못했습니다: {error}") from error

    def _snapshot(self, targets: dict[str, int]) -> Snapshot:
        try:
            return take_snapshot(self._broker, targets)
        except BrokerError as error:
            raise RunError(f"잔고·시세 조회 실패: {error}") from error

    def _missed_streaks(self, targets: dict[str, int]) -> dict[str, int]:
        finished = [
            run
            for run in self._runs.list_recent(24)
            if run.kind == "auto"
            and RunStatus(run.status) in {RunStatus.COMPLETED, RunStatus.PARTIAL}
        ]
        streaks: dict[str, int] = {}
        for code, weight in targets.items():
            if weight == 0:
                continue
            count = 0
            for run in finished:
                bought = sum(
                    o.filled_quantity for o in self._runs.orders(run.id) if o.stock_code == code
                )
                if bought:
                    break
                count += 1
            streaks[code] = count
        return streaks

    def _send_plan_notice(self, run: RunRecord, order_day: date, *, catching_up: bool) -> None:
        now = self._now()
        state = self.month_state(run.month)
        budget, carry = self._auto_budget(state)
        snapshot = self._snapshot(run.targets)
        plan = snapshot.plan(budget)
        title = (
            "이번 달 정기 매수가 아직입니다"
            if catching_up
            else f"{order_day:%m월 %d일} 정기 매수 계획"
        )
        lines = [
            f"실행 {run.id}번, 주문 예정일 {order_day} 장중",
            self._budget_line(budget, carry, state.rebuy_amount),
            *plan_lines(
                plan,
                excluded=snapshot.excluded,
                off_target=snapshot.off_target,
                missed_streaks=self._missed_streaks(run.targets),
            ),
        ]
        self._notifier.send(compose(self.mode, title, lines))
        self._runs.update(
            run.id,
            now=now,
            budget=budget,
            carry_in=carry,
            planned=plan.quantities(),
            plan_notified_on=local_date(now),
        )

    def _budget_line(self, budget: int, carry: int, rebuy: int | None) -> str:
        if rebuy is not None:
            return f"투입 금액 {won(budget)} (지난 실패 실행에서 못 산 금액)"
        return (
            f"투입 금액 {won(budget)} = 월 금액 {won(self.policy.monthly_amount)} "
            f"+ 이월액 {won(carry)}"
        )

    def _recover(self, run: RunRecord) -> RunRecord:
        status = RunStatus(run.status)
        now = self._now()
        if status == RunStatus.WAITING:
            back = RunStatus.PLANNED if run.kind == "auto" else RunStatus.RESERVED
            self._runs.claim(run.id, [RunStatus.WAITING], back, now)
        elif status == RunStatus.ORDERING:
            self._runs.claim(run.id, [RunStatus.ORDERING], RunStatus.FAILED_AFTER, now)
            self._runs.update(
                run.id,
                now=now,
                active_key=None,
                message=(
                    "주문 도중 프로그램이 멈췄습니다. "
                    "증권사 앱에서 주문을 확인한 뒤 확인 처리해 주세요"
                ),
            )
            self._notify_quietly(
                "주문 도중 멈춘 실행이 있습니다",
                [f"실행 {run.id}번을 '실패-주문 후'로 바꿨습니다. 확인 처리가 필요합니다."],
            )
        return self._get(run.id)

    # 내부 - 실행

    def _execute(self, run: RunRecord) -> str:
        now = self._now()
        source = RunStatus.PLANNED if run.kind == "auto" else RunStatus.RESERVED
        if not self._runs.claim(run.id, [source], RunStatus.WAITING, now):
            return f"실행 {run.id}번은 이미 다른 곳에서 처리 중입니다"
        run = self._get(run.id)
        try:
            run = self._prepare(run)
            plan, snapshot = self._final_plan(run)
            if plan.total_cost == 0:
                self._finish(run, RunStatus.COMPLETED, "살 수 있는 종목이 없어 전액 이월합니다")
                return f"실행 {run.id}번: 살 종목 없음"
            self._send_pre_order_notice(run, plan, snapshot)
            run = self._runs.update(run.id, now=self._now(), planned=plan.quantities())
            self._wait_before_order(run)
        except _StoppedError:
            self._finish(self._get(run.id), RunStatus.STOPPED, "주문 전에 정지했습니다")
            return f"실행 {run.id}번: 정지"
        except (RunError, NotifyError) as error:
            self._fail_before(run, str(error))
            return f"실행 {run.id}번: 실패-주문 전 ({error})"

        self._runs.claim(run.id, [RunStatus.WAITING], RunStatus.ORDERING, self._now())
        self._backup(self._now())
        try:
            self._order_rounds(run, plan)
        except _StoppedError:
            self._cancel_open(run, final=True)
            self._finish(self._get(run.id), RunStatus.STOPPED, "주문 도중 정지했습니다")
            return f"실행 {run.id}번: 정지"
        except _AbortError as abort:
            self._fail_after_or_before(run, abort.reason)
            return f"실행 {run.id}번: 중단 ({abort.reason})"
        shortage = self._shortages(run.id, plan)
        status = RunStatus.PARTIAL if any(shortage.values()) else RunStatus.COMPLETED
        self._finish(self._get(run.id), status, None)
        return f"실행 {run.id}번: {RUN_STATUS_LABELS[status]}"

    def _prepare(self, run: RunRecord) -> RunRecord:
        if run.kind == "auto":
            state = self.month_state(run.month)
            budget, carry = self._auto_budget(state)
            run = self._runs.update(run.id, now=self._now(), budget=budget, carry_in=carry)
            if run.plan_notified_on is None:
                self._send_plan_notice(run, local_date(self._now()), catching_up=False)
                run = self._get(run.id)
        return run

    def _final_plan(self, run: RunRecord) -> tuple[Plan, Snapshot]:
        snapshot = self._snapshot(run.targets)
        if not snapshot.prices:
            raise RunError("시세를 받은 종목이 없습니다")
        code, price = next(iter(sorted(snapshot.prices.items())))
        try:
            cash = self._broker.get_orderable_cash(code, price)
        except BrokerError as error:
            raise RunError(f"주문가능금액 조회 실패: {error}") from error
        if cash < run.budget:
            self._notify_quietly(
                "이체를 확인해 주세요",
                [
                    f"실행 {run.id}번 투입 금액 {won(run.budget)}보다 "
                    f"주문가능금액 {won(cash)}이 적어 "
                    "주문하지 않았습니다.",
                    "입금이 확인되면 다음 실행 때 다시 시도합니다.",
                ],
            )
            raise RunError(f"주문가능금액 부족 ({won(cash)} < {won(run.budget)})")
        return snapshot.plan(run.budget), snapshot

    def _send_pre_order_notice(self, run: RunRecord, plan: Plan, snapshot: Snapshot) -> None:
        wait = self.policy.pre_order_wait if run.kind == "auto" else timedelta(0)
        lines = [f"실행 {run.id}번 ({KIND_LABELS[run.kind]} 매수), 투입 금액 {won(run.budget)}"]
        changes = []
        previous = run.planned or {}
        for item in plan.items:
            before = previous.get(item.stock_code, 0)
            if run.planned is not None and before != item.quantity:
                changes.append(f"{item.stock_code} {before}주→{item.quantity}주")
        lines.extend(plan_lines(plan, excluded=snapshot.excluded, off_target=snapshot.off_target))
        if changes:
            lines.append("계획 알림과 달라진 수량: " + ", ".join(changes))
        if wait:
            minutes = int(wait.total_seconds() // 60)
            lines.append(
                f"{minutes}분 뒤 시장가로 주문합니다. "
                "멈추려면 정지 명령이나 화면의 정지 버튼을 눌러 주세요."
            )
        else:
            lines.append("바로 시장가로 주문합니다.")
        self._notifier.send(compose(self.mode, "곧 주문합니다", lines))

    def _wait_before_order(self, run: RunRecord) -> None:
        wait = self.policy.pre_order_wait if run.kind == "auto" else timedelta(0)
        until = self._now() + wait
        self._runs.update(run.id, now=self._now(), wait_until=until)
        while True:
            self._check_stop(run.id)
            remaining = (until - self._now()).total_seconds()
            if remaining <= 0:
                return
            self._sleep(min(STOP_CHECK_SECONDS, remaining))

    def _check_stop(self, run_id: int) -> None:
        if self._get(run_id).stop_requested_at is not None:
            raise _StoppedError()

    def _order_rounds(self, run: RunRecord, plan: Plan) -> None:
        for attempt in range(self.policy.max_reorders + 1):
            shortage = self._shortages(run.id, plan)
            to_order = {code: qty for code, qty in shortage.items() if qty > 0}
            if not to_order:
                return
            for code in sorted(to_order):
                self._check_stop(run.id)
                self._place(run, code, to_order[code], attempt)
            self._watch_fills(run)

    def _shortages(self, run_id: int, plan: Plan) -> dict[str, int]:
        orders = self._runs.orders(run_id)
        result = {}
        for item in plan.items:
            if item.quantity <= 0:
                continue
            own = [o for o in orders if o.stock_code == item.stock_code]
            filled = sum(o.filled_quantity for o in own)
            pending = sum(o.open_quantity for o in own if OrderState(o.status) in OPEN_ORDER_STATES)
            result[item.stock_code] = max(item.quantity - filled - pending, 0)
        return result

    def _committed(self, run_id: int) -> int:
        total = 0
        for order in self._runs.orders(run_id):
            if OrderState(order.status) in {OrderState.REJECTED, OrderState.NOT_PLACED}:
                continue
            live_quantity = order.quantity - order.canceled_quantity
            total += max(order.filled_amount, live_quantity * order.quoted_price)
        return total

    def _place(self, run: RunRecord, code: str, quantity: int, attempt: int) -> None:
        if attempt == 0:
            try:
                price = self._broker.get_price(code)
            except PriceUnavailableError:
                return
            except BrokerError as error:
                raise _AbortError(f"{code} 시세 조회 실패: {error}") from error
        else:
            try:
                price = self._broker.get_price(code)
            except BrokerError:
                return
        headroom = run.budget - self._committed(run.id)
        if quantity * price > headroom:
            if attempt == 0:
                self._notify_quietly(
                    "주문 금액 상한에 걸렸습니다",
                    [
                        f"실행 {run.id}번 {code} {quantity}주는 "
                        "투입 금액을 넘어 주문하지 않았습니다."
                    ],
                )
                raise _AbortError("주문 합계가 투입 금액을 넘으려 해 멈췄습니다")
            quantity = max(headroom, 0) // price
            if quantity < 1:
                return
        now = self._now()
        order = self._runs.add_order(
            run_id=run.id,
            stock_code=code,
            attempt=attempt,
            quantity=quantity,
            quoted_price=price,
            status=OrderState.ORDERING,
            now=now,
        )
        try:
            ack = self._broker.buy_market(code, quantity)
        except OrderRejectedError as error:
            self._runs.update_order(
                order.id, now=self._now(), status=OrderState.REJECTED, message=str(error)
            )
            raise _AbortError(f"{code} 주문 거부: {error}") from error
        except BrokerError as error:
            self._runs.update_order(
                order.id, now=self._now(), status=OrderState.UNKNOWN, message=str(error)
            )
            self._reconcile_unknown(run, order)
            return
        self._runs.update_order(
            order.id,
            now=self._now(),
            status=OrderState.SUBMITTED,
            order_no=ack.order_no,
            org_no=ack.org_no or None,
        )

    def _reconcile_unknown(self, run: RunRecord, order: RunOrderRecord) -> None:
        known = {o.order_no.lstrip("0") for o in self._runs.orders(run.id) if o.order_no}
        day = local_date(order.created_at)
        for seconds in UNKNOWN_RECHECK_SECONDS:
            self._sleep(seconds)
            try:
                listed = self._broker.list_buy_orders(day)
            except BrokerError as error:
                raise _AbortError(
                    f"{order.stock_code} 주문 결과를 확인하지 못했습니다: {error}"
                ) from error
            for candidate in listed:
                if (
                    candidate.stock_code == order.stock_code
                    and candidate.ordered_quantity == order.quantity
                    and candidate.order_no.lstrip("0") not in known
                ):
                    self._runs.update_order(
                        order.id,
                        now=self._now(),
                        status=OrderState.SUBMITTED,
                        order_no=candidate.order_no,
                        org_no=candidate.org_no or None,
                        message="응답은 없었지만 주문 내역에서 확인했습니다",
                    )
                    return
        self._runs.update_order(
            order.id,
            now=self._now(),
            status=OrderState.NOT_PLACED,
            canceled_quantity=order.quantity,
            message="응답이 없었고 주문 내역에도 없어 주문되지 않은 것으로 확인했습니다",
        )

    def _watch_fills(self, run: RunRecord) -> None:
        deadline = self._now() + self.policy.fill_timeout
        while True:
            open_orders = self._refresh_open(run.id)
            if not open_orders:
                return
            if self._now() >= deadline:
                self._cancel_open(run, final=False)
                return
            self._check_stop(run.id)
            self._sleep(self.policy.fill_check_interval.total_seconds())

    def _refresh_open(self, run_id: int) -> list[RunOrderRecord]:
        still_open = []
        for order in self._runs.orders(run_id):
            if OrderState(order.status) not in OPEN_ORDER_STATES or order.order_no is None:
                continue
            updated = self._refresh_order(order)
            if OrderState(updated.status) in OPEN_ORDER_STATES:
                still_open.append(updated)
        return still_open

    def _refresh_order(self, order: RunOrderRecord) -> RunOrderRecord:
        assert order.order_no is not None
        try:
            fill = self._broker.get_fill(order.order_no, local_date(order.created_at))
        except BrokerError:
            return order
        if fill is None:
            return order
        if fill.filled_quantity >= order.quantity:
            state = OrderState.FILLED
        elif fill.is_closed:
            state = OrderState.CANCELED if fill.canceled_quantity else OrderState.REJECTED
        elif fill.filled_quantity:
            state = OrderState.PARTIAL
        else:
            state = OrderState.SUBMITTED
        return self._runs.update_order(
            order.id,
            now=self._now(),
            status=state,
            filled_quantity=fill.filled_quantity,
            filled_amount=fill.filled_amount,
            canceled_quantity=fill.canceled_quantity + fill.rejected_quantity,
            org_no=fill.org_no or order.org_no,
        )

    def _cancel_open(self, run: RunRecord, *, final: bool) -> None:
        open_orders = self._refresh_open(run.id)
        for order in open_orders:
            assert order.order_no is not None
            try:
                self._broker.cancel_order(order.order_no, order.org_no or "")
            except BrokerError as error:
                if final:
                    continue
                raise _AbortError(f"{order.stock_code} 미체결 취소 실패: {error}") from error
        deadline = self._now() + self.policy.fill_timeout
        while self._refresh_open(run.id):
            if self._now() >= deadline:
                if final:
                    return
                raise _AbortError("미체결 취소가 확인되지 않았습니다")
            self._sleep(self.policy.fill_check_interval.total_seconds())

    # 내부 - 마무리

    def _fail_before(self, run: RunRecord, reason: str) -> None:
        now = self._now()
        self._runs.update(
            run.id, now=now, status=RunStatus.FAILED_BEFORE, active_key=None, message=reason
        )
        self._notify_quietly(
            "주문하지 않았습니다",
            [f"실행 {run.id}번: {reason}", "다음 실행 때 다시 시도합니다."],
        )

    def _fail_after_or_before(self, run: RunRecord, reason: str) -> None:
        self._refresh_open(run.id)
        orders = self._runs.orders(run.id)
        placed = [
            o
            for o in orders
            if o.order_no is not None or OrderState(o.status) == OrderState.UNKNOWN
        ]
        if not placed:
            self._fail_before(run, reason)
            return
        spent = sum(o.filled_amount for o in orders)
        self._runs.update(
            run.id,
            now=self._now(),
            status=RunStatus.FAILED_AFTER,
            active_key=None,
            spent=spent,
            message=reason,
        )
        self._notify_quietly(
            "실행을 멈췄습니다. 확인이 필요합니다",
            [
                f"실행 {run.id}번: {reason}",
                *self._order_summary(orders),
                "증권사 앱에서 주문을 확인한 뒤 확인 처리(이월 또는 다시 매수)를 해 주세요.",
            ],
        )
        self._write_summary(self._get(run.id))

    def _finish(self, run: RunRecord, status: RunStatus, note: str | None) -> None:
        now = self._now()
        orders = self._runs.orders(run.id)
        spent = sum(o.filled_amount for o in orders)
        carry_out = run.budget - spent
        self._runs.add_carry(
            run_id=run.id,
            amount=carry_out - run.carry_in,
            reason=f"실행 {run.id}번 {RUN_STATUS_LABELS[status]}",
            now=now,
        )
        self._runs.update(
            run.id,
            now=now,
            status=status,
            active_key=None,
            spent=spent,
            message=note,
        )
        title = {
            RunStatus.COMPLETED: "체결을 마쳤습니다",
            RunStatus.PARTIAL: "일부만 체결되었습니다",
            RunStatus.STOPPED: "실행을 정지했습니다",
        }.get(status, RUN_STATUS_LABELS[status])
        lines = [f"실행 {run.id}번 ({KIND_LABELS[run.kind]} 매수)"]
        if note:
            lines.append(note)
        lines.extend(self._order_summary(orders))
        lines.append(
            f"투입 금액 {won(run.budget)}, 체결 금액 {won(spent)}, 남은 금액(이월) {won(carry_out)}"
        )
        lines.append(f"다음 정기 매수 이월액 합계 {won(self.carry_balance())}")
        self._notify_quietly(title, lines)
        self._write_summary(self._get(run.id))

    def _order_summary(self, orders: list[RunOrderRecord]) -> list[str]:
        lines = []
        for code in sorted({o.stock_code for o in orders}):
            own = [o for o in orders if o.stock_code == code]
            quantity = sum(o.filled_quantity for o in own)
            amount = sum(o.filled_amount for o in own)
            average = amount // quantity if quantity else 0
            reorders = max(o.attempt for o in own)
            unfilled = sum(o.canceled_quantity for o in own if o.status != OrderState.NOT_PLACED)
            line = f"- {code}: {quantity}주 체결, 평균 {won(average)}, {won(amount)}"
            if reorders:
                line += f", 재주문 {reorders}회"
            if unfilled:
                line += f", 취소·미체결 {unfilled}주"
            unknown = [o for o in own if o.status == OrderState.UNKNOWN]
            if unknown:
                line += ", 확인 필요 주문 있음"
            lines.append(line)
        return lines

    def _write_summary(self, run: RunRecord) -> None:
        view = self._view(run)
        moment = run.created_at.astimezone(KST)
        lines = [
            f"실행 {run.id}번 ({KIND_LABELS[run.kind]} 매수, {self.mode})",
            f"시작 {moment:%Y-%m-%d %H:%M:%S}, 상태 {view.status_label}",
            f"투입 금액 {won(run.budget)} (이월 사용 {won(run.carry_in)}), 체결 {won(run.spent)}",
        ]
        if view.carry_out is not None:
            lines.append(f"남은 금액(이월) {won(view.carry_out)}")
        if run.message:
            lines.append(f"메모: {run.message}")
        lines.append("")
        lines.append("주문번호 | 종목 | 차수 | 수량 | 조회가 | 상태 | 체결 수량 | 체결 금액 | 취소")
        for order in view.orders:
            lines.append(
                f"{order.order_no or '-'} | {order.stock_code} | {order.attempt} | "
                f"{order.quantity} | "
                f"{order.quoted_price} | {order.status_label} | {order.filled_quantity} | "
                f"{order.filled_amount} | {order.canceled_quantity}"
            )
        self._summary_dir.mkdir(parents=True, exist_ok=True)
        path = self._summary_dir / f"{moment:%Y%m%d}-run{run.id}.txt"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def _notify_quietly(self, title: str, lines: list[str]) -> None:
        try:
            self._notifier.send(compose(self.mode, title, lines))
        except NotifyError:
            return

    def _get(self, run_id: int) -> RunRecord:
        run = self._runs.get(run_id)
        if run is None:
            raise RunError(f"실행 {run_id}번을 찾을 수 없습니다")
        return run

    def _view(self, run: RunRecord) -> RunView:
        status = RunStatus(run.status)
        rebalance = run.kind in REBALANCE_KINDS
        finished = not rebalance and (
            status in MONTH_DONE or (status == RunStatus.FAILED_AFTER and run.resolution == "carry")
        )
        orders = tuple(
            OrderLine(
                id=o.id,
                stock_code=o.stock_code,
                attempt=o.attempt,
                quantity=o.quantity,
                quoted_price=o.quoted_price,
                order_no=o.order_no,
                status=o.status,
                status_label=ORDER_STATE_LABELS[OrderState(o.status)],
                filled_quantity=o.filled_quantity,
                filled_amount=o.filled_amount,
                canceled_quantity=o.canceled_quantity,
                message=o.message,
            )
            for o in self._runs.orders(run.id)
        )
        return RunView(
            id=run.id,
            kind=run.kind,
            kind_label=KIND_LABELS[run.kind],
            month=run.month,
            status=status.value,
            status_label=RUN_STATUS_LABELS[status],
            budget=run.budget,
            carry_in=run.carry_in,
            spent=run.spent,
            carry_out=run.budget - run.spent if finished else None,
            scheduled_on=run.scheduled_on,
            created_at=run.created_at.astimezone(KST),
            resolution=run.resolution,
            message=run.message,
            can_cancel=status == RunStatus.RESERVED,
            can_stop=status in {RunStatus.PLANNED, *IN_FLIGHT} and run.stop_requested_at is None,
            can_resolve=not rebalance
            and status == RunStatus.FAILED_AFTER
            and run.resolution is None,
            orders=orders,
        )
