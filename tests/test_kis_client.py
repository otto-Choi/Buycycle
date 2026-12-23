import ast
import inspect
import io
import json
import zipfile
from datetime import date, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
import responses

from buycycle.core.broker import kis
from buycycle.core.broker.kis import (
    BALANCE_PATH,
    DAILY_FILLS_PATH,
    DAILY_PRICE_PATH,
    KST,
    ORDER_PATH,
    ORDERABLE_PATH,
    PAPER,
    PRICE_PATH,
    TOKEN_PATH,
    KisAccount,
    KisClient,
)
from buycycle.core.broker.models import (
    BrokerError,
    CachedToken,
    OrderRejectedError,
    OrderStatusUnknownError,
    PriceUnavailableError,
)

NOW = datetime(2026, 12, 3, 10, 0, tzinfo=KST)
ACCOUNT = KisAccount("app-key", "app-secret", "12345678", "01")


class MemoryTokenStore:
    def __init__(self, token: CachedToken | None = None) -> None:
        self.token = token
        self.saved: list[CachedToken] = []

    def load(self, mode: str) -> CachedToken | None:
        return self.token

    def save(self, mode: str, token: CachedToken) -> None:
        self.token = token
        self.saved.append(token)


def make_client(store: MemoryTokenStore) -> KisClient:
    return KisClient(ACCOUNT, store, now=lambda: NOW, sleep=lambda _: None)


def add_token(token: str = "issued") -> None:
    responses.post(
        PAPER.base_url + TOKEN_PATH,
        json={"access_token": token, "access_token_token_expired": "2026-12-04 10:00:00"},
    )


def add_price(price: str = "35000", halted: str = "N") -> None:
    responses.get(
        PAPER.base_url + PRICE_PATH,
        json={
            "rt_cd": "0",
            "msg_cd": "MCA00000",
            "output": {"stck_prpr": price, "temp_stop_yn": halted},
        },
    )


def valid_token() -> CachedToken:
    return CachedToken("cached", NOW + timedelta(hours=5))


RATE_LIMITED = {"rt_cd": "1", "msg_cd": "EGW00201", "msg1": "초당 거래건수를 초과하였습니다."}


@responses.activate
def test_retries_rate_limited_request() -> None:
    responses.get(PAPER.base_url + PRICE_PATH, status=500, json=RATE_LIMITED)
    add_price()

    assert make_client(MemoryTokenStore(valid_token())).get_price("069500") == 35_000


@responses.activate
def test_retries_rate_limited_order_without_rejecting_it() -> None:
    responses.post(PAPER.base_url + ORDER_PATH, status=500, json=RATE_LIMITED)
    responses.post(PAPER.base_url + ORDER_PATH, json={"rt_cd": "0", "output": {"ODNO": "0000117"}})

    ack = make_client(MemoryTokenStore(valid_token())).buy_market("069500", 3)

    assert ack.order_no == "0000117"


LEDGER_RATE_LIMITED = {
    "rt_cd": "1",
    "msg_cd": "EGW00215",
    "msg1": "원장에서 허용 가능한 초당 거래건수를 초과하였습니다.",
}


@responses.activate
def test_retries_ledger_rate_limited_query() -> None:
    responses.get(PAPER.base_url + PRICE_PATH, status=500, json=LEDGER_RATE_LIMITED)
    add_price()

    assert make_client(MemoryTokenStore(valid_token())).get_price("069500") == 35_000


@responses.activate
def test_does_not_resend_ledger_rate_limited_order() -> None:
    responses.post(PAPER.base_url + ORDER_PATH, status=500, json=LEDGER_RATE_LIMITED)

    with pytest.raises(OrderRejectedError, match="EGW00215"):
        make_client(MemoryTokenStore(valid_token())).buy_market("069500", 3)
    assert len(responses.calls) == 1


@responses.activate
def test_gives_up_after_repeated_rate_limit() -> None:
    responses.get(PAPER.base_url + PRICE_PATH, status=500, json=RATE_LIMITED)

    with pytest.raises(BrokerError, match="EGW00201"):
        make_client(MemoryTokenStore(valid_token())).get_price("069500")
    assert len(responses.calls) == 5


