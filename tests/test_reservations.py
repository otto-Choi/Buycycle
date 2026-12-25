from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy.orm import Session, sessionmaker

from buycycle.core.broker.fake import FakeBroker
from buycycle.core.broker.models import (
    BrokerError,
    OrderAck,
    OrderFill,
    OrderRejectedError,
    OrderStatusUnknownError,
)
from buycycle.core.db.repository import (
    CarryRepository,
    OrderRepository,
    ReservationRepository,
    RunnerSwitchRepository,
)
from buycycle.core.rebalance.quantity import RebalanceMode
from buycycle.services.orders import OrderService, TradeError
from buycycle.services.rebalance import RebalanceService
from buycycle.services.reservations import (
    ORDER_STEP_TEXT,
    PLAN_ALERT_TEXT,
    RUN_FAILED_TEXT,
    RUNNER_OFF_TEXT,
    ReservationService,
    Resolution,
)
from buycycle.services.trading_hours import KST
from notifiers import ListNotifier, list_alerts

TARGETS = {"069500": 6000, "360750": 4000}
FRIDAY_EVENING = datetime(2026, 12, 4, 20, 0, tzinfo=KST)
MONDAY_MORNING = datetime(2026, 12, 7, 9, 20, tzinfo=KST)


def weekday(day: date) -> bool:
    return day.weekday() < 5


def next_weekday(day: date) -> date:
    day += timedelta(days=1)
    while not weekday(day):
        day += timedelta(days=1)
    return day


@dataclass
class OnceLostBroker(FakeBroker):
    lose: set[str] = field(default_factory=set)

    def buy_market(self, stock_code: str, quantity: int) -> OrderAck:
        if stock_code in self.lose:
            self.lose.remove(stock_code)
            raise OrderStatusUnknownError("응답 없음")
        return super().buy_market(stock_code, quantity)


class Clock:
    def __init__(self, moment: datetime) -> None:
        self.moment = moment
        self.slept: list[float] = []
        self.during_sleep: Callable[[], object] = lambda: None

    def now(self) -> datetime:
        return self.moment

    def sleep(self, seconds: float) -> None:
        self.during_sleep()
        self.slept.append(seconds)
        self.moment += timedelta(seconds=seconds)


class ListInbox:
    def __init__(self) -> None:
        self.messages: list[str] = []

    def read(self) -> list[str]:
        texts, self.messages = self.messages, []
        return texts


class BrokenInbox(ListInbox):
    def read(self) -> list[str]:
        raise RuntimeError("끊김")


def make(
    sessions: sessionmaker[Session],
    broker: FakeBroker,
    clock: Clock,
    monthly_amount: int = 0,
    inbox: ListInbox | None = None,
) -> tuple[ReservationService, ListNotifier]:
    alerts, notifier = list_alerts()
    orders = OrderRepository(sessions)
    rebalance = RebalanceService(
        broker,
        orders,
        "paper",
        alerts,
        lambda moment: None,
        lambda: TARGETS,
        now=clock.now,
        sleep=lambda seconds: None,
    )
    service = ReservationService(
        rebalance,
        OrderService(broker, orders, "paper", alerts, lambda moment: None, now=clock.now),
        ReservationRepository(sessions),
        CarryRepository(sessions),
        RunnerSwitchRepository(sessions, default=True),
        alerts,
        weekday,
        next_weekday,
        monthly_amount=monthly_amount,
        now=clock.now,
        sleep=clock.sleep,
        inbox=inbox,
    )
    return service, notifier


def test_evening_plan_then_morning_order_with_ten_minute_wait(
    sessions: sessionmaker[Session],
) -> None:
    broker = FakeBroker(holdings={"069500": 80})
    clock = Clock(datetime(2026, 12, 4, 18, 5, tzinfo=KST))
    service, notifier = make(sessions, broker, clock)

    reservation, plan = service.reserve(RebalanceMode.BUY, 1_000_000)
    assert (reservation.trade_date, reservation.status_label) == (date(2026, 12, 7), "예약됨")
    assert plan.buy_amount > 0

    clock.moment = FRIDAY_EVENING
    assert service.run() == ["예약 1번: 계획 알림 보냄"]
    assert "내일 예약 거래 계획 (예약 1번, 거래일 2026-12-07)" in notifier.sent[0]
    assert service.run() == []

    clock.moment = MONDAY_MORNING
    log = service.run()

    assert clock.slept == [600, 30]
    assert "09:30에 주문합니다" in notifier.sent[1]
    assert log == ["예약 1번: 완료 주문 1번 체결 완료, 주문 2번 체결 완료"]
    assert "예약 1번 체결 결과 (매수만)" in notifier.sent[-1]
    assert [code for code, _, _ in broker.orders.values()] == ["360750", "069500"]
    assert service.list_reservations()[0].status_label == "완료"


def test_first_trading_day_of_the_year_orders_after_the_late_open(
    sessions: sessionmaker[Session],
) -> None:
    broker = FakeBroker()
    clock = Clock(datetime(2026, 12, 30, 9, 0, tzinfo=KST))
    service, notifier = make(sessions, broker, clock)
    service.reserve(RebalanceMode.BUY, 1_000_000, date(2027, 1, 4))

    clock.moment = datetime(2027, 1, 4, 9, 55, tzinfo=KST)
    assert service.run() == []
    assert notifier.sent == []

    clock.moment = datetime(2027, 1, 4, 10, 0, tzinfo=KST)
    log = service.run()

    assert "10:30에 주문합니다" in notifier.sent[1]
    assert clock.slept[0] == 1800
    assert log[-1] == "예약 1번: 완료 주문 1번 체결 완료, 주문 2번 체결 완료"


@dataclass
class RejectingBroker(FakeBroker):
    rejecting: bool = True

    def buy_market(self, stock_code: str, quantity: int) -> OrderAck:
        if self.rejecting:
            raise OrderRejectedError("장운영시간이 아닙니다")
        return super().buy_market(stock_code, quantity)


def test_monthly_buy_that_bought_nothing_runs_again_the_next_trading_day(
    sessions: sessionmaker[Session],
) -> None:
    broker = RejectingBroker()
    clock = Clock(MONDAY_MORNING)
    service, notifier = make(sessions, broker, clock, monthly_amount=1_500_000)

    service.run()

    waiting = service.list_reservations()[0]
    assert (waiting.trade_date, waiting.status_label) == (date(2026, 12, 8), "예약됨")
    assert "2026-12-08에 다시 합니다" in notifier.sent[-1]
    assert "장운영시간이 아닙니다" in notifier.sent[-1]
    assert service.carry_balance() == 0

    broker.rejecting = False
    clock.moment = MONDAY_MORNING + timedelta(days=1)
    service.run()

    assert service.list_reservations()[0].status_label == "완료"
    assert len(broker.orders) == 2
    assert service.carry_balance() == 0


