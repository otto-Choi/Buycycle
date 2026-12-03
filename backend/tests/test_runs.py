from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from buycycle.core.broker.fake import FakeBroker
from buycycle.core.broker.models import (
    OrderAck,
    OrderRejectedError,
    OrderStatusUnknownError,
)
from buycycle.core.calendar import KrxCalendar
from buycycle.core.db.runs import RunRepository
from buycycle.core.db.targets import TargetRepository
from buycycle.core.notify.models import NotifyError
from buycycle.services.runs import RunError, RunPolicy, RunService
from buycycle.services.trading_hours import KST

TARGETS = {"069500": 6000, "360750": 4000}
PRICES = {"069500": 30_000, "360750": 20_000}
FIRST_DAY_OPEN = datetime(2027, 1, 4, 9, 35, tzinfo=KST)
EVENING_BEFORE = datetime(2026, 12, 30, 18, 0, tzinfo=KST)


class Clock:
    def __init__(self, start: datetime) -> None:
        self.current = start
        self.on_sleep: Callable[[], None] | None = None

    def now(self) -> datetime:
        return self.current

    def sleep(self, seconds: float) -> None:
        self.current += timedelta(seconds=seconds)
        if self.on_sleep is not None:
            self.on_sleep()


class Notifier:
    def __init__(self) -> None:
        self.messages: list[str] = []
        self.fail = False

    def send(self, text: str) -> None:
        if self.fail:
            raise NotifyError("전송 실패")
        self.messages.append(text)

    def titles(self) -> list[str]:
        return [message.splitlines()[0] for message in self.messages]


class Env:
    def __init__(
        self, sessions: sessionmaker[Session], tmp_path: Path, broker: FakeBroker | None = None
    ) -> None:
        self.clock = Clock(FIRST_DAY_OPEN)
        self.broker = broker or FakeBroker(prices=dict(PRICES), cash=10_000_000)
        self.notifier = Notifier()
        self.runs = RunRepository(sessions)
        self.backups: list[datetime] = []
        TargetRepository(sessions).replace(TARGETS, source="test", now=self.clock.now())
        self.service = RunService(
            broker=self.broker,
            runs=self.runs,
            targets=TargetRepository(sessions),
            calendar=KrxCalendar(),
            notifier=self.notifier,
            mode="paper",
            policy=RunPolicy(
                monthly_amount=1_500_000,
                max_single_run_amount=5_000_000,
                pre_order_wait=timedelta(minutes=10),
                fill_check_interval=timedelta(seconds=30),
                fill_timeout=timedelta(minutes=5),
                max_reorders=2,
            ),
            backup=self.backups.append,
            summary_dir=tmp_path / "runs",
            now=self.clock.now,
            sleep=self.clock.sleep,
        )


@pytest.fixture
def env(sessions: sessionmaker[Session], tmp_path: Path) -> Env:
    return Env(sessions, tmp_path)


def test_first_trading_day_run_completes_and_carries_leftover(env: Env) -> None:
    results = env.service.run_due()

    run = env.service.list_runs()[0]
    assert results == [f"실행 {run.id}번: 완료"]
    assert (run.kind, run.month, run.status) == ("auto", "2027-01", "completed")
    assert {o.stock_code: o.filled_quantity for o in run.orders} == {"069500": 30, "360750": 30}
    assert run.spent == 1_500_000 and run.carry_out == 0
    assert env.notifier.titles() == [
        "[모의투자] 01월 04일 정기 매수 계획",
        "[모의투자] 곧 주문합니다",
        "[모의투자] 체결을 마쳤습니다",
    ]
    assert env.clock.now() >= FIRST_DAY_OPEN + timedelta(minutes=10)
    assert len(env.backups) == 1


def test_month_runs_once(env: Env) -> None:
    env.service.run_due()
    orders_before = len(env.broker.orders)

    assert env.service.run_due() == ["실행할 매수가 없습니다"]
    assert len(env.broker.orders) == orders_before


def test_paper_rehearsal_runs_next_month_cycle_on_same_day(env: Env) -> None:
    env.service.run_due()
    orders_before = len(env.broker.orders)

    results = env.service.run_due("2027-02")

    run = env.service.list_runs()[0]
    assert results == [f"실행 {run.id}번: 완료"]
    assert (run.kind, run.month, run.status) == ("auto", "2027-02", "completed")
    assert len(env.broker.orders) > orders_before
    assert env.service.run_due("2027-02") == ["실행할 매수가 없습니다"]


def test_rehearsal_month_is_rejected_outside_paper(env: Env) -> None:
    env.service.mode = "live"

    with pytest.raises(RunError, match="모의투자에서만"):
        env.service.run_due("2027-02")
    with pytest.raises(RunError, match="모의투자에서만"):
        env.service.notify_plan("2027-02")
    assert env.broker.orders == {}


