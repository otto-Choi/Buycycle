from datetime import date, datetime

import pytest
from sqlalchemy.orm import Session, sessionmaker

from buycycle.core.broker.fake import FakeBroker
from buycycle.core.broker.models import (
    Balance,
    BrokerError,
    Holding,
    OrderFill,
    PriceUnavailableError,
)
from buycycle.core.db.repository import OrderRepository
from buycycle.core.rebalance.quantity import RebalanceMode
from buycycle.services.orders import TradeError
from buycycle.services.rebalance import (
    PastBuy,
    RebalanceService,
    missed_text,
    plan_text,
    weights_suggestion,
)
from buycycle.services.trading_hours import KST
from notifiers import list_alerts

MARKET_OPEN = datetime(2026, 12, 4, 10, 0, tzinfo=KST)
TARGETS = {"069500": 6000, "360750": 4000}


def make_service(sessions: sessionmaker[Session], broker: FakeBroker) -> RebalanceService:
    return RebalanceService(
        broker,
        OrderRepository(sessions),
        "paper",
        list_alerts()[0],
        lambda moment: None,
        lambda: TARGETS,
        now=lambda: MARKET_OPEN,
        sleep=lambda seconds: None,
    )


def orders_of(fake: FakeBroker) -> list[tuple[str, int]]:
    return [(code, quantity) for code, quantity, _ in fake.orders.values()]


def test_buy_only_lists_weights_then_buys_confirmed_quantities(
    sessions: sessionmaker[Session],
) -> None:
    fake = FakeBroker(holdings={"069500": 80})
    service = make_service(sessions, fake)

    plan = service.plan(RebalanceMode.BUY, 1_000_000)
    result = service.place(RebalanceMode.BUY, 1_000_000, plan.confirmation, "k")

    assert plan.confirmation == "b069500=28,b360750=72"
    line = next(line for line in plan.lines if line.stock_code == "360750")
    assert (line.held_quantity, line.weight_before, line.weight_after) == (0, 0, 4000)
    assert orders_of(fake) == [("360750", 72), ("069500", 28)]
    assert [o.side for o in result.orders] == ["buy", "buy"]
    assert service.place(RebalanceMode.BUY, 1_000_000, plan.confirmation, "k").orders == (
        result.orders
    )


def test_buy_only_beyond_orderable_cash_is_refused(sessions: sessionmaker[Session]) -> None:
    fake = FakeBroker(holdings={"069500": 80}, cash=500_000)
    service = make_service(sessions, fake)
    plan = service.plan(RebalanceMode.BUY, 1_000_000)

    with pytest.raises(TradeError, match="주문가능금액"):
        service.place(RebalanceMode.BUY, 1_000_000, plan.confirmation, "k")
    assert fake.orders == {}


def test_sell_only_sells_the_amount_from_the_overweight(sessions: sessionmaker[Session]) -> None:
    fake = FakeBroker(holdings={"069500": 80, "360750": 20})
    service = make_service(sessions, fake)

    plan = service.plan(RebalanceMode.SELL, 300_000)
    service.place(RebalanceMode.SELL, 300_000, plan.confirmation, "k")

    assert orders_of(fake) == [("069500", 31)]


def test_both_sells_waits_for_fills_then_buys_from_fresh_balance(
    sessions: sessionmaker[Session],
) -> None:
    fake = FakeBroker(holdings={"069500": 30, "360750": 70, "999999": 5})
    service = make_service(sessions, fake)

    plan = service.plan(RebalanceMode.BOTH, 0)
    result = service.place(RebalanceMode.BOTH, 0, plan.confirmation, "k")

    assert plan.confirmation == "s360750=28,s999999=5"
    assert orders_of(fake) == [("360750", 28), ("999999", 5), ("069500", 32)]
    assert [o.status for o in result.orders[:2]] == ["filled", "filled"]
    assert result.note == ""


def test_both_buys_with_the_targets_it_started_with(sessions: sessionmaker[Session]) -> None:
    fake = FakeBroker(holdings={"069500": 30, "360750": 70, "999999": 5})
    reads: list[int] = []

    def targets() -> dict[str, int]:
        reads.append(1)
        return TARGETS if len(reads) <= 2 else {"069500": 1000, "360750": 9000}

    service = RebalanceService(
        fake,
        OrderRepository(sessions),
        "paper",
        list_alerts()[0],
        lambda moment: None,
        targets,
        now=lambda: MARKET_OPEN,
        sleep=lambda seconds: None,
    )
    plan = service.plan(RebalanceMode.BOTH, 0)
    service.place(RebalanceMode.BOTH, 0, plan.confirmation, "k")

    assert orders_of(fake) == [("360750", 28), ("999999", 5), ("069500", 32)]


def test_both_does_not_buy_until_every_sell_fills(sessions: sessionmaker[Session]) -> None:
    fake = FakeBroker(holdings={"069500": 30, "360750": 70}, fill_ratio_percent=50)
    service = make_service(sessions, fake)

    plan = service.plan(RebalanceMode.BOTH, 0)
    result = service.place(RebalanceMode.BOTH, 0, plan.confirmation, "k")

    assert orders_of(fake) == [("360750", 30)]
    assert "매수하지 않았습니다" in result.note


