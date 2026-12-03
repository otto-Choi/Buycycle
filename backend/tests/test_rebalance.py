from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from buycycle.core.broker.fake import FakeBroker
from buycycle.core.broker.models import OrderAck
from buycycle.core.calendar import KrxCalendar
from buycycle.core.rebalance.sells import Position, plan_sells
from buycycle.services.rebalance import RebalanceError, RebalanceService
from buycycle.services.trading_hours import KST
from test_runs import Env

EVENING = datetime(2026, 12, 3, 20, 0, tzinfo=KST)
OPEN = datetime(2026, 12, 4, 9, 40, tzinfo=KST)
PRICES = {"069500": 30_000, "360750": 20_000, "111111": 10_000}


def make(env: Env, mode: str = "paper") -> RebalanceService:
    return RebalanceService(
        broker=env.broker,
        runs=env.runs,
        run_service=env.service,
        calendar=KrxCalendar(),
        notifier=env.notifier,
        mode=mode,  # type: ignore[arg-type]  # 실전 거부를 확인하려고 문자열을 그대로 넘김
        backup=env.backups.append,
        now=env.clock.now,
        sleep=env.clock.sleep,
    )


def test_plan_sells_only_overweight_and_off_target() -> None:
    positions = {
        "069500": Position(quantity=200, price=30_000, sellable=200),
        "360750": Position(quantity=10, price=20_000, sellable=10),
        "111111": Position(quantity=5, price=10_000, sellable=3),
    }
    targets = {"069500": 6000, "360750": 4000}

    assert plan_sells(targets, positions, 0, sell_all=False) == {"069500": 75, "111111": 3}
    assert plan_sells(targets, positions, 0, sell_all=True) == {
        "069500": 200,
        "360750": 10,
        "111111": 3,
    }


def test_diff_rebalance_reserved_after_hours_runs_next_open(
    sessions: sessionmaker[Session], tmp_path: Path
) -> None:
    broker = FakeBroker(prices=dict(PRICES), cash=2_000_000, holdings={"069500": 200})
    env = Env(sessions, tmp_path, broker)
    service = make(env)
    env.clock.current = EVENING

    preview = service.preview("diff")
    assert preview.sells == {"069500": 70}
    assert preview.reserved_monthly == 1_500_000
    run = service.request("diff", "key-1")
    assert (run.kind, run.status, str(run.scheduled_on)) == ("rebal", "reserved", "2026-12-04")
    assert service.run_due() == []
    assert broker.sells == []

    env.clock.current = OPEN
    lines = service.run_due()

    assert broker.sells == [("069500", 70)]
    runs = env.service.list_runs()
    assert [(r.kind, r.status) for r in runs] == [
        ("auto", "completed"),
        ("manual", "completed"),
        ("rebal", "completed"),
    ]
    assert runs[1].budget == (2_000_000 + 70 * 30_000 - 1_500_000) * 99 // 100
    assert runs[2].orders[0].filled_quantity == 70
    assert runs[2].carry_out is None and not runs[2].can_resolve
    assert any("매수는 실행" in line for line in lines)
    assert "[모의투자] 곧 차이 정리합니다" in env.notifier.titles()


def test_all_method_sells_everything(sessions: sessionmaker[Session], tmp_path: Path) -> None:
    broker = FakeBroker(prices=dict(PRICES), cash=0, holdings={"069500": 10, "111111": 4})
    env = Env(sessions, tmp_path, broker)
    env.clock.current = OPEN

    make(env).request("all", "key-1")
    make(env).run_due()

    assert sorted(broker.sells) == [("069500", 10), ("111111", 4)]
    assert env.service.list_runs()[-1].kind_label == "전량 정리"


def test_unsettled_sell_stops_before_buying(
    sessions: sessionmaker[Session], tmp_path: Path
) -> None:
    class StuckBroker(FakeBroker):
        def sell_market(self, stock_code: str, quantity: int) -> OrderAck:
            ack = super().sell_market(stock_code, quantity)
            self.holdings[stock_code] += quantity
            return ack

    broker = StuckBroker(prices=dict(PRICES), holdings={"111111": 10})
    env = Env(sessions, tmp_path, broker)
    env.clock.current = OPEN

    make(env).request("diff", "key-1")
    lines = make(env).run_due()

    run = env.service.list_runs()[0]
    assert (run.kind, run.status) == ("rebal", "failed_after")
    assert "15분" in lines[-1]
    assert broker.orders == {}
    assert env.notifier.titles()[-1] == "[모의투자] 차이 정리를 멈췄습니다"


def test_live_mode_is_refused(sessions: sessionmaker[Session], tmp_path: Path) -> None:
    env = Env(sessions, tmp_path)

    with pytest.raises(RebalanceError, match="모의투자"):
        make(env, "live").request("diff", "key-1")
