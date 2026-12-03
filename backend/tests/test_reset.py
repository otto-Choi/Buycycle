from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from buycycle.core.broker.fake import FakeBroker
from buycycle.core.calendar import KrxCalendar
from buycycle.services.liquidation import LiquidationError, LiquidationService
from buycycle.services.reset import reset_paper_account
from buycycle.services.trading_hours import KST
from test_runs import Env

OPEN = datetime(2026, 12, 4, 9, 40, tzinfo=KST)


def make(env: Env) -> LiquidationService:
    return LiquidationService(
        env.broker, env.notifier, KrxCalendar(), "paper", lambda moment: None, env.clock.now
    )


def test_reset_sells_then_buys_monthly_and_remainder(
    sessions: sessionmaker[Session], tmp_path: Path
) -> None:
    broker = FakeBroker(
        prices={"069500": 30_000, "360750": 20_000, "111111": 10_000},
        cash=0,
        holdings={"111111": 1_000},
    )
    env = Env(sessions, tmp_path, broker)
    env.clock.current = OPEN

    lines = reset_paper_account(
        make(env), env.service, {"111111": 1_000}, "reset-1", env.clock.sleep
    )

    assert broker.holdings["111111"] == 0
    runs = env.service.list_runs()
    assert [(run.kind, run.status) for run in runs] == [
        ("auto", "completed"),
        ("manual", "completed"),
    ]
    assert runs[0].budget == 1_500_000
    assert runs[1].budget == (10_000_000 - 1_500_000) * 99 // 100
    assert any("임의 매수" in line for line in lines)


def test_reset_stops_when_sell_fails_to_settle(
    sessions: sessionmaker[Session], tmp_path: Path
) -> None:
    class StuckBroker(FakeBroker):
        def sell_market(self, stock_code: str, quantity: int):  # type: ignore[no-untyped-def]  # 테스트 전용 대역
            ack = super().sell_market(stock_code, quantity)
            self.holdings[stock_code] += quantity
            return ack

    broker = StuckBroker(
        prices={"069500": 30_000, "360750": 20_000, "111111": 10_000}, holdings={"111111": 10}
    )
    env = Env(sessions, tmp_path, broker)
    env.clock.current = OPEN

    with pytest.raises(LiquidationError, match="15분"):
        reset_paper_account(make(env), env.service, {"111111": 10}, "reset-1", env.clock.sleep)

    assert env.broker.orders == {}
    assert "계좌 정리 매수를 멈췄습니다" in env.notifier.messages[-1]