def test_no_cash_on_the_retry_day_waits_for_another_day(sessions: sessionmaker[Session]) -> None:
    broker = RejectingBroker()
    clock = Clock(MONDAY_MORNING)
    service, _ = make(sessions, broker, clock, monthly_amount=1_500_000)
    service.run()

    broker.cash = 0
    clock.moment = MONDAY_MORNING + timedelta(days=1)
    service.run()

    waiting = service.list_reservations()[0]
    assert (waiting.trade_date, waiting.status_label) == (date(2026, 12, 9), "예약됨")
    assert "이체 확인" in (waiting.message or "")


def test_monthly_buy_that_bought_nothing_on_the_last_day_is_carried(
    sessions: sessionmaker[Session],
) -> None:
    clock = Clock(datetime(2027, 1, 29, 9, 20, tzinfo=KST))
    service, _ = make(sessions, RejectingBroker(), clock, monthly_amount=1_500_000)

    service.run()

    assert service.list_reservations()[0].status_label == "일부 완료"
    assert service.carry_balance() == 1_500_000


def test_cancelled_during_the_wait_orders_nothing(sessions: sessionmaker[Session]) -> None:
    broker = FakeBroker(holdings={"069500": 80})
    clock = Clock(FRIDAY_EVENING)
    service, _ = make(sessions, broker, clock)
    reservation, _ = service.reserve(RebalanceMode.BUY, 1_000_000)
    clock.moment = MONDAY_MORNING
    clock.during_sleep = lambda: service.cancel(reservation.id)

    log = service.run()

    assert log[-1] == "예약 1번: 취소되었거나 다른 실행이 맡아 주문하지 않음"
    assert broker.orders == {}


def test_edit_during_the_wait_orders_the_new_terms_on_the_new_day(
    sessions: sessionmaker[Session],
) -> None:
    broker = FakeBroker(holdings={"069500": 80})
    clock = Clock(FRIDAY_EVENING)
    service, notifier = make(sessions, broker, clock)
    reservation, _ = service.reserve(RebalanceMode.BUY, 1_000_000)
    clock.moment = MONDAY_MORNING
    tuesday = date(2026, 12, 8)
    clock.during_sleep = lambda: service.edit(reservation.id, RebalanceMode.BUY, 500_000, tuesday)

    assert service.run()[-1] == "예약 1번: 취소되었거나 다른 실행이 맡아 주문하지 않음"
    assert broker.orders == {}
    [edited] = service.list_reservations()
    assert (edited.trade_date, edited.amount, edited.status_label) == (tuesday, 500_000, "예약됨")
    assert edited.message == "수정 전: 2026-12-07 매수만 1,000,000원"

    clock.during_sleep = lambda: None
    clock.moment = datetime(2026, 12, 8, 9, 20, tzinfo=KST)
    assert service.run()[-1].startswith("예약 1번: 완료")
    assert "오늘 예약 거래 계획 (예약 1번, 거래일 2026-12-08)" in "\n".join(notifier.sent)
    assert 0 < sum(qty * price for _, qty, price in broker.orders.values()) <= 500_000


def test_edit_keeps_monthly_rules_and_refuses_finished_reservations(
    sessions: sessionmaker[Session],
) -> None:
    clock = Clock(FRIDAY_EVENING)
    service, _ = make(sessions, FakeBroker(holdings={"069500": 80}), clock, 1_500_000)
    service.run()

    with pytest.raises(TradeError, match="매수만 방식에 금액"):
        service.edit(1, RebalanceMode.BOTH, None, date(2026, 12, 8))
    with pytest.raises(TradeError, match="2026-12 안이어야"):
        service.edit(1, RebalanceMode.BUY, 2_000_000, date(2027, 1, 4))
    edited, _ = service.edit(1, RebalanceMode.BUY, 2_000_000, date(2026, 12, 8))
    assert (edited.monthly, edited.amount, edited.trade_date) == (
        True,
        2_000_000,
        date(2026, 12, 8),
    )

    service.cancel(1)
    assert service.carry_balance() == 2_000_000
    with pytest.raises(TradeError, match="취소됨 상태라 수정할 수 없습니다"):
        service.edit(1, RebalanceMode.BUY, 1_000_000, date(2026, 12, 9))


def test_runner_off_sends_no_plan_and_orders_nothing(sessions: sessionmaker[Session]) -> None:
    broker = FakeBroker(holdings={"069500": 80})
    clock = Clock(FRIDAY_EVENING)
    service, notifier = make(sessions, broker, clock)
    service.reserve(RebalanceMode.BUY, 1_000_000)
    service.set_runner(False)

    assert service.run() == [RUNNER_OFF_TEXT]
    clock.moment = MONDAY_MORNING
    assert service.run() == [RUNNER_OFF_TEXT]
    assert (notifier.sent, broker.orders) == ([], {})

    service.set_runner(True)
    assert service.runner_enabled()
    assert service.run()[-1] == "예약 1번: 완료 주문 1번 체결 완료, 주문 2번 체결 완료"


def test_runner_keeps_the_last_run_for_the_dashboard(sessions: sessionmaker[Session]) -> None:
    broker = FakeBroker(holdings={"069500": 80})
    clock = Clock(FRIDAY_EVENING)
    service, _ = make(sessions, broker, clock, monthly_amount=1_500_000)
    assert service.runner_status().last_run_at is None

    lines = service.run()

    status = service.runner_status()
    assert (status.last_run_at, status.last_run) == (FRIDAY_EVENING, lines)
    assert (status.monthly_amount, status.carry_balance) == (1_500_000, 0)

    broken, _ = make(sessions, broker, clock, inbox=BrokenInbox())
    with pytest.raises(RuntimeError):
        broken.run()
    assert service.runner_status().last_run == [
        f"{RUN_FAILED_TEXT}: 예상하지 못한 오류 RuntimeError: 끊김"
    ]