def test_evening_plan_notice_then_no_morning_repeat(env: Env) -> None:
    env.clock.current = EVENING_BEFORE
    assert "계획 알림" in env.service.notify_plan()
    env.clock.current = FIRST_DAY_OPEN

    env.service.run_due()

    assert env.notifier.titles()[0] == "[모의투자] 이번 달 정기 매수를 하지 못했습니다"
    assert env.notifier.titles().count("[모의투자] 01월 04일 정기 매수 계획") == 1


def test_no_order_outside_window_or_on_holiday(env: Env) -> None:
    env.clock.current = datetime(2027, 1, 4, 9, 0, tzinfo=KST)
    assert "장중" in env.service.run_due()[0]
    env.clock.current = datetime(2027, 1, 1, 10, 0, tzinfo=KST)
    assert "장중" in env.service.run_due()[0]
    assert env.broker.orders == {}


def test_short_cash_fails_before_and_retries_later(env: Env) -> None:
    env.broker.cash = 1_000_000

    assert "실패-주문 전" in env.service.run_due()[0]
    assert "[모의투자] 이체를 확인해 주세요" in env.notifier.titles()
    assert env.broker.orders == {}

    env.broker.cash = 2_000_000
    env.clock.current = datetime(2027, 1, 5, 9, 35, tzinfo=KST)
    assert env.service.run_due()[0].endswith("완료")


def test_notification_failure_means_no_order(env: Env) -> None:
    env.notifier.fail = True

    assert "실패-주문 전" in env.service.run_due()[0]
    assert env.broker.orders == {}


def test_partial_fill_is_canceled_and_reordered(env: Env) -> None:
    env.broker.fill_ratio_percent = 50

    env.service.run_due()

    run = env.service.list_runs()[0]
    assert run.status == "partial"
    filled = {
        code: sum(o.filled_quantity for o in run.orders if o.stock_code == code)
        for code in ("069500", "360750")
    }
    assert filled == {"069500": 26, "360750": 26}
    assert max(o.attempt for o in run.orders) == 2
    assert run.carry_out == 1_500_000 - run.spent
    assert env.service.carry_balance() == run.carry_out
    assert "재주문 2회" in env.notifier.messages[-1]


def test_reorder_that_fills_completes(env: Env) -> None:
    env.broker.fill_ratio_percent = 50
    env.clock.on_sleep = lambda: (
        setattr(env.broker, "fill_ratio_percent", 100)
        if any(o.canceled for o in env.broker.orders.values())
        else None
    )

    env.service.run_due()

    assert env.service.list_runs()[0].status == "completed"


def test_stop_during_wait_prevents_orders(env: Env) -> None:
    def stop() -> None:
        env.service.request_stop()

    env.clock.on_sleep = stop

    assert env.service.run_due()[0].endswith("정지")

    run = env.service.list_runs()[0]
    assert run.status == "stopped" and run.orders == ()
    assert env.broker.orders == {}
    assert env.service.carry_balance() == 1_500_000
    env.clock.on_sleep = None
    env.clock.current = datetime(2027, 1, 5, 9, 35, tzinfo=KST)
    assert env.service.run_due() == ["실행할 매수가 없습니다"]


def test_stop_planned_run_after_evening_notice(env: Env) -> None:
    env.clock.current = EVENING_BEFORE
    env.service.notify_plan()

    stopped = env.service.request_stop()

    assert [run.status for run in stopped] == ["stopped"]
    env.clock.current = FIRST_DAY_OPEN
    assert env.service.run_due() == ["실행할 매수가 없습니다"]


class RejectSecond(FakeBroker):
    def buy_market(self, stock_code: str, quantity: int) -> OrderAck:
        if self.orders:
            raise OrderRejectedError("[APBK1234] 알 수 없는 거부")
        return super().buy_market(stock_code, quantity)


def test_rejection_after_first_order_blocks_month_until_resolved(
    sessions: sessionmaker[Session], tmp_path: Path
) -> None:
    env = Env(sessions, tmp_path, RejectSecond(prices=dict(PRICES), cash=10_000_000))

    assert "중단" in env.service.run_due()[0]
    run = env.service.list_runs()[0]
    assert run.status == "failed_after" and run.can_resolve
    assert run.spent == 900_000

    env.clock.current = datetime(2027, 1, 5, 9, 35, tzinfo=KST)
    assert "확인 처리" in env.service.run_due()[0]

    env.service.resolve(run.id, "rebuy")
    env.broker = env.service._broker = FakeBroker(prices=dict(PRICES), cash=10_000_000)
    env.service.run_due()

    rebuy = env.service.list_runs()[0]
    assert rebuy.id != run.id and rebuy.budget == 600_000 and rebuy.status == "completed"
    assert env.service.carry_balance() == 0


