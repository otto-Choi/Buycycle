from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest
from streamlit.testing.v1.element_tree import Button

from buycycle.core.broker.fake import FakeBroker
from buycycle.core.broker.models import OrderAck, OrderRejectedError
from buycycle.core.rebalance.quantity import RebalanceMode

APP_PATH = Path(__file__).resolve().parents[1] / "src" / "buycycle" / "ui" / "app.py"


@pytest.fixture
def broker() -> FakeBroker:
    return FakeBroker(holdings={"069500": 10, "360750": 5, "999999": 2})


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, broker: FakeBroker) -> AppTest:
    targets = tmp_path / "targets.csv"
    targets.write_text("종목코드,비중\n069500,6000\n360750,4000\n", encoding="utf-8")
    monkeypatch.setenv("BROKER", "fake")
    monkeypatch.setenv("TRADING_MODE", "paper")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "buycycle.db"))
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backup"))
    monkeypatch.setenv("TARGETS_PATH", str(targets))
    monkeypatch.setattr("buycycle.services.factory.FakeBroker", lambda **kwargs: broker)
    monkeypatch.setattr("buycycle.services.orders.is_order_window", lambda moment: True)
    st.cache_resource.clear()
    return AppTest.from_file(str(APP_PATH), default_timeout=30)


def button(app: AppTest, label: str) -> Button:
    return next(b for b in app.button if label in b.label)


def test_balance_shows_cash_and_sellable_quantities(app: AppTest) -> None:
    app.run()
    button(app, "잔고 조회").click().run()

    assert [m.value for m in app.metric] == ["10,000,000원", "10,000,000원", "10,170,000원"]
    assert app.dataframe[0].value["매도가능수량"].tolist() == [10, 5, 2]


def test_buy_order_and_fill_check_flow(app: AppTest) -> None:
    app.run()
    assert "모의투자" in app.info[0].value

    app.button(key="FormSubmitter:quote_form-시세 조회").click().run()
    assert [m.value for m in app.metric] == ["10,000원", "10주", "100,000원", "0원"]

    button(app, "매수 주문").click().run()
    assert "매수 접수" in app.success[0].value
    assert app.dataframe[0].value["상태"].tolist() == ["접수(미체결)"]

    button(app, "체결 확인").click().run()
    assert app.dataframe[0].value["상태"].tolist() == ["체결 완료"]
    assert app.dataframe[0].value["체결 금액"].tolist() == [100_000]


def test_rejected_order_is_shown_as_error(app: AppTest, monkeypatch: pytest.MonkeyPatch) -> None:
    def reject(self: FakeBroker, stock_code: str, quantity: int) -> OrderAck:
        raise OrderRejectedError("[APBK0952] 주문가능금액을 초과했습니다")

    monkeypatch.setattr(FakeBroker, "buy_market", reject)
    app.run()
    app.button(key="FormSubmitter:quote_form-시세 조회").click().run()

    button(app, "매수 주문").click().run()

    assert not app.success
    assert "거부" in app.error[0].value
    assert "APBK0952" in app.error[0].value


def test_sell_by_amount_rounds_down_to_whole_shares(app: AppTest, broker: FakeBroker) -> None:
    app.run()
    next(r for r in app.radio if r.label == "입력 방식").set_value("금액")
    sell_value = next(n for n in app.number_input if "수량(주) 또는 금액" in n.label)
    sell_value.set_value(25_000)
    app.button(key="FormSubmitter:sell_form-매도 미리보기").click().run()
    assert "2주 / 가능 10주" in [m.value for m in app.metric]

    button(app, "069500 매도 주문").click().run()

    assert "매도 접수" in app.success[0].value
    assert broker.holdings["069500"] == 8


def test_rebalance_sell_only_shows_weights_then_sells_confirmed_lines(
    app: AppTest, broker: FakeBroker
) -> None:
    app.run()
    next(r for r in app.radio if r.label == "방식").set_value(RebalanceMode.SELL)
    app.button(key="FormSubmitter:rebalance_form-리밸런싱 목록 보기").click().run()
    table = app.dataframe[0].value
    assert table["매도 수량"].tolist() == [0, 0, 2]
    assert table["목표 비중(%)"].tolist() == [60.0, 40.0, 0.0]

    button(app, "목록대로 매도만 리밸런싱").click().run()

    assert "999999 2주" in app.success[0].value
    assert broker.holdings["999999"] == 0


def test_sell_all_refuses_when_holdings_changed(app: AppTest, broker: FakeBroker) -> None:
    app.run()
    button(app, "전량 매도 목록 보기").click().run()
    assert app.dataframe[0].value["매도 수량"].tolist() == [10, 5, 2]

    broker.holdings["069500"] = 7
    button(app, "목록대로 전량 매도").click().run()

    assert "목록이 달라 주문하지 않았습니다" in app.error[0].value
    assert broker.orders == {}


def test_cancel_then_reorder_buttons(app: AppTest, broker: FakeBroker) -> None:
    broker.fill_ratio_percent = 50
    app.run()
    app.button(key="FormSubmitter:quote_form-시세 조회").click().run()
    button(app, "매수 주문").click().run()

    button(app, "주문 1번 미체결 취소").click().run()
    assert app.dataframe[0].value["상태"].tolist() == ["미체결 취소"]

    button(app, "주문 1번 재주문").click().run()
    assert app.dataframe[0].value["주문 수량"].tolist() == [5, 10]
    assert not [b for b in app.button if "재주문" in b.label]


def test_reserve_then_cancel(app: AppTest, notifications_to_file: Path) -> None:
    app.run()
    radio = next(r for r in app.radio if r.label == "방식" and r.form_id == "reservation_form")
    radio.set_value(RebalanceMode.BUY)
    next(n for n in app.number_input if n.form_id == "reservation_form").set_value(100_000)
    app.button(key="FormSubmitter:reservation_form-예약").click().run()
    assert "예약 1번" in app.success[0].value
    assert app.dataframe[0].value["상태"].tolist() == ["예약됨"]

    button(app, "예약 1번 취소").click().run()

    assert app.dataframe[0].value["상태"].tolist() == ["취소됨"]
    assert not notifications_to_file.exists()


def test_plan_alert_button_sends_the_plan(app: AppTest, notifications_to_file: Path) -> None:
    app.run()
    next(r for r in app.radio if r.form_id == "rebalance_form").set_value(RebalanceMode.BUY)
    next(n for n in app.number_input if n.form_id == "rebalance_form").set_value(100_000)
    app.button(key="FormSubmitter:rebalance_form-계획 알림 보내기").click().run()

    assert app.success[0].value == "계획 알림을 보냈습니다."
    assert "계획 (매수만" in notifications_to_file.read_text(encoding="utf-8")
