from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from buycycle.core.broker.fake import FakeBroker
from buycycle.core.broker.models import OrderAck, OrderRejectedError

APP_PATH = Path(__file__).resolve().parents[1] / "src" / "buycycle" / "ui" / "app.py"


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AppTest:
    monkeypatch.setenv("BROKER", "fake")
    monkeypatch.setenv("TRADING_MODE", "paper")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "buycycle.db"))
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backup"))
    monkeypatch.setattr("buycycle.services.buy.is_order_window", lambda moment: True)
    st.cache_resource.clear()
    return AppTest.from_file(str(APP_PATH), default_timeout=30)


def test_quote_order_and_fill_check_flow(app: AppTest) -> None:
    app.run()
    assert "모의투자" in app.info[0].value

    app.button[0].click().run()
    assert [metric.value for metric in app.metric] == ["10,000원", "10주", "100,000원", "0원"]

    order_button = next(button for button in app.button if "매수 주문" in button.label)
    order_button.click().run()
    assert "접수" in app.success[0].value
    assert app.dataframe[0].value["상태"].tolist() == ["접수(미체결)"]

    check_button = next(button for button in app.button if "체결 확인" in button.label)
    check_button.click().run()
    assert app.dataframe[0].value["상태"].tolist() == ["체결 완료"]
    assert app.dataframe[0].value["체결 금액"].tolist() == [100_000]


def test_rejected_order_is_shown_as_error(app: AppTest, monkeypatch: pytest.MonkeyPatch) -> None:
    def reject(self: FakeBroker, stock_code: str, quantity: int) -> OrderAck:
        raise OrderRejectedError("[APBK0952] 주문가능금액을 초과했습니다")

    monkeypatch.setattr(FakeBroker, "buy_market", reject)
    app.run()
    app.button[0].click().run()

    next(button for button in app.button if "매수 주문" in button.label).click().run()

    assert not app.success
    assert "거부" in app.error[0].value
    assert "APBK0952" in app.error[0].value