def test_resolve_carry_ends_month(sessions: sessionmaker[Session], tmp_path: Path) -> None:
    env = Env(sessions, tmp_path, RejectSecond(prices=dict(PRICES), cash=10_000_000))
    env.service.run_due()
    run = env.service.list_runs()[0]

    env.service.resolve(run.id, "carry")

    assert env.service.carry_balance() == 600_000
    assert env.service.month_state("2027-01").done


def test_first_order_rejected_is_failed_before(
    sessions: sessionmaker[Session], tmp_path: Path
) -> None:
    class RejectAll(FakeBroker):
        def buy_market(self, stock_code: str, quantity: int) -> OrderAck:
            raise OrderRejectedError("[APBK0919] 주문가능금액을 초과 했습니다")

    env = Env(sessions, tmp_path, RejectAll(prices=dict(PRICES), cash=10_000_000))

    assert "중단" in env.service.run_due()[0]
    assert env.service.list_runs()[0].status == "failed_before"


class SilentOnce(FakeBroker):
    placed_silently = False
    record_order = True

    def buy_market(self, stock_code: str, quantity: int) -> OrderAck:
        if not self.placed_silently:
            self.placed_silently = True
            if self.record_order:
                super().buy_market(stock_code, quantity)
            raise OrderStatusUnknownError("응답 없음")
        return super().buy_market(stock_code, quantity)


def test_unknown_order_found_in_list_is_adopted(
    sessions: sessionmaker[Session], tmp_path: Path
) -> None:
    broker = SilentOnce(prices=dict(PRICES), cash=10_000_000)
    env = Env(sessions, tmp_path, broker)

    env.service.run_due()

    run = env.service.list_runs()[0]
    assert run.status == "completed"
    assert len(broker.orders) == 2
    assert all(o.order_no for o in run.orders)


def test_unknown_order_missing_from_list_is_reordered(
    sessions: sessionmaker[Session], tmp_path: Path
) -> None:
    broker = SilentOnce(prices=dict(PRICES), cash=10_000_000)
    broker.record_order = False
    env = Env(sessions, tmp_path, broker)

    env.service.run_due()

    run = env.service.list_runs()[0]
    assert run.status == "completed"
    assert run.orders[0].status == "not_placed"
    assert len(broker.orders) == 2


def test_overshoot_reduces_next_month_budget(env: Env) -> None:
    env.broker.slippage = 100

    env.service.run_due()

    assert env.service.carry_balance() == -6_000
    env.clock.current = datetime(2027, 2, 1, 9, 35, tzinfo=KST)
    env.broker.slippage = 0
    env.service.run_due()
    assert env.service.list_runs()[0].budget == 1_494_000


def test_halted_stock_is_excluded_and_carried(env: Env) -> None:
    env.broker.prices["360750"] = 0

    env.service.run_due()

    run = env.service.list_runs()[0]
    assert {o.stock_code for o in run.orders} == {"069500"}
    assert "제외" in env.notifier.messages[1]
    assert run.carry_out == run.budget - run.spent > 0


def test_manual_request_over_cap_needs_confirmation(env: Env) -> None:
    with pytest.raises(RunError, match="상한"):
        env.service.request_manual(6_000_000, "k1")

    run = env.service.request_manual(6_000_000, "k1", confirm_large=True)
    assert run.status == "reserved"


def test_manual_request_runs_after_auto_and_carries_leftover(env: Env) -> None:
    manual = env.service.request_manual(100_000, "key")
    again = env.service.request_manual(100_000, "key")
    assert manual.id == again.id and manual.scheduled_on == date(2027, 1, 4)

    results = env.service.run_due()

    assert len(results) == 2
    done = env.service.get_run(manual.id)
    assert done.status == "completed" and done.kind == "manual"
    assert env.service.carry_balance() == done.carry_out
    assert env.notifier.messages[-1].count("임의") >= 1


def test_manual_request_after_hours_is_reserved_and_cancelable(env: Env) -> None:
    env.clock.current = datetime(2027, 1, 4, 16, 0, tzinfo=KST)

    run = env.service.request_manual(100_000, "key")

    assert run.status == "reserved" and run.scheduled_on == date(2027, 1, 5)
    canceled = env.service.cancel_reservation(run.id)
    assert canceled.status == "canceled"
    with pytest.raises(RunError):
        env.service.cancel_reservation(run.id)


def test_interrupted_ordering_run_becomes_failed_after(env: Env) -> None:
    env.clock.current = EVENING_BEFORE
    env.service.notify_plan()
    run_id = env.service.list_runs()[0].id
    env.runs.claim(run_id, ["planned"], "ordering", env.clock.now())
    env.clock.current = FIRST_DAY_OPEN

    env.service.run_due()

    assert env.service.get_run(run_id).status == "failed_after"
    assert env.broker.orders == {}


def test_preview_shows_monthly_plus_carry(env: Env) -> None:
    preview = env.service.preview()

    assert preview.budget == 1_500_000
    assert preview.plan.quantities() == {"069500": 30, "360750": 30}