@responses.activate
def test_spaces_consecutive_calls_one_second_apart() -> None:
    add_price()
    add_price()
    ticks = iter([10.0, 10.2, 11.0])
    waits: list[float] = []
    client = KisClient(
        ACCOUNT,
        MemoryTokenStore(valid_token()),
        now=lambda: NOW,
        sleep=waits.append,
        clock=lambda: next(ticks),
    )

    client.get_price("069500")
    client.get_price("069500")

    assert waits == [pytest.approx(0.8)]


@responses.activate
def test_issues_and_caches_token_when_none_stored() -> None:
    store = MemoryTokenStore()
    add_token()
    add_price()

    assert make_client(store).get_price("069500") == 35_000
    assert store.saved == [CachedToken("issued", datetime(2026, 12, 4, 10, 0, tzinfo=KST))]
    assert responses.calls[1].request.headers["authorization"] == "Bearer issued"
    assert responses.calls[1].request.headers["tr_id"] == "FHKST01010100"


@responses.activate
def test_reuses_cached_token_until_one_hour_before_expiry() -> None:
    store = MemoryTokenStore(valid_token())
    add_price()

    make_client(store).get_price("069500")

    assert store.saved == []
    assert len(responses.calls) == 1


@responses.activate
def test_reissues_token_within_one_hour_of_expiry() -> None:
    store = MemoryTokenStore(CachedToken("old", NOW + timedelta(minutes=59)))
    add_token()
    add_price()

    make_client(store).get_price("069500")

    assert [token.access_token for token in store.saved] == ["issued"]


@responses.activate
def test_reissues_once_and_retries_on_expired_token_error() -> None:
    store = MemoryTokenStore(valid_token())
    responses.get(
        PAPER.base_url + PRICE_PATH,
        status=500,
        json={"rt_cd": "1", "msg_cd": "EGW00123", "msg1": "기간이 만료된 token 입니다."},
    )
    add_token()
    add_price()

    assert make_client(store).get_price("069500") == 35_000
    assert len(store.saved) == 1


@responses.activate
def test_halted_stock_has_no_price() -> None:
    add_price(halted="Y")

    with pytest.raises(PriceUnavailableError):
        make_client(MemoryTokenStore(valid_token())).get_price("069500")


@responses.activate
def test_network_error_on_price_is_broker_error() -> None:
    responses.get(PAPER.base_url + PRICE_PATH, body=requests.ConnectionError("down"))

    with pytest.raises(BrokerError):
        make_client(MemoryTokenStore(valid_token())).get_price("069500")


@responses.activate
def test_buy_market_sends_paper_market_order() -> None:
    responses.post(
        PAPER.base_url + ORDER_PATH,
        json={"rt_cd": "0", "msg_cd": "APBK0013", "output": {"ODNO": "0000117057"}},
    )

    ack = make_client(MemoryTokenStore(valid_token())).buy_market("069500", 2)

    assert ack.order_no == "0000117057"
    request = responses.calls[0].request
    assert request.headers["tr_id"] == "VTTC0012U"
    assert request.body is not None
    body = json.loads(request.body)
    assert (body["ORD_DVSN"], body["ORD_UNPR"]) == ("01", "0")
    assert (body["PDNO"], body["ORD_QTY"]) == ("069500", "2")
    assert (body["CANO"], body["ACNT_PRDT_CD"]) == ("12345678", "01")


@responses.activate
def test_buy_market_rejection() -> None:
    responses.post(
        PAPER.base_url + ORDER_PATH,
        json={"rt_cd": "1", "msg_cd": "APBK0919", "msg1": "주문가능금액을 초과 했습니다"},
    )

    with pytest.raises(OrderRejectedError, match="주문가능금액"):
        make_client(MemoryTokenStore(valid_token())).buy_market("069500", 2)


@responses.activate
def test_buy_market_timeout_is_unknown_status() -> None:
    responses.post(PAPER.base_url + ORDER_PATH, body=requests.Timeout("slow"))

    with pytest.raises(OrderStatusUnknownError):
        make_client(MemoryTokenStore(valid_token())).buy_market("069500", 2)