def test_runner_turned_off_during_the_wait_orders_nothing(
    sessions: sessionmaker[Session],
) -> None:
    broker = FakeBroker(holdings={"069500": 80})
    clock = Clock(FRIDAY_EVENING)
    service, notifier = make(sessions, broker, clock)
    service.reserve(RebalanceMode.BUY, 1_000_000)
    clock.moment = MONDAY_MORNING
    clock.during_sleep = lambda: service.set_runner(False)

    assert service.run()[-1] == RUNNER_OFF_TEXT
    assert broker.orders == {}
    assert RUNNER_OFF_TEXT in notifier.sent[-1]
    assert service.list_reservations()[0].status_label == "계획 알림 보냄"


def test_telegram_cancel_during_the_wait_orders_nothing(sessions: sessionmaker[Session]) -> None:
    broker = FakeBroker(holdings={"069500": 80})
    clock = Clock(FRIDAY_EVENING)
    inbox = ListInbox()
    service, notifier = make(sessions, broker, clock, inbox=inbox)
    reservation, _ = service.reserve(RebalanceMode.BUY, 1_000_000)
    clock.moment = MONDAY_MORNING

    def send_on_first_poll() -> None:
        if not clock.slept:
            inbox.messages.extend(["/cancel", "안녕", f"/cancel {reservation.id}"])

    clock.during_sleep = send_on_first_poll

    log = service.run()

    assert "멈추려면 텔레그램 /cancel 1" in notifier.sent[1]
    assert clock.slept[0] == 15
    assert log[-3:] == [
        "텔레그램 /cancel: 멈출 예약 번호를 붙여 보내 주세요 (예: /cancel 1)",
        "텔레그램 /cancel: 예약 1번: 2026-12-07 매수만 1,000,000원, 취소됨",
        "예약 1번: 취소되었거나 다른 실행이 맡아 주문하지 않음",
    ]
    assert notifier.sent[-1].splitlines() == [
        "[모의투자]",
        "텔레그램 /cancel: 예약 1번: 2026-12-07 매수만 1,000,000원, 취소됨",
    ]
    assert broker.orders == {}


def test_telegram_cancel_sent_before_the_morning_run_stops_it(
    sessions: sessionmaker[Session],
) -> None:
    broker = FakeBroker(holdings={"069500": 80})
    clock = Clock(FRIDAY_EVENING)
    inbox = ListInbox()
    service, _ = make(sessions, broker, clock, inbox=inbox)
    service.reserve(RebalanceMode.BUY, 1_000_000)
    inbox.messages = ["/cancel 1", "/cancel@buycycle_bot 1", "/cancle 1", "그냥 글"]
    clock.moment = MONDAY_MORNING

    assert service.run() == [
        "텔레그램 /cancel: 예약 1번: 2026-12-07 매수만 1,000,000원, 취소됨",
        "텔레그램 /cancel: 예약 1번은 취소됨 상태라 취소할 수 없습니다",
        "텔레그램 /cancle: 모르는 명령입니다. 쓸 수 있는 명령은 /cancel 예약번호 (예약 거래 멈춤), "
        "/buy 금액 (다음 영업일 매수만 예약), "
        "/retry 예약번호 (주문 전에 실패한 임의 예약을 오늘 다시)",
    ]
    assert broker.orders == {}
    assert clock.slept == []


def test_telegram_buy_reserves_a_buy_only_for_the_next_trading_day(
    sessions: sessionmaker[Session],
) -> None:
    broker = FakeBroker(holdings={"069500": 80})
    clock = Clock(datetime(2026, 12, 4, 17, 0, tzinfo=KST))
    inbox = ListInbox()
    service, notifier = make(sessions, broker, clock, inbox=inbox)
    inbox.messages = ["/buy 1,000,000", "/buy@buycycle_bot 500000", "/buy", "/buy 0", "/buy 십만"]

    log = service.run()

    steps = f"{PLAN_ALERT_TEXT}, {ORDER_STEP_TEXT}합니다"
    usage = "텔레그램 /buy: 매수 금액(원)을 붙여 보내 주세요 (예: /buy 1000000)"
    assert log == [
        f"텔레그램 /buy: 예약 1번: 2026-12-07 매수만 1,000,000원, 예약됨. {steps}. "
        "멈추려면 /cancel 1",
        f"텔레그램 /buy: 예약 2번: 2026-12-07 매수만 500,000원, 예약됨. {steps}. "
        "멈추려면 /cancel 2",
        usage,
        usage,
        usage,
    ]
    assert [sent.splitlines()[-1] for sent in notifier.sent] == log
    assert [(r.mode, r.amount, r.status_label) for r in service.list_reservations()] == [
        (RebalanceMode.BUY, 500_000, "예약됨"),
        (RebalanceMode.BUY, 1_000_000, "예약됨"),
    ]
    assert broker.orders == {}


def test_missed_reservation_catches_up_on_the_next_trading_day(
    sessions: sessionmaker[Session],
) -> None:
    broker = FakeBroker(holdings={"069500": 80})
    clock = Clock(FRIDAY_EVENING)
    service, notifier = make(sessions, broker, clock)
    service.reserve(RebalanceMode.BUY, 1_000_000)

    clock.moment = datetime(2026, 12, 8, 11, 0, tzinfo=KST)
    service.run()

    assert "늦게 실행" in notifier.sent[1]
    assert service.list_reservations()[0].status_label == "완료"


def test_too_late_in_the_day_waits_for_the_next_run(sessions: sessionmaker[Session]) -> None:
    broker = FakeBroker(holdings={"069500": 80})
    clock = Clock(FRIDAY_EVENING)
    service, _ = make(sessions, broker, clock)
    service.reserve(RebalanceMode.BUY, 1_000_000)

    clock.moment = datetime(2026, 12, 7, 14, 55, tzinfo=KST)

    assert service.run() == ["예약 1번: 2026-12-07에 주문하지 못해 2026-12-08에 다시 합니다"]
    assert broker.orders == {}
    assert service.list_reservations()[0].trade_date == date(2026, 12, 8)


def test_missed_monthly_buy_is_alerted_once_and_moved_to_the_next_trading_day(
    sessions: sessionmaker[Session],
) -> None:
    clock = Clock(FRIDAY_EVENING)
    service, notifier = make(sessions, FakeBroker(holdings={"069500": 80}), clock, 1_500_000)
    service.run()
    clock.moment = datetime(2026, 12, 7, 20, 0, tzinfo=KST)

    assert service.run() == [
        "예약 1번: 2026-12-07에 주문하지 못해 2026-12-08에 다시 합니다",
        "예약 1번: 계획 알림 보냄",
    ]
    assert "⚠️ 정기 예약 1번 2026-12-07에 주문하지 못해" in notifier.sent[-2]
    assert "거래일 2026-12-08" in notifier.sent[-1]
    sent = len(notifier.sent)
    assert service.run() == []
    assert len(notifier.sent) == sent


