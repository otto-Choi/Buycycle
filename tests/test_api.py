from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from buycycle.api.app import SCHEMA_FILE, create_app, get_services, schema_text
from buycycle.core.broker.fake import FakeBroker


@pytest.fixture
def broker() -> FakeBroker:
    return FakeBroker(holdings={"069500": 10, "360750": 5, "999999": 2})


@pytest.fixture
def client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, broker: FakeBroker
) -> Iterator[TestClient]:
    targets = tmp_path / "targets.csv"
    targets.write_text("종목코드,비중\n069500,6000\n360750,4000\n", encoding="utf-8")
    monkeypatch.setenv("BROKER", "fake")
    monkeypatch.setenv("TRADING_MODE", "paper")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "buycycle.db"))
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backup"))
    monkeypatch.setenv("TARGETS_PATH", str(targets))
    monkeypatch.setattr("buycycle.services.factory.FakeBroker", lambda **kwargs: broker)
    monkeypatch.setattr("buycycle.services.orders.is_order_window", lambda moment: True)
    get_services.cache_clear()
    with TestClient(create_app(), base_url="http://127.0.0.1") as client:
        yield client
    get_services.cache_clear()


def ok(client: TestClient, method: str, url: str, body: object = None) -> dict[str, object]:
    response = client.request(method, url, json=body)
    assert response.status_code == 200, response.text
    reply: dict[str, object] = response.json()
    return reply


def test_balance_shows_cash_and_sellable_quantities(client: TestClient) -> None:
    summary = ok(client, "GET", "/api/account")

    assert (summary["cash"], summary["orderable_cash"], summary["total_value"]) == (
        10_000_000,
        10_000_000,
        10_170_000,
    )
    assert summary["holdings"] == [
        {
            "stock_code": code,
            "name": code,
            "quantity": quantity,
            "sellable_quantity": quantity,
            "price": 10_000,
            "value": quantity * 10_000,
            "purchase_amount": quantity * 10_000,
        }
        for code, quantity in [("069500", 10), ("360750", 5), ("999999", 2)]
    ]


def test_balance_shows_the_saved_snapshot_until_refreshed(
    client: TestClient, broker: FakeBroker
) -> None:
    first = ok(client, "GET", "/api/account")
    broker.holdings["069500"] = 30

    again = ok(client, "GET", "/api/account")
    refreshed = ok(client, "POST", "/api/account/refresh")

    assert again == first
    holdings = refreshed["holdings"]
    assert isinstance(holdings, list)
    assert [h["quantity"] for h in holdings] == [30, 5, 2]
    assert str(refreshed["fetched_at"]) > str(first["fetched_at"])
    assert ok(client, "GET", "/api/account") == refreshed


def test_balance_shows_rp_kept_in_the_saved_snapshot(
    client: TestClient, broker: FakeBroker
) -> None:
    broker.rp = 6_325_724
    broker.purchase_prices = {"069500": 8_000}

    refreshed = ok(client, "POST", "/api/account/refresh")

    assert refreshed["rp_value"] == 6_325_724
    saved = ok(client, "GET", "/api/account")
    assert saved["rp_value"] == 6_325_724
    assert isinstance(saved["holdings"], list)
    assert saved["holdings"][0]["purchase_amount"] == 80_000
    value = saved["holdings"][0]["value"]
    assert isinstance(saved["gains"], dict)
    assert saved["gains"]["069500"] == {
        "purchase": 80_000,
        "profit": value - 80_000,
        "rate": round((value - 80_000) / 800, 2),
    }


def test_stock_names_cover_codes_not_held(client: TestClient, broker: FakeBroker) -> None:
    broker.names = {"069500": "KODEX 200", "133690": "TIGER 미국나스닥100"}

    names = ok(client, "GET", "/api/stock-names?codes=133690&codes=069500&codes=123456")
    weights = ok(client, "GET", "/api/overview")["weights"]

    assert names == {"069500": "KODEX 200", "133690": "TIGER 미국나스닥100", "123456": "123456"}
    assert isinstance(weights, list)
    assert {w["stock_code"]: w["name"] for w in weights}["069500"] == "KODEX 200"