@responses.activate
def test_get_fill_matches_order_number() -> None:
    responses.get(
        PAPER.base_url + DAILY_FILLS_PATH,
        json={
            "rt_cd": "0",
            "output1": [
                {"odno": "0000000001", "ord_qty": "5", "tot_ccld_qty": "5"},
                {
                    "odno": "0000117057",
                    "ord_qty": "2",
                    "tot_ccld_qty": "1",
                    "tot_ccld_amt": "35000",
                    "rmn_qty": "1",
                    "rjct_qty": "0",
                },
            ],
        },
    )

    fill = make_client(MemoryTokenStore(valid_token())).get_fill("117057", date(2026, 12, 3))

    assert fill is not None
    assert (fill.ordered_quantity, fill.filled_quantity, fill.filled_amount) == (2, 1, 35_000)
    assert fill.remaining_quantity == 1
    request = responses.calls[0].request
    assert request.headers["tr_id"] == "VTTC0081R"
    assert "INQR_STRT_DT=20261203" in (request.url or "")


@responses.activate
def test_get_fill_returns_none_when_order_missing() -> None:
    responses.get(PAPER.base_url + DAILY_FILLS_PATH, json={"rt_cd": "0", "output1": []})

    assert make_client(MemoryTokenStore(valid_token())).get_fill("1", date(2026, 12, 3)) is None


@responses.activate
def test_sell_market_sends_paper_sell_order() -> None:
    responses.post(PAPER.base_url + ORDER_PATH, json={"rt_cd": "0", "output": {"ODNO": "0000200"}})

    ack = make_client(MemoryTokenStore(valid_token())).sell_market("069500", 3)

    assert ack.order_no == "0000200"
    request = responses.calls[0].request
    assert request.headers["tr_id"] == "VTTC0011U"
    assert request.body is not None
    body = json.loads(request.body)
    assert (body["PDNO"], body["ORD_QTY"], body["ORD_DVSN"], body["SLL_TYPE"]) == (
        "069500",
        "3",
        "01",
        "01",
    )


def balance_row(code: str, quantity: str, sellable: str) -> dict[str, str]:
    return {
        "pdno": code,
        "prdt_name": f"name-{code}",
        "hldg_qty": quantity,
        "ord_psbl_qty": sellable,
        "prpr": "89000",
        "evlu_amt": str(int(quantity) * 89_000),
        "pchs_amt": str(int(quantity) * 80_000),
    }


@responses.activate
def test_balance_reads_all_pages_and_d2_cash() -> None:
    summary = [{"prvs_rcdl_excc_amt": "1500000", "dnca_tot_amt": "100", "tot_evlu_amt": "9"}]
    responses.get(
        PAPER.base_url + BALANCE_PATH,
        json={
            "rt_cd": "0",
            "output1": [balance_row("069500", "3", "2"), balance_row("111111", "0", "0")],
            "output2": summary,
            "ctx_area_fk100": "FK",
            "ctx_area_nk100": "NK",
        },
        headers={"tr_cont": "M"},
    )
    responses.get(
        PAPER.base_url + BALANCE_PATH,
        json={"rt_cd": "0", "output1": [balance_row("360750", "5", "5")], "output2": summary},
        headers={"tr_cont": "D"},
    )

    balance = make_client(MemoryTokenStore(valid_token())).get_balance()

    assert [
        (h.stock_code, h.quantity, h.sellable_quantity, h.purchase_amount) for h in balance.holdings
    ] == [
        ("069500", 3, 2, 240_000),
        ("360750", 5, 5, 400_000),
    ]
    assert (balance.cash, balance.total_value) == (1_500_000, 9)
    second = responses.calls[1].request
    assert second.headers["tr_cont"] == "N"
    assert second.headers["tr_id"] == "VTTC8434R"
    assert "CTX_AREA_NK100=NK" in str(second.url)


