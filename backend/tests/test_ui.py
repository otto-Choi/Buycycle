from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

APP_PATH = Path(__file__).resolve().parents[1] / "src" / "buycycle" / "ui" / "app.py"


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AppTest:
    monkeypatch.setenv("BROKER", "fake")
    monkeypatch.setenv("TRADING_MODE", "paper")
    monkeypatch.setenv("NOTIFIER", "file")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "buycycle.db"))
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backup"))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "output"))
    monkeypatch.setenv("TARGETS_CSV", str(tmp_path / "targets.csv"))
    monkeypatch.setenv("EXTRA_HOLIDAYS_FILE", str(tmp_path / "none.txt"))
    (tmp_path / "targets.csv").write_text("069500,6000\n360750,4000\n", encoding="utf-8")
    monkeypatch.setattr("buycycle.services.buy.is_order_window", lambda moment, calendar: True)
    st.cache_resource.clear()
    return AppTest.from_file(str(APP_PATH), default_timeout=30)


def click(app: AppTest, label_part: str) -> None:
    next(button for button in app.button if label_part in button.label).click().run()


def test_mode_banner_and_targets_import(app: AppTest) -> None:
    app.run()
    assert "모의투자" in app.info[0].value
    assert any("목표 비중을 먼저 등록" in warning.value for warning in app.warning)

    click(app, "CSV에서 가져오기")
    click(app, "계획 새로고침")

    assert not app.exception
    metrics = {metric.label: metric.value for metric in app.metric}
    assert metrics["투입 금액"] == "1,500,000원"


def test_manual_request_after_hours_can_be_canceled(
    app: AppTest, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("buycycle.services.runs.is_order_window", lambda moment, calendar: False)
    app.run()
    click(app, "CSV에서 가져오기")

    click(app, "임의 매수 요청")
    assert any("예약했습니다" in success.value for success in app.success)

    click(app, "예약 취소")
    assert app.dataframe[-2].value["상태"].tolist() == ["예약 취소"]


def test_single_stock_quote_order_and_fill_check(app: AppTest) -> None:
    app.run()

    click(app, "시세 조회")
    assert [metric.value for metric in app.metric][-4:] == ["10,000원", "10주", "100,000원", "0원"]

    click(app, "매수 주문")
    assert any("접수" in success.value for success in app.success)
    assert app.dataframe[-1].value["상태"].tolist() == ["접수(미체결)"]

    click(app, "체결 확인")
    assert app.dataframe[-1].value["상태"].tolist() == ["체결 완료"]
    assert app.dataframe[-1].value["체결 금액"].tolist() == [100_000]