def test_balance_names_win_over_the_listed_names(client: TestClient, broker: FakeBroker) -> None:
    broker.names = {"069500": "KODEX 200"}
    ok(client, "POST", "/api/account/refresh")
    broker.names = {"069500": "옛 이름"}

    assert ok(client, "GET", "/api/stock-names?codes=069500") == {"069500": "KODEX 200"}


def test_overview_shows_weights_against_targets(client: TestClient) -> None:
    overview = ok(client, "GET", "/api/overview")

    weights = overview["weights"]
    assert isinstance(weights, list)
    assert [(w["stock_code"], w["weight"], w["target_weight"]) for w in weights] == [
        ("069500", 5882, 6000),
        ("360750", 2941, 4000),
        ("999999", 1176, 0),
    ]
    assert (overview["targets_error"], overview["carry_balance"]) == (None, 0)


def test_overview_suggests_buy_and_sell_only_while_a_weight_is_far_off(client: TestClient) -> None:
    far_off = ok(client, "GET", "/api/overview")["rebalance_suggestion"]
    client.put(
        "/api/targets",
        json=[
            {"stock_code": "069500", "weight": 5600},
            {"stock_code": "360750", "weight": 3400},
            {"stock_code": "999999", "weight": 1000},
        ],
    )
    close = ok(client, "GET", "/api/overview")["rebalance_suggestion"]

    assert far_off == (
        "목표 비중과 5.0%p 이상 차이: 360750 -10.6%p, 999999 +11.8%p. "
        "매수+매도 리밸런싱을 고려해 주세요 "
        "(리밸런싱 화면의 매수+매도 또는 buycycle rebalance --mode both)"
    )
    assert close is None


def test_targets_round_trip_and_the_overview_follows(client: TestClient) -> None:
    assert client.get("/api/targets").json() == [
        {"stock_code": "069500", "weight": 6000},
        {"stock_code": "360750", "weight": 4000},
    ]

    new = [{"stock_code": "069500", "weight": 2500}, {"stock_code": "999999", "weight": 7500}]
    saved = client.put("/api/targets", json=new)
    refused = client.put("/api/targets", json=[{"stock_code": "069500", "weight": 9000}])

    assert (saved.status_code, saved.json()) == (200, new)
    assert (refused.status_code, refused.json()["detail"]) == (
        400,
        "비중 합계가 100%(10000)가 아닙니다 (9000)",
    )
    assert client.get("/api/targets").json() == new
    weights = ok(client, "GET", "/api/overview")["weights"]
    assert isinstance(weights, list)
    assert [(w["stock_code"], w["target_weight"]) for w in weights] == [
        ("069500", 2500),
        ("360750", 0),
        ("999999", 7500),
    ]


def test_buy_order_and_fill_check_flow(client: TestClient) -> None:
    info = ok(client, "GET", "/api/info")
    assert (info["mode_label"], info["orders_enabled"]) == ("모의투자", True)
    assert str(info["order_time_text"]).startswith(
        "주문 예정: 거래일 9시 30분. 실행기가 9시 20분까지 돌면 이 시각에, 늦게 돌면 실행 10분 뒤에"
    )
    quote = ok(client, "POST", "/api/buy/quote", {"stock_code": "069500", "amount": 100_000})
    assert (quote["price"], quote["quantity"], quote["estimated_cost"], quote["leftover"]) == (
        10_000,
        10,
        100_000,
        0,
    )

    body = {"stock_code": "069500", "amount": 100_000, "request_key": "k"}
    order = ok(client, "POST", "/api/buy", body)
    assert (order["status_label"], order["can_check_fill"]) == ("접수(미체결)", True)

    filled = ok(client, "POST", f"/api/orders/{order['id']}/fill")
    assert (filled["status_label"], filled["filled_amount"]) == ("체결 완료", 100_000)
    assert client.get("/api/orders").json() == [filled]

    history = client.get("/api/performance").json()
    today = str(filled["created_at"])[:10]
    assert history["flows"] == [{"day": today, "amount": 100_000}]
    assert history["points"][-1] == {"day": today, "value": 100_000, "invested": 100_000}
    assert "360750(기록 0주, 잔고 5주)" in history["mismatch"]


def test_sell_by_amount_rounds_down_to_whole_shares(client: TestClient, broker: FakeBroker) -> None:
    quote = ok(client, "POST", "/api/sell/quote", {"stock_code": "069500", "amount": 25_000})
    assert (quote["quantity"], quote["sellable_quantity"]) == (2, 10)

    body = {"stock_code": "069500", "amount": 25_000, "request_key": "k"}
    order = ok(client, "POST", "/api/sell", body)

    assert order["side_label"] == "매도"
    assert broker.holdings["069500"] == 8


