from collections.abc import Callable
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy.orm import Session, sessionmaker

from buycycle.core.broker.fake import FakeBroker
from buycycle.core.db.repository import OrderRepository, ReservationRepository
from buycycle.core.rebalance.quantity import RebalanceMode
from buycycle.services.orders import TradeError
from buycycle.services.rebalance import RebalanceService
from buycycle.services.reservations import ReservationService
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


def make(
    sessions: sessionmaker[Session], broker: FakeBroker, clock: Clock
) -> tuple[ReservationService, ListNotifier]:
    alerts, notifier = list_alerts()
    rebalance = RebalanceService(
        broker,
        OrderRepository(sessions),
        "paper",
        alerts,
        lambda moment: None,
        lambda: TARGETS,
        now=clock.now,
        sleep=lambda seconds: None,
    )
    service = ReservationService(
        rebalance,
        ReservationRepository(sessions),
        alerts,
        weekday,
        next_weekday,
        now=clock.now,
        sleep=clock.sleep,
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

    assert clock.slept == [600]
    assert "09:30에 주문합니다" in notifier.sent[1]
    assert log == ["예약 1번: 완료 주문 1번 접수(미체결), 주문 2번 접수(미체결)"]
    assert [code for code, _, _ in broker.orders.values()] == ["069500", "360750"]
    assert service.list_reservations()[0].status_label == "완료"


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

    assert service.run() == []
    assert broker.orders == {}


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