@responses.activate
def test_orderable_cash() -> None:
    responses.get(
        PAPER.base_url + ORDERABLE_PATH,
        json={"rt_cd": "0", "output": {"ord_psbl_cash": "4321000"}},
    )

    assert make_client(MemoryTokenStore(valid_token())).get_orderable_cash() == 4_321_000
    assert responses.calls[0].request.headers["tr_id"] == "VTTC8908R"


@responses.activate
def test_dropped_connection_is_retried_for_queries_only() -> None:
    responses.get(PAPER.base_url + PRICE_PATH, body=requests.ConnectionError("reset"))
    add_price()
    responses.post(PAPER.base_url + ORDER_PATH, body=requests.ConnectionError("reset"))
    client = make_client(MemoryTokenStore(valid_token()))

    assert client.get_price("069500") == 35_000
    with pytest.raises(OrderStatusUnknownError):
        client.buy_market("069500", 1)
    assert len(responses.calls) == 3


@responses.activate
def test_order_is_sent_on_a_new_connection() -> None:
    events: list[str] = []

    class RecordingSession(requests.Session):
        def close(self) -> None:
            events.append("close")
            super().close()

    def order(_: requests.PreparedRequest) -> tuple[int, dict[str, str], str]:
        events.append("order")
        return 200, {}, json.dumps({"rt_cd": "0", "output": {"ODNO": "1"}})

    responses.add_callback(responses.POST, PAPER.base_url + ORDER_PATH, callback=order)
    client = KisClient(
        ACCOUNT,
        MemoryTokenStore(valid_token()),
        session=RecordingSession(),
        now=lambda: NOW,
        sleep=lambda _: None,
    )

    client.sell_market("069500", 1)

    assert events == ["close", "order"]


def test_only_send_touches_the_http_session() -> None:
    client_class = next(
        node
        for node in ast.parse(inspect.getsource(kis)).body
        if isinstance(node, ast.ClassDef) and node.name == "KisClient"
    )
    users = {
        method.name
        for method in client_class.body
        if isinstance(method, ast.FunctionDef)
        for node in ast.walk(method)
        if isinstance(node, ast.Attribute) and node.attr == "_session"
    }

    assert users == {"__init__", "_send"}, (
        "KIS 요청은 KisClient._send로만 보낸다. 쉬던 연결 처리가 거기에만 있다 (D-063, D-064)"
    )


@responses.activate
def test_cancel_sends_all_remaining_quantity_with_branch() -> None:
    responses.post(PAPER.base_url + kis.CANCEL_PATH, json={"rt_cd": "0", "output": {}})

    make_client(MemoryTokenStore(valid_token())).cancel_order("0000117057", "00950")

    request = responses.calls[0].request
    assert request.headers["tr_id"] == "VTTC0013U"
    body = json.loads(request.body or b"{}")
    assert (body["ORGN_ODNO"], body["KRX_FWDG_ORD_ORGNO"]) == ("0000117057", "00950")
    assert (body["RVSE_CNCL_DVSN_CD"], body["QTY_ALL_ORD_YN"], body["ORD_QTY"]) == ("02", "Y", "0")


@responses.activate
def test_fill_reads_cancelled_quantity_and_branch() -> None:
    responses.get(
        PAPER.base_url + DAILY_FILLS_PATH,
        json={
            "rt_cd": "0",
            "output1": [
                {
                    "odno": "0000117057",
                    "ord_qty": "3",
                    "tot_ccld_qty": "1",
                    "rmn_qty": "0",
                    "cnc_cfrm_qty": "2",
                    "ord_gno_brno": "00950",
                }
            ],
        },
    )

    fill = make_client(MemoryTokenStore(valid_token())).get_fill("117057", date(2026, 12, 3))

    assert fill is not None
    assert (fill.cancelled_quantity, fill.branch_no) == (2, "00950")