def test_monthly_buy_missed_until_month_end_fails_and_carries_the_month(
    sessions: sessionmaker[Session],
) -> None:
    clock = Clock(FRIDAY_EVENING)
    service, notifier = make(sessions, FakeBroker(holdings={"069500": 80}), clock, 1_500_000)
    service.run()
    clock.moment = datetime(2026, 12, 31, 20, 0, tzinfo=KST)

    log = service.run()

    assert "예약 1번: 2026-12-07에 주문하지 못했고 그 달 안에 남은 거래일이 없어 멈춤" in log[1]
    december, january = service.list_reservations()[::-1]
    assert december.status_label == "실패"
    assert (january.trade_date, january.status_label) == (date(2027, 1, 1), "계획 알림 보냄")
    assert service.carry_balance() == 1_500_000
    assert "월 1,500,000원 + 이월 1,500,000원" in notifier.sent[-1]


@pytest.mark.parametrize(
    ("trade_date", "message"),
    [(date(2026, 12, 4), "내일 이후"), (date(2026, 12, 5), "영업일이 아닙니다")],
)
def test_invalid_trade_date_is_refused(
    sessions: sessionmaker[Session], trade_date: date, message: str
) -> None:
    service, _ = make(sessions, FakeBroker(holdings={"069500": 80}), Clock(FRIDAY_EVENING))

    with pytest.raises(TradeError, match=message):
        service.reserve(RebalanceMode.BUY, 1_000_000, trade_date)


def test_finished_reservation_cannot_be_cancelled(sessions: sessionmaker[Session]) -> None:
    clock = Clock(FRIDAY_EVENING)
    service, _ = make(sessions, FakeBroker(holdings={"069500": 80}), clock)
    reservation, _ = service.reserve(RebalanceMode.BUY, 1_000_000)
    service.cancel(reservation.id)

    with pytest.raises(TradeError, match="취소됨 상태라"):
        service.cancel(reservation.id)


def test_monthly_reservation_is_made_once_and_cancel_skips_the_month(
    sessions: sessionmaker[Session],
) -> None:
    clock = Clock(FRIDAY_EVENING)
    service, notifier = make(sessions, FakeBroker(holdings={"069500": 80}), clock, 1_500_000)

    log = service.run()

    assert log == [
        "예약 1번: 2026-12 정기 매수 예약 (2026-12-07, 1,500,000원)",
        "예약 1번: 계획 알림 보냄",
    ]
    assert "정기 예약 1번" in notifier.sent[0]
    service.cancel(1)
    assert service.run() == []
    assert [r.monthly for r in service.list_reservations()] == [True]


def test_month_whose_chances_are_over_is_skipped_and_next_month_is_reserved(
    sessions: sessionmaker[Session],
) -> None:
    clock = Clock(datetime(2026, 12, 31, 20, 0, tzinfo=KST))
    service, _ = make(sessions, FakeBroker(holdings={"069500": 80}), clock, 1_500_000)

    service.run()

    [reservation] = service.list_reservations()
    assert (reservation.trade_date, reservation.status_label) == (
        date(2027, 1, 1),
        "계획 알림 보냄",
    )


def test_unfilled_orders_are_cancelled_and_reordered_twice(
    sessions: sessionmaker[Session],
) -> None:
    broker = FakeBroker(holdings={"069500": 80}, fill_ratio_percent=50)
    clock = Clock(FRIDAY_EVENING)
    service, notifier = make(sessions, broker, clock)
    service.reserve(RebalanceMode.BUY, 1_000_000)
    clock.moment = MONDAY_MORNING

    [*_, line] = service.run()

    assert line.startswith("예약 1번: 일부 완료")
    codes = [code for code, _, _ in broker.orders.values()]
    assert codes.count("069500") == 3 and codes.count("360750") == 3
    assert broker.cancelled == set(broker.orders)
    assert "예약 1번 체결 결과" in notifier.sent[-1]


def test_monthly_failure_before_any_order_retries_next_trading_day(
    sessions: sessionmaker[Session],
) -> None:
    broker = FakeBroker(holdings={"069500": 80}, cash=0)
    clock = Clock(MONDAY_MORNING)
    service, notifier = make(sessions, broker, clock, 1_500_000)

    [*_, line] = service.run()

    assert "주문 전 실패, 2026-12-08에 다시 합니다" in line
    assert "이체 확인: 예상 매수 금액" in line
    [reservation] = service.list_reservations()
    assert (reservation.trade_date, reservation.status_label) == (date(2026, 12, 8), "예약됨")
    assert broker.orders == {}
    assert "주문 전 실패" in notifier.sent[-1]


def test_fill_above_the_reserved_amount_is_warned(sessions: sessionmaker[Session]) -> None:
    broker = FakeBroker(holdings={"069500": 80}, slippage=1_000)
    clock = Clock(FRIDAY_EVENING)
    service, notifier = make(sessions, broker, clock)
    service.reserve(RebalanceMode.BUY, 1_000_000)
    clock.moment = MONDAY_MORNING

    service.run()

    assert "⚠️ 체결 금액" in notifier.sent[-1]
    assert "투입 금액 1,000,000원을 넘었습니다" in notifier.sent[-1]
    assert service.list_reservations()[0].status_label == "완료"


