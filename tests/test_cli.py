from pathlib import Path

import pytest

from buycycle.core.broker.fake import FakeBroker
from buycycle.jobs.cli import main
from buycycle.services import gain_of, profit_text


@pytest.fixture
def broker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeBroker:
    fake = FakeBroker(holdings={"069500": 4, "360750": 1}, cash=0)
    monkeypatch.setenv("BROKER", "fake")
    monkeypatch.setenv("TRADING_MODE", "paper")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "buycycle.db"))
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backup"))
    monkeypatch.setattr("buycycle.services.factory.FakeBroker", lambda **kwargs: fake)
    monkeypatch.setattr("buycycle.services.orders.is_order_window", lambda moment: True)
    return fake


def test_balance_lists_sellable_quantity(
    broker: FakeBroker, capsys: pytest.CaptureFixture[str]
) -> None:
    broker.purchase_prices = {"069500": 8_000, "360750": 12_500}
    assert main(["balance"]) == 0

    out = capsys.readouterr().out
    assert "[모의투자]" in out
    assert (
        "069500 069500: 보유 4주, 매도가능 4주, 현재가 10,000원, 평가 40,000원, "
        "매입 32,000원, 손익 +8,000원 (+25.00%)"
    ) in out
    assert "360750 360750: 보유 1주, 매도가능 1주, 현재가 10,000원, 평가 10,000원, " in out
    assert "매입 12,500원, 손익 -2,500원 (-20.00%)" in out
    assert "합계 평가 50,000원, 매입 44,500원, 손익 +5,500원 (+12.36%)" in out


def test_balance_total_names_holdings_without_purchase_and_signs_only_nonzero(
    broker: FakeBroker, capsys: pytest.CaptureFixture[str]
) -> None:
    broker.purchase_prices = {"069500": 10_000, "360750": 0}
    assert main(["balance"]) == 0

    out = capsys.readouterr().out
    assert "평가 40,000원, 매입 40,000원, 손익 0원 (0.00%)" in out
    assert "매입금액이 있는 1종목 합계 평가 40,000원, 매입 40,000원, 손익 0원 (0.00%)" in out
    assert profit_text(gain_of(79_999, 80_000)) == "매입 80,000원, 손익 -1원 (0.00%)"


def test_sell_all_needs_confirmation_string(
    broker: FakeBroker, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["sell-all"]) == 0
    assert "--confirm 069500=4,360750=1" in capsys.readouterr().out
    assert broker.orders == {}

    assert main(["sell-all", "--confirm", "069500=4,360750=1"]) == 0
    assert broker.holdings == {"069500": 0, "360750": 0}


def test_buy_then_orders_lists_it(broker: FakeBroker, capsys: pytest.CaptureFixture[str]) -> None:
    broker.cash = 100_000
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


def test_rebalance_lists_then_orders_with_withdrawal(
    broker: FakeBroker,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    targets = tmp_path / "targets.csv"
    targets.write_text("종목코드,비중\n069500,6000\n360750,4000\n", encoding="utf-8")
    monkeypatch.setenv("TARGETS_PATH", str(targets))

    assert main(["rebalance", "--mode", "both", "--amount", "-10000"]) == 0
    out = capsys.readouterr().out
    assert "069500  80.0% → 66.7% (60.0%)" in out
    assert "🛒 매도 20,000원\n069500  2주 20,000원 (현재가 10,000원)" in out
    assert "--mode both --amount -10000 --confirm s069500=2" in out
    assert broker.orders == {}

    args = ["rebalance", "--mode", "both", "--amount", "-10000", "--confirm", "s069500=2"]
    assert main(args) == 0
    assert "매도 체결 완료 (069500 2주" in capsys.readouterr().out
    assert broker.holdings["069500"] == 2


def test_targets_then_set_targets(
    broker: FakeBroker,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    targets = tmp_path / "targets.csv"
    targets.write_text("종목코드,비중\n069500,6000\n360750,4000\n", encoding="utf-8")
    monkeypatch.setenv("TARGETS_PATH", str(targets))

    assert main(["targets"]) == 0
    assert main(["set-targets", "360750=7000", "069500=3000"]) == 0
    assert main(["set-targets", "069500=30%"]) == 1
    assert main(["set-targets", "069500=3000"]) == 1
    assert main(["targets"]) == 0

    captured = capsys.readouterr()
    assert "069500  60.00% (6000)\n360750  40.00% (4000)" in captured.out
    assert "목표 비중을 바꿨습니다" in captured.out
    assert captured.out.count("069500  30.00% (3000)\n360750  70.00% (7000)") == 2
    assert "종목코드=비중(만분율 정수) 꼴로 적어 주세요: 069500=30%" in captured.err
    assert "비중 합계가 100%(10000)가 아닙니다 (3000)" in captured.err


def test_cancel_then_reorder(broker: FakeBroker, capsys: pytest.CaptureFixture[str]) -> None:
    broker.fill_ratio_percent = 50
    broker.cash = 100_000
    assert main(["buy", "069500", "--amount", "40000"]) == 0
    assert main(["cancel", "1"]) == 0
    assert main(["reorder", "1"]) == 0

    out = capsys.readouterr().out
    assert "주문 1번: 매수 미체결 취소" in out
    assert "주문 2번: 매수 접수(미체결) (069500 2주" in out


def test_reserve_list_and_cancel(
    broker: FakeBroker,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    targets = tmp_path / "targets.csv"
    targets.write_text("종목코드,비중\n069500,6000\n360750,4000\n", encoding="utf-8")
    monkeypatch.setenv("TARGETS_PATH", str(targets))

    assert main(["reserve", "--mode", "buy", "--amount", "100000"]) == 0
    assert main(["reservations"]) == 0
    assert main(["cancel-reservation", "1"]) == 0
    assert main(["cancel-reservation", "1"]) == 1
    assert main(["resolve-reservation", "1", "--carry"]) == 1

    captured = capsys.readouterr()
    assert "매수만 100,000원, 예약됨" in captured.out
    assert "매수만 100,000원, 취소됨" in captured.out
    assert "취소됨 상태라 취소할 수 없습니다" in captured.err
    assert "확인할 것이 없습니다" in captured.err


def test_runner_switch_stops_run_reservations(
    broker: FakeBroker, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["runner"]) == 0
    assert main(["runner", "off"]) == 0
    assert main(["run-reservations"]) == 0
    assert main(["runner", "on"]) == 0

    out = [line for line in capsys.readouterr().out.splitlines() if line != "[모의투자]"]
    assert out == [
        "예약 실행기: 켜짐",
        "예약 실행기: 꺼짐",
        "예약 실행기가 꺼져 있어 예약을 실행하지 않음",
        "예약 실행기: 켜짐",
    ]


def test_scheduled_run_failure_prints_cause_logs_and_alerts(
    broker: FakeBroker,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    notifications_to_file: Path,
) -> None:
    def boom(self: object) -> list[str]:
        raise RuntimeError("boom")

    monkeypatch.setattr("buycycle.services.reservations.ReservationService.run", boom)

    assert main(["run-reservations"]) == 1

    err = capsys.readouterr().err
    assert "오류: 예상하지 못한 오류 RuntimeError: boom" in err
    assert "buycycle.log" in err
    assert "Traceback" in (tmp_path / "buycycle.log").read_text(encoding="utf-8")
    assert "run-reservations)이 멈췄습니다" in notifications_to_file.read_text(encoding="utf-8")