def test_changed_holdings_cancel_rebalance(sessions: sessionmaker[Session]) -> None:
    fake = FakeBroker(holdings={"069500": 30, "360750": 70})
    service = make_service(sessions, fake)
    plan = service.plan(RebalanceMode.BOTH, 0)
    fake.holdings["360750"] = 60

    with pytest.raises(TradeError, match="목록이 달라"):
        service.place(RebalanceMode.BOTH, 0, plan.confirmation, "k")
    assert fake.orders == {}


class HaltedBroker(FakeBroker):
    halted: frozenset[str] = frozenset({"069500"})

    def get_price(self, stock_code: str) -> int:
        if stock_code in self.halted:
            raise PriceUnavailableError(f"{stock_code}: 거래정지 종목입니다")
        return super().get_price(stock_code)

    def get_balance(self) -> Balance:
        return Balance(
            tuple(
                Holding(code, code, qty, qty, self.default_price, qty * self.default_price)
                for code, qty in sorted(self.holdings.items())
            ),
            self.cash,
            self.cash,
            0,
        )


def test_unpriced_target_is_left_out_and_the_rest_takes_its_weight(
    sessions: sessionmaker[Session],
) -> None:
    fake = FakeBroker(holdings={"069500": 80}, prices={"360750": 0})
    service = make_service(sessions, fake)

    plan = service.plan(RebalanceMode.BUY, 100_000)

    assert [line.stock_code for line in plan.lines] == ["069500"]
    assert plan.lines[0].target_weight == 10_000
    assert plan.excluded == (("360750", "360750: 현재가를 받지 못했습니다"),)
    assert "⛔ 제외: 360750" in plan_text(plan, "계획")


def test_halted_holding_is_checked_before_trading_and_left_out(
    sessions: sessionmaker[Session],
) -> None:
    fake = HaltedBroker(holdings={"069500": 80})
    service = make_service(sessions, fake)

    plan = service.plan(RebalanceMode.BOTH, None)

    assert plan.excluded == (("069500", "069500: 거래정지 종목입니다"),)
    assert all(line.sell_quantity == 0 for line in plan.lines)


class BlindBroker(FakeBroker):
    def get_fill(self, order_no: str, order_date: date) -> OrderFill | None:
        raise BrokerError("조회 실패")


def test_both_stops_before_buying_when_fill_check_fails(sessions: sessionmaker[Session]) -> None:
    fake = BlindBroker(holdings={"069500": 30, "360750": 70})
    service = make_service(sessions, fake)

    plan = service.plan(RebalanceMode.BOTH, 0)
    result = service.place(RebalanceMode.BOTH, 0, plan.confirmation, "k")

    assert orders_of(fake) == [("360750", 30)]
    assert "체결 조회 실패" in result.note and "매수하지 않았습니다" in result.note


def test_weights_cover_holdings_and_targets(sessions: sessionmaker[Session]) -> None:
    fake = FakeBroker(holdings={"069500": 30, "999999": 10})

    weights = make_service(sessions, fake).weights(fake.get_balance().holdings)

    assert [(w.stock_code, w.value, w.weight, w.target_weight) for w in weights] == [
        ("069500", 300_000, 7500, 6000),
        ("360750", 0, 0, 4000),
        ("999999", 100_000, 2500, 0),
    ]


def test_weights_without_any_holding_suggest_nothing(sessions: sessionmaker[Session]) -> None:
    weights = make_service(sessions, FakeBroker()).weights(())

    assert [(w.weight, w.target_weight) for w in weights] == [(0, 6000), (0, 4000)]
    assert weights_suggestion(weights) is None


def test_missed_streak_counts_only_months_since_the_stock_became_a_target(
    sessions: sessionmaker[Session],
) -> None:
    plan = make_service(sessions, FakeBroker(holdings={"069500": 1000})).plan(
        RebalanceMode.BUY, 1_000_000
    )
    past = [
        PastBuy(date(2026, 11, 2), frozenset({"360750"})),
        PastBuy(date(2026, 10, 1), frozenset({"360750"})),
        PastBuy(date(2026, 9, 1), frozenset({"069500"})),
    ]

    since_november = {"069500": date(2026, 11, 1)}
    assert missed_text(plan, past, {}) == "\n⏸ 연속 미매수: 069500 3번째"
    assert missed_text(plan, past, since_november) == "\n⏸ 연속 미매수: 069500 2번째"
    assert missed_text(plan, past, {"069500": date(2026, 12, 1)}) == ""


def test_buy_cuts_the_least_needed_stock_to_what_the_broker_allows(
    sessions: sessionmaker[Session],
) -> None:
    fake = FakeBroker(holdings={"069500": 80}, cash=1_000_000, slippage=50, buy_margin_percent=110)
    service = make_service(sessions, fake)
    plan = service.plan(RebalanceMode.BUY, 1_000_000)

    result = service.place(RebalanceMode.BUY, 1_000_000, plan.confirmation, "k")

    assert plan.confirmation == "b069500=28,b360750=72"
    assert orders_of(fake) == [("360750", 72), ("069500", 25)]
    assert result.note == (
        "주문가능 수량에 맞춰 줄임: 069500 28주 → 25주. 남은 돈은 현금으로 남습니다"
    )