@responses.activate
def test_live_fill_counts_a_cancel_reported_on_its_own_row() -> None:
    responses.get(
        kis.LIVE.base_url + DAILY_FILLS_PATH,
        json={
            "rt_cd": "0",
            "output1": [
                {"odno": "0013996500", "orgn_odno": "0013995100", "ord_qty": "1"},
                {
                    "odno": "0013995100",
                    "orgn_odno": "",
                    "ord_qty": "1",
                    "tot_ccld_qty": "0",
                    "rmn_qty": "0",
                    "rjct_qty": "0",
                    "cncl_cfrm_qty": "0",
                    "ord_gno_brno": "91251",
                },
            ],
        },
    )
    client = KisClient(
        ACCOUNT, MemoryTokenStore(valid_token()), environment=kis.LIVE, now=lambda: NOW
    )

    fill = client.get_fill("0013995100", date(2026, 12, 7))

    assert fill is not None
    assert (fill.filled_quantity, fill.remaining_quantity, fill.cancelled_quantity) == (0, 0, 1)
    assert fill.branch_no == "91251"


@responses.activate
def test_find_orders_lists_original_orders_of_one_stock_and_side() -> None:
    responses.get(
        PAPER.base_url + DAILY_FILLS_PATH,
        json={
            "rt_cd": "0",
            "output1": [
                {"odno": "0000117057", "orgn_odno": "", "ord_qty": "2"},
                {"odno": "0000117058", "orgn_odno": "0000117057", "ord_qty": "2"},
            ],
        },
    )

    found = make_client(MemoryTokenStore(valid_token())).find_orders(
        date(2026, 12, 3), "069500", buy=True
    )

    assert found == [("0000117057", 2)]
    url = responses.calls[0].request.url or ""
    assert "PDNO=069500" in url and "SLL_BUY_DVSN_CD=02" in url and "ODNO=&" in url


@responses.activate
def test_find_orders_reads_every_page() -> None:
    responses.get(
        PAPER.base_url + DAILY_FILLS_PATH,
        json={
            "rt_cd": "0",
            "output1": [{"odno": "0000000001", "orgn_odno": "", "ord_qty": "1"}],
            "ctx_area_fk100": "FK",
            "ctx_area_nk100": "NK",
        },
        headers={"tr_cont": "M"},
    )
    responses.get(
        PAPER.base_url + DAILY_FILLS_PATH,
        json={"rt_cd": "0", "output1": [{"odno": "0000000002", "orgn_odno": "", "ord_qty": "2"}]},
        headers={"tr_cont": "D"},
    )

    found = make_client(MemoryTokenStore(valid_token())).find_orders(
        date(2026, 12, 3), "069500", buy=True
    )

    assert found == [("0000000001", 1), ("0000000002", 2)]
    assert "CTX_AREA_NK100=NK" in str(responses.calls[1].request.url)


@responses.activate
def test_token_reply_without_expiry_is_broker_error() -> None:
    responses.post(PAPER.base_url + TOKEN_PATH, json={"access_token": "issued"})

    with pytest.raises(BrokerError, match="만료 시각"):
        make_client(MemoryTokenStore()).get_price("069500")


@responses.activate
def test_daily_closes_split_long_periods_and_read_closing_prices() -> None:
    responses.get(
        PAPER.base_url + DAILY_PRICE_PATH,
        json={
            "rt_cd": "0",
            "output2": [
                {"stck_bsop_date": "20260302", "stck_clpr": "10100"},
                {"stck_bsop_date": "20260227", "stck_clpr": "10000"},
                {"stck_bsop_date": "", "stck_clpr": ""},
            ],
        },
    )
    responses.get(
        PAPER.base_url + DAILY_PRICE_PATH,
        json={"rt_cd": "0", "output2": [{"stck_bsop_date": "20260720", "stck_clpr": "12000"}]},
    )

    closes = make_client(MemoryTokenStore(valid_token())).get_daily_closes(
        "360750", date(2026, 2, 27), date(2026, 7, 20)
    )

    assert closes == [
        (date(2026, 2, 27), 10000),
        (date(2026, 3, 2), 10100),
        (date(2026, 7, 20), 12000),
    ]
    queries = [parse_qs(urlsplit(call.request.url or "").query) for call in responses.calls]
    windows = [(query["FID_INPUT_DATE_1"][0], query["FID_INPUT_DATE_2"][0]) for query in queries]
    assert windows == [("20260227", "20260707"), ("20260708", "20260720")]