def test_rebalance_sell_only_shows_weights_then_sells_confirmed_lines(
    client: TestClient, broker: FakeBroker
) -> None:
    plan = ok(client, "POST", "/api/rebalance/plan", {"mode": "sell", "amount": None})
    lines = plan["lines"]
    assert isinstance(lines, list)
    assert [line["sell_quantity"] for line in lines] == [0, 0, 2]
    assert [line["target_weight"] for line in lines] == [6000, 4000, 0]

    body = {"mode": "sell", "confirmation": plan["confirmation"], "request_key": "k"}
    result = ok(client, "POST", "/api/rebalance", body)

    orders = result["orders"]
    assert isinstance(orders, list)
    assert [o["stock_code"] for o in orders] == ["999999"]
    assert broker.holdings["999999"] == 0


def test_trade_error_is_400_with_its_message(client: TestClient, broker: FakeBroker) -> None:
    plan = ok(client, "GET", "/api/sell/all")
    broker.holdings["069500"] = 7

    response = client.post(
        "/api/sell/all", json={"confirmation": plan["confirmation"], "request_key": "k"}
    )

    assert response.status_code == 400
    assert "목록이 달라 주문하지 않았습니다" in response.json()["detail"]
    assert broker.orders == {}


def test_runner_switch(client: TestClient) -> None:
    status = client.get("/api/runner").json()
    assert (status["enabled"], status["last_run_at"], status["last_run"]) == (True, None, [])
    assert ok(client, "PUT", "/api/runner", {"enabled": False})["enabled"] is False
    assert client.get("/api/runner").json()["enabled"] is False


def test_reserve_then_cancel(client: TestClient, notifications_to_file: Path) -> None:
    reserved = ok(client, "POST", "/api/reservations", {"mode": "buy", "amount": 100_000})
    reservation = reserved["reservation"]
    assert isinstance(reservation, dict)
    assert (reservation["id"], reservation["status_label"]) == (1, "예약됨")
    edited = ok(client, "PUT", "/api/reservations/1", {"mode": "buy", "amount": 200_000})
    assert isinstance(edited["reservation"], dict)
    assert (edited["reservation"]["id"], edited["reservation"]["amount"]) == (1, 200_000)

    cancelled = ok(client, "POST", "/api/reservations/1/cancel")

    assert cancelled["status_label"] == "취소됨"
    assert [r["status_label"] for r in client.get("/api/reservations").json()] == ["취소됨"]
    assert not notifications_to_file.exists()
    refused = client.post("/api/reservations/1/resolve", json={"resolution": "carry"})
    assert refused.status_code == 400
    assert "확인할 것이 없습니다" in refused.json()["detail"]
    late = client.put("/api/reservations/1", json={"mode": "buy", "amount": 200_000})
    assert late.status_code == 400


def test_plan_alert_sends_the_plan(client: TestClient, notifications_to_file: Path) -> None:
    ok(client, "POST", "/api/rebalance/notify", {"mode": "buy", "amount": 100_000})

    assert "계획 (매수만" in notifications_to_file.read_text(encoding="utf-8")


def test_only_local_hosts_are_served(client: TestClient) -> None:
    assert client.get("/api/info", headers={"host": "evil.example"}).status_code == 400


def test_form_posts_are_not_read_as_json(client: TestClient, broker: FakeBroker) -> None:
    form = "stock_code=069500&amount=100000&request_key=k"
    headers = {"content-type": "application/x-www-form-urlencoded"}

    response = client.post("/api/buy", content=form, headers=headers)
    targets = client.put("/api/targets", content="069500=10000", headers=headers)

    assert (response.status_code, targets.status_code) == (422, 422)
    assert broker.orders == {}


def test_frontend_schema_is_current(client: TestClient) -> None:
    assert SCHEMA_FILE.read_text(encoding="utf-8") == schema_text(), (
        "API를 바꿨으면 uv run poe api-schema로 frontend/openapi.json을 다시 쓴다. "
        "화면의 타입(frontend/src/schema.d.ts)이 이 파일에서 만들어진다"
    )
