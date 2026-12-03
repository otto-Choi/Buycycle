import contextlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from buycycle.config import TradingMode
from buycycle.core.broker.models import Broker, BrokerError
from buycycle.core.calendar import MarketCalendar
from buycycle.core.db.runs import DuplicateRunError, RunRecord, RunRepository
from buycycle.core.notify.models import Notifier, NotifyError
from buycycle.core.rebalance.plan import WEIGHT_SCALE, PlanError, build_plan
from buycycle.core.rebalance.sells import Position, plan_sells
from buycycle.services.messages import compose, won
from buycycle.services.runs import (
    IN_FLIGHT,
    KIND_LABELS,
    OrderState,
    RunError,
    RunService,
    RunStatus,
    RunView,
    month_key,
)
from buycycle.services.trading_hours import is_order_window, local_date

METHOD_KINDS = {"diff": "rebal", "all": "liquid"}
CASH_USE_PERCENT = 99
SELL_CHECK_ATTEMPTS = 30
SELL_CHECK_SECONDS = 30


@dataclass(frozen=True)
class RebalanceLine:
    stock_code: str
    target_bp: int
    quantity: int
    price: int
    value: int
    current_bp: int
    sell_quantity: int
    buy_quantity: int
    expected_bp: int


@dataclass(frozen=True)
class RebalancePreview:
    method: str
    lines: tuple[RebalanceLine, ...]
    cash: int
    reserved_monthly: int
    sell_amount: int
    buy_amount: int

    @property
    def sells(self) -> dict[str, int]:
        return {line.stock_code: line.sell_quantity for line in self.lines if line.sell_quantity}

    def summary(self) -> list[str]:
        rows = [
            f"- {line.stock_code}: 목표 {line.target_bp / 100:.2f}%, "
            f"현재 {line.current_bp / 100:.2f}%"
            + (f", 매도 {line.sell_quantity}주" if line.sell_quantity else "")
            + (f", 매수 예상 {line.buy_quantity}주" if line.buy_quantity else "")
            + f" → {line.expected_bp / 100:.2f}%"
            for line in self.lines
        ]
        return [
            *rows,
            f"주문가능금액 {won(self.cash)}, 정기 매수 몫 {won(self.reserved_monthly)} 제외",
            f"예상 매도 {won(self.sell_amount)}, 매도 뒤 매수 {won(self.buy_amount)}",
        ]


class RebalanceError(Exception):
    pass