def master_line(code: str, name: str) -> bytes:
    return (
        code.ljust(9).encode()
        + b"KR7069500007"
        + name.encode("cp949")
        + b"0" * kis.MASTER_TAIL_BYTES
    )


@responses.activate
def test_stock_names_come_from_the_kis_master_file() -> None:
    lines = [master_line("069500", "KODEX 200"), master_line("360750", "TIGER 미국S&P500")]
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr("kospi_code.mst", b"\r\n".join(lines))
    responses.get(kis.STOCK_MASTER_URL, body=archive.getvalue())

    names = make_client(MemoryTokenStore(valid_token())).stock_names()

    assert names == {"069500": "KODEX 200", "360750": "TIGER 미국S&P500"}


@responses.activate
def test_unreachable_master_file_is_a_broker_error() -> None:
    responses.get(kis.STOCK_MASTER_URL, status=503)

    with pytest.raises(BrokerError, match="종목정보파일"):
        make_client(MemoryTokenStore(valid_token())).stock_names()


@responses.activate
def test_query_only_client_never_sends_orders_or_cancels() -> None:
    client = KisClient(
        ACCOUNT, MemoryTokenStore(valid_token()), environment=kis.LIVE, orders_enabled=False
    )

    for send in (
        lambda: client.buy_market("069500", 1),
        lambda: client.sell_market("069500", 1),
        lambda: client.cancel_order("0000117057", "00950"),
    ):
        with pytest.raises(OrderRejectedError, match="실전 주문이 꺼져 있습니다"):
            send()
    assert len(responses.calls) == 0


@responses.activate
def test_live_client_uses_the_live_server_and_tr_ids() -> None:
    responses.post(
        kis.LIVE.base_url + ORDER_PATH, json={"rt_cd": "0", "output": {"ODNO": "0000300"}}
    )
    client = KisClient(
        ACCOUNT, MemoryTokenStore(valid_token()), environment=kis.LIVE, now=lambda: NOW
    )

    client.buy_market("069500", 1)

    assert responses.calls[0].request.headers["tr_id"] == "TTTC0012U"


def asset_rows(rp_value: str) -> list[dict[str, str]]:
    rows = [{"evlu_amt": "0"} for _ in range(20)]
    rows[kis.RP_ROW] = {"evlu_amt": rp_value}
    return rows


@responses.activate
def test_live_balance_reads_rp_from_the_account_asset_status() -> None:
    responses.get(
        kis.LIVE.base_url + BALANCE_PATH,
        json={"rt_cd": "0", "output1": [], "output2": [{"prvs_rcdl_excc_amt": "0"}]},
    )
    responses.get(
        kis.LIVE.base_url + kis.ASSET_PATH,
        json={"rt_cd": "0", "output1": asset_rows("6325724"), "output2": {}},
    )
    client = KisClient(
        ACCOUNT, MemoryTokenStore(valid_token()), environment=kis.LIVE, now=lambda: NOW
    )

    assert client.get_balance().rp_value == 6_325_724
    assert responses.calls[1].request.headers["tr_id"] == "CTRP6548R"


@responses.activate
def test_paper_balance_has_no_rp() -> None:
    responses.get(
        PAPER.base_url + BALANCE_PATH,
        json={"rt_cd": "0", "output1": [], "output2": [{"prvs_rcdl_excc_amt": "0"}]},
    )

    assert make_client(MemoryTokenStore(valid_token())).get_balance().rp_value == 0
    assert len(responses.calls) == 1


@responses.activate
def test_max_buy_quantity_asks_at_market_price_for_the_stock() -> None:
    responses.get(
        PAPER.base_url + ORDERABLE_PATH,
        json={"rt_cd": "0", "output": {"nrcvb_buy_qty": "29", "max_buy_qty": "40"}},
    )

    assert make_client(MemoryTokenStore(valid_token())).get_max_buy_quantity("453850") == 29
    query = str(responses.calls[0].request.url)
    assert "PDNO=453850" in query and "ORD_DVSN=01" in query