def test_unexpected_error_closes_the_reservation_with_step_and_cause(
    sessions: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(self: FakeBroker, stock_code: str, quantity: int) -> None:
        raise RuntimeError("boom")

    broker = FakeBroker(holdings={"069500": 80})
    clock = Clock(FRIDAY_EVENING)
    service, notifier = make(sessions, broker, clock)
    service.reserve(RebalanceMode.BUY, 1_000_000)
    clock.moment = MONDAY_MORNING
    monkeypatch.setattr(FakeBroker, "buy_market", boom)

    [*_, line] = service.run()

    reason = "주문 단계에서 멈춤: 예상하지 못한 오류 RuntimeError: boom"
    assert line == f"예약 1번: 실패 {reason}"
    assert reason in notifier.sent[-1]
    assert service.list_reservations()[0].status_label == "실패"


def test_monthly_leftover_is_carried_into_next_month(sessions: sessionmaker[Session]) -> None:
    broker = FakeBroker(holdings={"069500": 80}, prices={"069500": 7_000})
    clock = Clock(MONDAY_MORNING)
    service, notifier = make(sessions, broker, clock, 1_500_000)

    service.run()

    bought = sum(qty * price for _, qty, price in broker.orders.values())
    assert 0 < 1_500_000 - bought < 10_000
    assert service.carry_balance() == 1_500_000 - bought
    assert f"다음 정기 매수로 이월: {1_500_000 - bought:,}원" in notifier.sent[-1]

    clock.moment = datetime(2026, 12, 31, 20, 0, tzinfo=KST)
    service.run()

    assert f"월 1,500,000원 + 이월 {1_500_000 - bought:,}원" in notifier.sent[-1]


def test_cancelled_monthly_reservation_carries_the_month(sessions: sessionmaker[Session]) -> None:
    clock = Clock(FRIDAY_EVENING)
    service, _ = make(sessions, FakeBroker(holdings={"069500": 80}), clock, 1_500_000)
    service.run()

    service.cancel(1)

    assert service.carry_balance() == 1_500_000


def test_order_that_never_reached_the_broker_is_reordered(
    sessions: sessionmaker[Session],
) -> None:
    broker = OnceLostBroker(holdings={"069500": 80}, lose={"360750"})
    clock = Clock(FRIDAY_EVENING)
    service, notifier = make(sessions, broker, clock)
    service.reserve(RebalanceMode.BUY, 1_000_000)
    clock.moment = MONDAY_MORNING

    [*_, line] = service.run()

    assert line.startswith("예약 1번: 완료")
    assert [code for code, _, _ in broker.orders.values()].count("360750") == 1
    assert broker.cancelled == set()
    assert "주문 없음 확인" in notifier.sent[-1]


class BlindBroker(FakeBroker):
    def get_fill(self, order_no: str, order_date: date) -> OrderFill | None:
        raise BrokerError("조회 실패")


def test_monthly_carry_is_not_recorded_while_fills_are_unknown(
    sessions: sessionmaker[Session],
) -> None:
    clock = Clock(MONDAY_MORNING)
    service, notifier = make(sessions, BlindBroker(holdings={"069500": 80}), clock, 1_500_000)

    [*_, line] = service.run()

    assert line.startswith("예약 1번: 일부 완료")
    assert service.carry_balance() == 0
    assert "체결을 알 수 없어 이월은 기록하지 않았습니다" in notifier.sent[-1]


def test_monthly_plan_alert_lists_stocks_missed_in_a_row(sessions: sessionmaker[Session]) -> None:
    broker = FakeBroker(holdings={"069500": 1000})
    clock = Clock(FRIDAY_EVENING)
    service, notifier = make(sessions, broker, clock, 1_500_000)
    service.run()
    assert "연속 미매수" not in notifier.sent[0]
    clock.moment = MONDAY_MORNING
    service.run()
    assert {code for code, _, _ in broker.orders.values()} == {"360750"}

    clock.moment = datetime(2026, 12, 31, 20, 0, tzinfo=KST)
    service.run()

    plan = notifier.sent[-1]
    assert "거래일 2027-01-01" in plan
    assert plan.splitlines()[-1] == "⏸ 연속 미매수: 069500 2번째"


def test_monthly_plan_alert_suggests_buy_and_sell_when_the_buy_leaves_a_big_gap(
    sessions: sessionmaker[Session],
) -> None:
    service, notifier = make(
        sessions, FakeBroker(holdings={"069500": 1000}), Clock(FRIDAY_EVENING), 1_500_000
    )

    service.run()

    assert "069500  100.0% → 87.0% (60.0%)" in notifier.sent[0]
    assert notifier.sent[0].splitlines()[-1] == (
        "⚖️ 목표 비중과 5.0%p 이상 차이: 069500 +26.9%p, 360750 -27.0%p. "
        "매수+매도 리밸런싱을 고려해 주세요 "
        "(리밸런싱 화면의 매수+매도 또는 buycycle rebalance --mode both)"
    )


@pytest.mark.parametrize(
    "broker",
    [FakeBroker(holdings={"069500": 80}), FakeBroker(prices={"360750": 300_000})],
    ids=["buy-closes-the-gap", "nothing-held"],
)
def test_plan_alert_does_not_suggest_buy_and_sell_for_gaps_a_buy_can_close(
    sessions: sessionmaker[Session], broker: FakeBroker
) -> None:
    service, notifier = make(sessions, broker, Clock(FRIDAY_EVENING), 1_000_000)

    service.run()

    assert "→" in notifier.sent[0]
    assert "매수+매도 리밸런싱" not in notifier.sent[0]


def test_monthly_buy_runs_before_a_manual_reservation_on_the_same_day(
    sessions: sessionmaker[Session],
) -> None:
    clock = Clock(FRIDAY_EVENING)
    service, _ = make(sessions, FakeBroker(holdings={"069500": 80}), clock, 1_500_000)
    manual, _ = service.reserve(RebalanceMode.BUY, 1_000_000)
    service.run()
    clock.moment = MONDAY_MORNING

    *_, first, second = service.run()

    assert first.startswith("예약 2번: 완료") and second.startswith(f"예약 {manual.id}번: 완료")


class HoldingBroker(FakeBroker):
    def buy_market(self, stock_code: str, quantity: int) -> OrderAck:
        ack = super().buy_market(stock_code, quantity)
        self.holdings[stock_code] = self.holdings.get(stock_code, 0) + quantity
        return ack


def margin_broker(**changes: Any) -> FakeBroker:
    return HoldingBroker(
        holdings={"069500": 80}, cash=1_000_000, slippage=50, buy_margin_percent=110, **changes
    )


def test_money_left_by_a_cut_buys_once_more(sessions: sessionmaker[Session]) -> None:
    broker = margin_broker()
    service, notifier = make(sessions, broker, Clock(MONDAY_MORNING), monthly_amount=1_000_000)

    [*_, line] = service.run()

    assert [(code, qty) for code, qty, _ in broker.orders.values()] == [
        ("360750", 72),
        ("069500", 25),
        ("069500", 2),
    ]
    assert line.startswith("예약 1번: 완료")
    assert any("남은 돈으로 추가 매수 직전" in text for text in notifier.sent)
    assert service.carry_balance() == 1_000_000 - 99 * 10_050


def test_unfilled_orders_get_no_extra_buy(sessions: sessionmaker[Session]) -> None:
    broker = margin_broker(fill_ratio_percent=50)
    service, notifier = make(sessions, broker, Clock(MONDAY_MORNING), monthly_amount=1_000_000)

    [*_, line] = service.run()

    assert line.startswith("예약 1번: 일부 완료")
    assert not any("추가 매수" in text for text in notifier.sent)


def test_extra_buy_after_the_order_window_carries_the_rest(
    sessions: sessionmaker[Session],
) -> None:
    broker = margin_broker()
    clock = Clock(MONDAY_MORNING)
    service, _ = make(sessions, broker, clock, monthly_amount=1_000_000)

    def close_window() -> None:
        if broker.orders:
            clock.moment = datetime(2026, 12, 7, 15, 1, tzinfo=KST)

    clock.during_sleep = close_window

    [*_, line] = service.run()

    assert line.startswith("예약 1번: 일부 완료")
    assert "남은 돈으로 더 사지 못함: 주문은" in line
    assert len(broker.orders) == 2
    assert service.carry_balance() == 1_000_000 - 97 * 10_050


class Killed(BaseException):
    pass


@dataclass
class DyingBroker(FakeBroker):
    dying: bool = True

    def get_orderable_cash(self) -> int:
        if self.dying:
            raise Killed
        return super().get_orderable_cash()


def run_killed_while_settling(
    sessions: sessionmaker[Session],
    broker: FakeBroker,
    resume_at: datetime,
    orders_before_death: int = 0,
) -> tuple[ReservationService, ListNotifier]:
    clock = Clock(MONDAY_MORNING)
    service, notifier = make(sessions, broker, clock, 1_500_000)

    def die() -> None:
        if len(broker.orders) > orders_before_death:
            raise Killed

    clock.during_sleep = die
    with pytest.raises(Killed):
        service.run()
    clock.during_sleep = lambda: None
    clock.moment = resume_at
    service.run()
    return service, notifier


SAME_DAY = datetime(2026, 12, 7, 9, 50, tzinfo=KST)
NEXT_DAY = datetime(2026, 12, 8, 12, 0, tzinfo=KST)


def test_next_run_finishes_what_a_dead_run_ordered(sessions: sessionmaker[Session]) -> None:
    broker = FakeBroker(holdings={"069500": 80}, prices={"069500": 7_000})
    service, notifier = run_killed_while_settling(sessions, broker, SAME_DAY)

    [reservation] = service.list_reservations()
    bought = sum(qty * price for _, qty, price in broker.orders.values())
    assert (reservation.status_label, reservation.resolutions) == ("일부 완료", [])
    assert "이미 낸 주문의 체결만 이어서 확인했습니다" in str(reservation.message)
    assert len(broker.orders) == 2
    assert service.carry_balance() == 1_500_000 - bought
    assert "예약 1번 체결 결과" in notifier.sent[-1]


def test_resumed_run_keeps_the_reorder_limit(sessions: sessionmaker[Session]) -> None:
    broker = FakeBroker(holdings={"069500": 80}, fill_ratio_percent=50)
    service, _ = run_killed_while_settling(sessions, broker, SAME_DAY, orders_before_death=2)

    codes = [code for code, _, _ in broker.orders.values()]
    assert {code: codes.count(code) for code in codes} == {"069500": 3, "360750": 3}
    bought = sum(qty * 50 // 100 * price for _, qty, price in broker.orders.values())
    assert service.carry_balance() == 1_500_000 - bought


@dataclass
class SleepingBroker(FakeBroker):
    asleep: Callable[[], object] | None = None

    def get_max_buy_quantity(self, stock_code: str) -> int:
        if self.orders and self.asleep is not None:
            asleep, self.asleep = self.asleep, None
            asleep()
        return super().get_max_buy_quantity(stock_code)


def test_run_that_slept_past_its_lease_sends_no_more_orders(
    sessions: sessionmaker[Session],
) -> None:
    broker = SleepingBroker(holdings={"069500": 80})
    clock = Clock(MONDAY_MORNING)
    service, _ = make(sessions, broker, clock, 1_500_000)

    def another_run_takes_over() -> None:
        clock.moment += timedelta(minutes=20)
        service.run()

    broker.asleep = another_run_takes_over
    [*_, line] = service.run()

    assert "다른 실행이 이 예약을 이어받아" in line
    assert len(broker.orders) == 1
    [(_, quantity, price)] = broker.orders.values()
    assert service.carry_balance() == 1_500_000 - quantity * price


def test_dead_run_that_ordered_nothing_is_done_again_the_same_day(
    sessions: sessionmaker[Session],
) -> None:
    clock = Clock(MONDAY_MORNING)
    broker = DyingBroker(holdings={"069500": 80})
    service, _ = make(sessions, broker, clock, 1_500_000)
    with pytest.raises(Killed):
        service.run()

    clock.moment = datetime(2026, 12, 7, 9, 40, tzinfo=KST)
    assert service.run() == []
    assert service.list_reservations()[0].status_label == "주문 중"

    broker.dying = False
    clock.moment = datetime(2026, 12, 7, 9, 41, tzinfo=KST)
    lines = service.run()
    assert "산 것이 없어 2026-12-07에 다시 합니다" in lines[0]
    assert lines[-1].startswith("예약 1번: 완료")
    assert len(broker.orders) == 2


def test_dead_run_that_ordered_nothing_moves_to_the_next_day_after_hours(
    sessions: sessionmaker[Session],
) -> None:
    clock = Clock(FRIDAY_EVENING)
    service, notifier = make(sessions, DyingBroker(holdings={"069500": 80}), clock)
    service.reserve(RebalanceMode.BUY, 1_000_000)
    clock.moment = MONDAY_MORNING
    with pytest.raises(Killed):
        service.run()
    clock.moment = datetime(2026, 12, 7, 16, 0, tzinfo=KST)

    [line] = service.run()
    assert "산 것이 없어 2026-12-08에 다시 합니다" in line
    assert "resolve-reservation" not in notifier.sent[-1]
    [reservation] = service.list_reservations()
    assert (reservation.trade_date, reservation.status_label) == (date(2026, 12, 8), "예약됨")
    with pytest.raises(TradeError, match="확인할 것이 없습니다"):
        service.resolve(1, Resolution.CARRY)


def test_dead_run_after_orders_asks_to_confirm_then_carries_the_rest_once(
    sessions: sessionmaker[Session],
) -> None:
    broker = FakeBroker(holdings={"069500": 80}, prices={"069500": 7_000}, fill_ratio_percent=50)
    service, notifier = run_killed_while_settling(sessions, broker, NEXT_DAY)

    [failed] = service.list_reservations()
    assert failed.status_label == "실패"
    assert "주문 중에 실행이 끊겼습니다" in str(failed.message)
    assert (
        "buycycle resolve-reservation 1 --carry(남은 금액 이월) 또는 --rebuy" in (notifier.sent[-1])
    )
    assert service.carry_balance() == 0
    assert (len(broker.orders), broker.cancelled) == (2, set())

    broker.fill_ratio_percent = 100
    resolved = service.resolve(1, Resolution.CARRY)

    bought = sum(qty * price for _, qty, price in broker.orders.values())
    assert 0 < 1_500_000 - bought < 10_000
    assert (resolved.status_label, resolved.resolutions) == ("일부 완료", [])
    assert service.carry_balance() == 1_500_000 - bought
    assert f"다음 정기 매수로 이월: {1_500_000 - bought:,}원" in notifier.sent[-1]
    with pytest.raises(TradeError, match="확인할 것이 없습니다"):
        service.resolve(1, Resolution.CARRY)
    assert service.carry_balance() == 1_500_000 - bought


def test_rebuy_reserves_what_orders_and_reorders_left_unbought_without_carry(
    sessions: sessionmaker[Session],
) -> None:
    broker = FakeBroker(holdings={"069500": 80}, fill_ratio_percent=50)
    service, notifier = run_killed_while_settling(sessions, broker, NEXT_DAY, orders_before_death=2)
    assert len(broker.orders) == 4

    resolved = service.resolve(1, Resolution.REBUY)

    bought = sum(qty * 50 // 100 * price for _, qty, price in broker.orders.values())
    rebuy, failed = service.list_reservations()
    assert (rebuy.monthly, rebuy.mode, rebuy.amount, rebuy.trade_date, rebuy.status_label) == (
        False,
        RebalanceMode.BUY,
        1_500_000 - bought,
        date(2026, 12, 9),
        "예약됨",
    )
    assert (failed.id, failed.status_label) == (resolved.id, "일부 완료")
    assert "체결이 끝나지 않은 주문" in str(resolved.message)
    assert service.carry_balance() == 0
    assert f"예약 2번: 2026-12-09 매수만 {1_500_000 - bought:,}원 예약" in notifier.sent[-1]


def test_monthly_failure_before_any_order_on_the_last_day_carries_the_month(
    sessions: sessionmaker[Session],
) -> None:
    clock = Clock(datetime(2026, 12, 31, 9, 20, tzinfo=KST))
    service, _ = make(sessions, FakeBroker(holdings={"069500": 80}, cash=0), clock, 1_500_000)

    [*_, line] = service.run()

    assert "그 달 안에 남은 거래일이 없어 월 금액 1,500,000원 이월" in line
    assert service.carry_balance() == 1_500_000


@dataclass
class ReorderFillsBroker(FakeBroker):
    first_orders: set[str] = field(default_factory=set)

    def buy_market(self, stock_code: str, quantity: int) -> OrderAck:
        ack = super().buy_market(stock_code, quantity)
        if not self.cancelled:
            self.first_orders.add(ack.order_no)
        return ack

    def get_fill(self, order_no: str, order_date: date) -> OrderFill | None:
        fill = super().get_fill(order_no, order_date)
        if fill is None or order_no not in self.first_orders:
            return fill
        cancelled = fill.ordered_quantity if order_no in self.cancelled else 0
        return replace(
            fill,
            filled_quantity=0,
            filled_amount=0,
            remaining_quantity=fill.ordered_quantity - cancelled,
            cancelled_quantity=cancelled,
        )


def test_stock_bought_by_a_reorder_counts_as_bought(sessions: sessionmaker[Session]) -> None:
    broker = ReorderFillsBroker(holdings={"069500": 80})
    clock = Clock(MONDAY_MORNING)
    service, _ = make(sessions, broker, clock, 1_500_000)
    service.run()
    orders = OrderService(broker, OrderRepository(sessions), "paper", list_alerts()[0], print)

    assert broker.first_orders and broker.first_orders <= broker.cancelled
    assert orders.bought_codes("reservation-1:") == {"069500", "360750"}


def test_run_closed_by_a_stale_check_records_no_second_carry(
    sessions: sessionmaker[Session],
) -> None:
    clock = Clock(MONDAY_MORNING)
    service, notifier = make(sessions, FakeBroker(holdings={"069500": 80}), clock, 1_500_000)
    other_runs: list[list[str]] = []

    def other_run_hours_later() -> None:
        if len(clock.slept) == 1:
            clock.moment += timedelta(hours=3)
            other_runs.append(service.run())

    clock.during_sleep = other_run_hours_later
    [*_, line] = service.run()

    assert any("주문 중에 실행이 끊겼습니다" in text for text in other_runs[0])
    assert service.list_reservations()[0].status_label == "일부 완료"
    assert service.carry_balance() == 0
    assert len([text for text in notifier.sent if "체결 결과" in text]) == 1
    assert "다른 실행이 이 예약을 이어받아" in line


def test_failed_month_counts_in_the_missed_streak(sessions: sessionmaker[Session]) -> None:
    broker = FakeBroker(holdings={"069500": 1000})
    clock = Clock(MONDAY_MORNING)
    service, notifier = make(sessions, broker, clock, 1_500_000)
    service.run()
    assert {code for code, _, _ in broker.orders.values()} == {"360750"}

    broker.cash = 0
    clock.moment = datetime(2027, 1, 29, 9, 20, tzinfo=KST)
    service.run()
    assert service.list_reservations()[0].status_label == "실패"

    clock.moment = datetime(2027, 1, 29, 20, 0, tzinfo=KST)
    service.run()

    plan = notifier.sent[-1]
    assert "거래일 2027-02-01" in plan
    assert plan.splitlines()[-1] == "⏸ 연속 미매수: 069500 3번째"


def test_edit_without_a_date_keeps_the_trade_date(sessions: sessionmaker[Session]) -> None:
    clock = Clock(FRIDAY_EVENING)
    service, _ = make(sessions, FakeBroker(holdings={"069500": 80}), clock)
    later = date(2026, 12, 16)
    service.reserve(RebalanceMode.BUY, 1_000_000, later)

    edited, _ = service.edit(1, RebalanceMode.BUY, 500_000)
    assert (edited.trade_date, edited.amount) == (later, 500_000)

    clock.moment = datetime(2026, 12, 16, 9, 20, tzinfo=KST)
    edited, _ = service.edit(1, RebalanceMode.BUY, 600_000)
    assert edited.trade_date == date(2026, 12, 17)


@pytest.mark.parametrize("change", ["cancel", "edit"])
def test_reservation_changed_while_its_plan_is_sent_is_not_announced_or_ordered(
    sessions: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    broker = FakeBroker(holdings={"069500": 80})
    clock = Clock(FRIDAY_EVENING)
    service, notifier = make(sessions, broker, clock)
    service.reserve(RebalanceMode.BUY, 1_000_000)
    clock.moment = MONDAY_MORNING
    send_plan = RebalanceService.notify_plan

    def change_after_sending(self: RebalanceService, *args: Any) -> None:
        send_plan(self, *args)
        clock.moment += timedelta(seconds=1)
        if change == "cancel":
            service.cancel(1)
        else:
            service.edit(1, RebalanceMode.BUY, 500_000, date(2026, 12, 9))

    monkeypatch.setattr(RebalanceService, "notify_plan", change_after_sending)

    assert service.run() == ["예약 1번: 계획 알림을 보내는 사이 취소되거나 바뀌어 주문하지 않음"]
    assert broker.orders == {}
    assert len(notifier.sent) == 1


def test_failure_closed_by_another_run_is_not_alerted_twice(
    sessions: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Clock(MONDAY_MORNING)
    service, notifier = make(sessions, FakeBroker(holdings={"069500": 80}), clock, 1_500_000)

    place = RebalanceService.place

    def fail_after_another_run(self: RebalanceService, *args: object) -> None:
        monkeypatch.setattr(RebalanceService, "place", place)
        clock.moment += timedelta(hours=3)
        service.run()
        raise TradeError("늦은 실패")

    monkeypatch.setattr(RebalanceService, "place", fail_after_another_run)

    assert "다른 실행이 이 예약을 이어받아 여기서 멈춤. 늦은 실패" in service.run()[-1]
    assert len([text for text in notifier.sent if "예약 1번 주문 중에 실행이" in text]) == 1
    assert "늦은 실패" not in "".join(notifier.sent)


def test_months_the_runner_never_ran_are_alerted_once_without_carry(
    sessions: sessionmaker[Session],
) -> None:
    clock = Clock(MONDAY_MORNING)
    service, notifier = make(sessions, FakeBroker(holdings={"069500": 80}), clock, 1_500_000)
    service.run()
    carry = service.carry_balance()
    clock.moment = datetime(2027, 3, 2, 20, 0, tzinfo=KST)

    service.run()
    service.run()

    missed = [text for text in notifier.sent if "정기 매수를 하지 못했습니다" in text]
    assert ["2027-01" in missed[0], "2027-02" in missed[1], len(missed)] == [True, True, 2]
    assert service.carry_balance() == carry
    assert [(r.trade_date, r.status_label) for r in service.list_reservations()[:3]] == [
        (date(2027, 3, 3), "계획 알림 보냄"),
        (date(2027, 2, 1), "실패"),
        (date(2027, 1, 1), "실패"),
    ]


def test_monthly_reservation_made_by_another_run_first_does_not_stop_this_run(
    sessions: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Clock(FRIDAY_EVENING)
    service, _ = make(sessions, FakeBroker(holdings={"069500": 80}), clock, 1_500_000)
    service.run()
    monkeypatch.setattr(ReservationRepository, "latest_monthly_key", lambda self: None)

    assert service.run() == []
    assert len(service.list_reservations()) == 1


def test_telegram_retry_orders_a_cash_failure_again_in_the_same_run(
    sessions: sessionmaker[Session],
) -> None:
    broker = FakeBroker(holdings={"069500": 80}, cash=0)
    clock = Clock(FRIDAY_EVENING)
    inbox = ListInbox()
    service, notifier = make(sessions, broker, clock, inbox=inbox)
    service.reserve(RebalanceMode.BUY, 1_000_000)
    clock.moment = MONDAY_MORNING
    assert "이체 확인" in service.run()[-1]

    broker.cash = 10_000_000
    clock.moment = datetime(2026, 12, 7, 11, 0, tzinfo=KST)
    inbox.messages = ["/retry 1", "/retry"]
    log = service.run()

    assert log[0] == (
        "텔레그램 /retry: 예약 1번: 2026-12-07 매수만 1,000,000원, 예약됨 다시 함: 2026-12-07. "
        "실패 때: 주문 단계에서 멈춤: 이체 확인: 예상 매수 금액 1,000,000원이 주문가능금액 0원보다 "
        "큽니다. 2026-12-07 실행에서 계획 알림과 직전 알림을 보내고 10분 뒤 주문합니다. "
        "멈추려면 /cancel 1"
    )
    assert log[1] == "텔레그램 /retry: 다시 할 예약 번호를 붙여 보내 주세요 (예: /retry 2)"
    assert log[-1].startswith("예약 1번: 완료")
    assert broker.orders
    assert "오늘 예약 거래 계획 (예약 1번" in "\n".join(notifier.sent)


def test_telegram_retry_refuses_what_it_cannot_safely_redo(
    sessions: sessionmaker[Session],
) -> None:
    clock = Clock(MONDAY_MORNING)
    inbox = ListInbox()
    service, _ = make(sessions, FakeBroker(holdings={"069500": 80}), clock, 1_500_000, inbox)
    service.run()
    clock.moment = datetime(2026, 12, 7, 16, 0, tzinfo=KST)
    service.reserve(RebalanceMode.BUY, 1_000_000)
    inbox.messages = ["/retry 1", "/retry 2", "/retry 9"]

    log = service.run()

    refused = "주문 전에 실패한 임의 예약이 아니라 다시 할 수 없습니다"
    assert log[:3] == [
        f"텔레그램 /retry: 예약 1번은 {refused}",
        f"텔레그램 /retry: 예약 2번은 {refused}",
        "텔레그램 /retry: 예약 9번을 찾을 수 없습니다",
    ]


def test_retry_after_the_order_window_moves_to_the_next_trading_day(
    sessions: sessionmaker[Session],
) -> None:
    broker = FakeBroker(holdings={"069500": 80}, cash=0)
    clock = Clock(FRIDAY_EVENING)
    service, _ = make(sessions, broker, clock)
    service.reserve(RebalanceMode.BUY, 1_000_000)
    clock.moment = MONDAY_MORNING
    service.run()
    clock.moment = datetime(2026, 12, 7, 16, 0, tzinfo=KST)

    assert service.retry(1).trade_date == date(2026, 12, 8)