class RebalanceService:
    def __init__(
        self,
        *,
        broker: Broker,
        runs: RunRepository,
        run_service: RunService,
        calendar: MarketCalendar,
        notifier: Notifier,
        mode: TradingMode,
        backup: Callable[[datetime], object],
        now: Callable[[], datetime],
        sleep: Callable[[float], None],
    ) -> None:
        self._broker = broker
        self._runs = runs
        self._run_service = run_service
        self._calendar = calendar
        self._notifier = notifier
        self._mode = mode
        self._backup = backup
        self._now = now
        self._sleep = sleep

    def preview(self, method: str) -> RebalancePreview:
        self._require_paper()
        if method not in METHOD_KINDS:
            raise RebalanceError("정리 방식은 diff(차이분만) 또는 all(전량)만 고를 수 있습니다")
        try:
            targets = self._run_service.current_targets()
        except RunError as error:
            raise RebalanceError(str(error)) from error
        try:
            holdings = {h.stock_code: h for h in self._broker.get_holdings() if h.quantity > 0}
            prices = {code: self._broker.get_price(code) for code in sorted(targets)}
            prices.update({code: h.price for code, h in holdings.items() if code not in prices})
            first = min(code for code, weight in targets.items() if weight > 0)
            cash = self._broker.get_orderable_cash(first, prices[first])
        except BrokerError as error:
            raise RebalanceError(f"잔고·시세 조회 실패: {error}") from error
        reserved = self._run_service.pending_auto_budget()
        positions = {
            code: Position(h.quantity, prices[code], h.sellable_quantity)
            for code, h in holdings.items()
        }
        try:
            sells = plan_sells(targets, positions, cash - reserved, sell_all=method == "all")
        except PlanError as error:
            raise RebalanceError(str(error)) from error
        sell_amount = sum(quantity * prices[code] for code, quantity in sells.items())
        buy_amount = max(cash - reserved + sell_amount, 0) * CASH_USE_PERCENT // 100
        after = {
            code: (p.quantity - sells.get(code, 0)) * p.price
            for code, p in positions.items()
            if code in targets
        }
        plan = build_plan(targets, after, {c: prices[c] for c in targets}, buy_amount)
        buys = plan.quantities()
        codes = sorted(set(targets) | set(positions))
        before_total = sum(p.quantity * p.price for p in positions.values())
        final = {
            code: (positions[code].quantity if code in positions else 0) * prices[code]
            - sells.get(code, 0) * prices[code]
            + buys.get(code, 0) * prices[code]
            for code in codes
        }
        final_total = sum(final.values())
        lines = tuple(
            RebalanceLine(
                stock_code=code,
                target_bp=targets.get(code, 0),
                quantity=positions[code].quantity if code in positions else 0,
                price=prices[code],
                value=positions[code].quantity * prices[code] if code in positions else 0,
                current_bp=_bp(
                    positions[code].quantity * prices[code] if code in positions else 0,
                    before_total,
                ),
                sell_quantity=sells.get(code, 0),
                buy_quantity=buys.get(code, 0),
                expected_bp=_bp(final[code], final_total),
            )
            for code in codes
        )
        return RebalancePreview(method, lines, cash, reserved, sell_amount, buy_amount)

    def request(self, method: str, request_key: str) -> RunView:
        self._require_paper()
        if method not in METHOD_KINDS:
            raise RebalanceError("정리 방식은 diff(차이분만) 또는 all(전량)만 고를 수 있습니다")
        existing = self._runs.find_by_request_key(request_key)
        if existing is not None:
            return self._run_service.get_run(existing.id)
        try:
            targets = self._run_service.current_targets()
            scheduled_on = self._run_service.next_order_day()
        except RunError as error:
            raise RebalanceError(str(error)) from error
        now = self._now()
        try:
            run = self._runs.create(
                kind=METHOD_KINDS[method],
                month=month_key(scheduled_on),
                mode=self._mode,
                status=RunStatus.RESERVED,
                budget=0,
                carry_in=0,
                targets=targets,
                now=now,
                request_key=request_key,
                scheduled_on=scheduled_on,
            )
        except DuplicateRunError as error:
            found = self._runs.find_by_request_key(request_key)
            if found is None:
                raise RebalanceError(str(error)) from error
            return self._run_service.get_run(found.id)
        when = "오늘 장중" if scheduled_on == local_date(now) else f"{scheduled_on} 장중"
        self._notify(
            f"{KIND_LABELS[run.kind]} 요청을 받았습니다",
            [f"실행 {run.id}번, {when}에 매도 후 목표 비중대로 매수합니다"],
        )
        return self._run_service.get_run(run.id)

    def run_due(self) -> list[str]:
        now = self._now()
        if not is_order_window(now, self._calendar):
            return []
        today = local_date(now)
        results: list[str] = []
        for kind in sorted(METHOD_KINDS.values()):
            for run in self._runs.list_by_status([RunStatus.RESERVED], kind=kind):
                if run.scheduled_on is not None and run.scheduled_on <= today:
                    results.extend(self._execute(run))
            for run in self._runs.list_by_status(IN_FLIGHT, kind=kind):
                self._fail(
                    run,
                    RunStatus.FAILED_AFTER,
                    "실행 중에 멈췄습니다. 잔고를 확인한 뒤 다시 요청해 주세요",
                )
        return results

    def _execute(self, run: RunRecord) -> list[str]:
        if not self._runs.claim(run.id, [RunStatus.RESERVED], RunStatus.ORDERING, self._now()):
            return []
        label = f"실행 {run.id}번 ({KIND_LABELS[run.kind]})"
        method = "all" if run.kind == "liquid" else "diff"
        try:
            preview = self.preview(method)
        except RebalanceError as error:
            return [self._fail(run, RunStatus.FAILED_BEFORE, str(error))]
        if self._stop_requested(run.id):
            return [self._fail(run, RunStatus.STOPPED, "주문 전에 정지했습니다")]
        sells = preview.sells
        self._runs.update(run.id, now=self._now(), planned=sells)
        if sells:
            try:
                self._notifier.send(
                    compose(self._mode, f"곧 {KIND_LABELS[run.kind]}합니다", preview.summary())
                )
            except NotifyError as error:
                return [
                    self._fail(
                        run,
                        RunStatus.FAILED_BEFORE,
                        f"알림을 보내지 못해 매도하지 않았습니다: {error}",
                    )
                ]
            self._backup(self._now())
            failed = self._sell(run, preview)
            if failed:
                return [self._fail(run, RunStatus.FAILED_AFTER, "일부 매도 실패: " + failed)]
            if not self._wait_until_sold(run, preview):
                return [
                    self._fail(
                        run,
                        RunStatus.FAILED_AFTER,
                        "15분 안에 매도 체결이 확인되지 않아 매수하지 않았습니다",
                    )
                ]
        lines = [f"{label}: {len(sells)}종목 매도 체결 확인" if sells else f"{label}: 매도 없음"]
        try:
            amount = self._buy_amount(preview)
        except RebalanceError as error:
            return [*lines, self._fail(run, RunStatus.FAILED_AFTER, str(error))]
        if amount > 0:
            try:
                buy = self._run_service.request_manual(amount, f"rebalance-{run.id}", True)
                lines.extend(self._run_service.run_due())
            except RunError as error:
                return [*lines, self._fail(run, RunStatus.FAILED_AFTER, f"매수 실패: {error}")]
            note = f"매수는 실행 {buy.id}번 ({won(amount)})"
        else:
            note = "매수할 금액이 없습니다"
        self._runs.update(run.id, now=self._now(), status=RunStatus.COMPLETED, message=note)
        self._notify(f"{KIND_LABELS[run.kind]}를 마쳤습니다", [label, note])
        return [*lines, f"{label}: {note}"]

    def _sell(self, run: RunRecord, preview: RebalancePreview) -> str:
        prices = {line.stock_code: line.price for line in preview.lines}
        failures = []
        for code, quantity in preview.sells.items():
            order = self._runs.add_order(
                run_id=run.id,
                stock_code=code,
                attempt=1,
                quantity=quantity,
                quoted_price=prices[code],
                status=OrderState.ORDERING,
                now=self._now(),
            )
            try:
                ack = self._broker.sell_market(code, quantity)
            except BrokerError as error:
                self._runs.update_order(
                    order.id, now=self._now(), status=OrderState.REJECTED, message=str(error)
                )
                failures.append(f"{code}({error})")
            else:
                self._runs.update_order(
                    order.id,
                    now=self._now(),
                    status=OrderState.SUBMITTED,
                    order_no=ack.order_no,
                    org_no=ack.org_no,
                    message="매도",
                )
        return ", ".join(failures)

    def _wait_until_sold(self, run: RunRecord, preview: RebalancePreview) -> bool:
        expected = {
            line.stock_code: line.quantity - line.sell_quantity
            for line in preview.lines
            if line.sell_quantity
        }
        for attempt in range(SELL_CHECK_ATTEMPTS):
            if attempt:
                self._sleep(SELL_CHECK_SECONDS)
            try:
                held = {h.stock_code: h.quantity for h in self._broker.get_holdings()}
            except BrokerError:
                continue
            if all(held.get(code, 0) <= left for code, left in expected.items()):
                for order in self._runs.orders(run.id):
                    self._runs.update_order(
                        order.id,
                        now=self._now(),
                        status=OrderState.FILLED,
                        filled_quantity=order.quantity,
                        filled_amount=order.quantity * order.quoted_price,
                        message="매도 (체결 금액은 조회가 기준 추정)",
                    )
                return True
        return False

    def _buy_amount(self, preview: RebalancePreview) -> int:
        code = next(line.stock_code for line in preview.lines if line.target_bp > 0)
        try:
            price = self._broker.get_price(code)
            cash = self._broker.get_orderable_cash(code, price)
        except BrokerError as error:
            raise RebalanceError(f"주문가능금액 조회 실패: {error}") from error
        reserved = self._run_service.pending_auto_budget()
        return max(cash - reserved, 0) * CASH_USE_PERCENT // 100

    def _stop_requested(self, run_id: int) -> bool:
        run = self._runs.get(run_id)
        return run is not None and run.stop_requested_at is not None

    def _fail(self, run: RunRecord, status: RunStatus, reason: str) -> str:
        self._runs.update(run.id, now=self._now(), status=status, message=reason)
        label = f"실행 {run.id}번 ({KIND_LABELS[run.kind]})"
        self._notify(f"{KIND_LABELS[run.kind]}를 멈췄습니다", [label, reason])
        return f"{label}: {reason}"

    def _notify(self, title: str, lines: list[str]) -> None:
        with contextlib.suppress(NotifyError):
            self._notifier.send(compose(self._mode, title, lines))

    def _require_paper(self) -> None:
        if self._mode != "paper":
            raise RebalanceError("정리는 아직 모의투자에서만 쓸 수 있습니다")


def _bp(value: int, total: int) -> int:
    if total <= 0:
        return 0
    return (value * WEIGHT_SCALE + total // 2) // total
