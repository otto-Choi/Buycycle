from pathlib import Path

import pytest

from buycycle.core.broker.fake import FakeBroker
from buycycle.jobs.cli import main


@pytest.fixture
def broker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeBroker:
    fake = FakeBroker(holdings={"069500": 4, "360750": 1}, cash=0)
    monkeypatch.setenv("BROKER", "fake")
    monkeypatch.setenv("TRADING_MODE", "paper")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "buycycle.db"))
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backup"))
    monkeypatch.setattr("buycycle.services.factory.FakeBroker", lambda: fake)
    monkeypatch.setattr("buycycle.services.orders.is_order_window", lambda moment: True)
    return fake


def test_balance_lists_sellable_quantity(
    broker: FakeBroker, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["balance"]) == 0

    out = capsys.readouterr().out
    assert "[모의투자]" in out
    assert "069500 069500: 보유 4주, 매도가능 4주" in out


def test_sell_all_needs_confirmation_string(
    broker: FakeBroker, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["sell-all"]) == 0
    assert "--confirm 069500=4,360750=1" in capsys.readouterr().out
    assert broker.orders == {}

    assert main(["sell-all", "--confirm", "069500=4,360750=1"]) == 0
    assert broker.holdings == {"069500": 0, "360750": 0}


def test_stale_confirmation_is_refused(
    broker: FakeBroker, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["sell-all", "--confirm", "069500=5,360750=1"]) == 1

    assert "목록이 달라" in capsys.readouterr().err
    assert broker.orders == {}


def test_buy_then_orders_lists_it(broker: FakeBroker, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["buy", "069500", "--amount", "35000"]) == 0
    assert main(["orders"]) == 0

    out = capsys.readouterr().out
    assert "주문 1번: 매수 접수(미체결) (069500 3주" in out
    assert out.count("주문 1번") == 2
    assert list(broker.orders.values()) == [("069500", 3, 10_000)]


def test_sell_then_fill(broker: FakeBroker, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["sell", "069500", "--quantity", "2"]) == 0
    assert main(["fill", "1"]) == 0

    assert "매도 체결 완료 (069500 2주" in capsys.readouterr().out
