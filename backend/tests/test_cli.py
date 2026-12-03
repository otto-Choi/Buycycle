from pathlib import Path

import pytest

from buycycle.jobs.cli import main


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name, value in {
        "BROKER": "fake",
        "TRADING_MODE": "paper",
        "NOTIFIER": "file",
        "DATABASE_PATH": str(tmp_path / "data" / "buycycle.db"),
        "BACKUP_DIR": str(tmp_path / "data" / "backup"),
        "OUTPUT_DIR": str(tmp_path / "output"),
        "TARGETS_CSV": str(tmp_path / "targets.csv"),
        "EXTRA_HOLIDAYS_FILE": str(tmp_path / "market-holidays.txt"),
    }.items():
        monkeypatch.setenv(name, value)
    (tmp_path / "targets.csv").write_text("종목코드,비중\n069500,6000\n360750,4000\n", "utf-8")
    return tmp_path


def test_import_targets_and_plan(workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["import-targets"]) == 0
    assert main(["plan"]) == 0

    out = capsys.readouterr().out
    assert "069500: 60.00%" in out
    assert "[모의투자]" in out and "투입 금액 1,500,000원" in out
    assert "import-targets" not in out
    assert (workspace / "output" / "jobs.log").exists()


def test_errors_exit_non_zero(workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["plan"]) == 1
    assert "목표 비중을 먼저 등록" in capsys.readouterr().out


def test_buy_over_cap_needs_confirmation(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["import-targets"])

    assert main(["buy", "6000000", "--key", "k"]) == 1
    assert "상한" in capsys.readouterr().out


def test_stop_and_status_without_runs(workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["stop"]) == 0
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "정지할 실행이 없습니다" in out and "이월액 합계 0원" in out


def test_check_reports_each_step(workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["check"]) == 0

    out = capsys.readouterr().out
    assert out.count("[성공]") == 4
    assert "069500 현재가" in out
    assert "연결 확인" in (workspace / "output" / "notifications.log").read_text("utf-8")


def test_sell_all_without_confirm_only_lists(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["sell-all"]) == 0
    assert "매도할 보유 종목이 없습니다" in capsys.readouterr().out


def test_month_option_requires_year_month(workspace: Path) -> None:
    with pytest.raises(SystemExit):
        main(["run", "--month", "2027-13"])
