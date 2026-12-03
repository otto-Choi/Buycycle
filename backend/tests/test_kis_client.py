import json
from datetime import date, datetime, timedelta

import pytest
import requests
import responses

from buycycle.core.broker.kis import (
    BALANCE_PATH,
    CANCEL_PATH,
    DAILY_FILLS_PATH,
    KST,
    ORDER_PATH,
    ORDERABLE_PATH,
    PAPER_BASE_URL,
    PRICE_PATH,
    TOKEN_PATH,
    KisAccount,
    KisPaperClient,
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


def make_client(store: MemoryTokenStore) -> KisPaperClient:
    return KisPaperClient(ACCOUNT, store, now=lambda: NOW)


def add_token(token: str = "issued") -> None:
    responses.post(
        PAPER_BASE_URL + TOKEN_PATH,
        json={"access_token": token, "access_token_token_expired": "2026-12-04 10:00:00"},
    )


def add_price(price: str = "35000", halted: str = "N") -> None:
    responses.get(
        PAPER_BASE_URL + PRICE_PATH,
        json={
            "rt_cd": "0",
            "msg_cd": "MCA00000",
            "output": {"stck_prpr": price, "temp_stop_yn": halted},
        },
    )


def valid_token() -> CachedToken:
    return CachedToken("cached", NOW + timedelta(hours=5))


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
        PAPER_BASE_URL + PRICE_PATH,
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
    responses.get(PAPER_BASE_URL + PRICE_PATH, body=requests.ConnectionError("down"))

    with pytest.raises(BrokerError):
        make_client(MemoryTokenStore(valid_token())).get_price("069500")


@responses.activate
def test_buy_market_sends_paper_market_order() -> None:
    responses.post(
        PAPER_BASE_URL + ORDER_PATH,
        json={
            "rt_cd": "0",
            "msg_cd": "APBK0013",
            "output": {"ODNO": "0000117057", "KRX_FWDG_ORD_ORGNO": "00950"},
        },
    )

    ack = make_client(MemoryTokenStore(valid_token())).buy_market("069500", 2)

    assert (ack.order_no, ack.org_no) == ("0000117057", "00950")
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
        PAPER_BASE_URL + ORDER_PATH,
        json={"rt_cd": "1", "msg_cd": "APBK0919", "msg1": "주문가능금액을 초과 했습니다"},
    )

    with pytest.raises(OrderRejectedError, match="주문가능금액"):
        make_client(MemoryTokenStore(valid_token())).buy_market("069500", 2)


@responses.activate
def test_buy_market_timeout_is_unknown_status() -> None:
    responses.post(PAPER_BASE_URL + ORDER_PATH, body=requests.Timeout("slow"))

    with pytest.raises(OrderStatusUnknownError):
        make_client(MemoryTokenStore(valid_token())).buy_market("069500", 2)


@responses.activate
def test_get_fill_matches_order_number() -> None:
    responses.get(
        PAPER_BASE_URL + DAILY_FILLS_PATH,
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
    responses.get(PAPER_BASE_URL + DAILY_FILLS_PATH, json={"rt_cd": "0", "output1": []})

    assert make_client(MemoryTokenStore(valid_token())).get_fill("1", date(2026, 12, 3)) is None


@responses.activate
def test_get_fill_counts_confirmed_cancel_rows() -> None:
    responses.get(
        PAPER_BASE_URL + DAILY_FILLS_PATH,
        json={
            "rt_cd": "0",
            "output1": [
                {"odno": "0000000009", "orgn_odno": "0000000007", "cnc_cfrm_qty": "3"},
                {"odno": "0000000007", "ord_qty": "5", "tot_ccld_qty": "2", "rmn_qty": "0"},
            ],
        },
    )

    fill = make_client(MemoryTokenStore(valid_token())).get_fill("7", date(2026, 12, 3))

    assert fill is not None
    assert (fill.filled_quantity, fill.canceled_quantity, fill.is_closed) == (2, 3, True)


@responses.activate
def test_list_buy_orders_follows_pages_and_skips_cancel_rows() -> None:
    responses.get(
        PAPER_BASE_URL + DAILY_FILLS_PATH,
        headers={"tr_cont": "M"},
        json={
            "rt_cd": "0",
            "ctx_area_fk100": "FK",
            "ctx_area_nk100": "NK",
            "output1": [{"odno": "1", "pdno": "069500", "ord_qty": "2"}],
        },
    )
    responses.get(
        PAPER_BASE_URL + DAILY_FILLS_PATH,
        headers={"tr_cont": "D"},
        json={
            "rt_cd": "0",
            "output1": [
                {"odno": "2", "pdno": "360750", "ord_qty": "1"},
                {"odno": "3", "orgn_odno": "1", "cnc_cfrm_qty": "2"},
            ],
        },
    )

    orders = make_client(MemoryTokenStore(valid_token())).list_buy_orders(date(2026, 12, 3))

    assert [(order.order_no, order.stock_code) for order in orders] == [
        ("1", "069500"),
        ("2", "360750"),
    ]
    second = responses.calls[1].request
    assert second.headers["tr_cont"] == "N"
    assert "CTX_AREA_NK100=NK" in (second.url or "")


@responses.activate
def test_cancel_order_sends_full_cancel() -> None:
    responses.post(PAPER_BASE_URL + CANCEL_PATH, json={"rt_cd": "0", "output": {}})

    make_client(MemoryTokenStore(valid_token())).cancel_order("0000117057", "00950")

    request = responses.calls[0].request
    assert request.headers["tr_id"] == "VTTC0013U"
    body = json.loads(request.body or b"")
    assert (body["ORGN_ODNO"], body["KRX_FWDG_ORD_ORGNO"]) == ("0000117057", "00950")
    assert (body["RVSE_CNCL_DVSN_CD"], body["QTY_ALL_ORD_YN"]) == ("02", "Y")


@responses.activate
def test_get_holdings_skips_empty_rows() -> None:
    responses.get(
        PAPER_BASE_URL + BALANCE_PATH,
        json={
            "rt_cd": "0",
            "output1": [
                {"pdno": "069500", "hldg_qty": "3", "prpr": "35000", "evlu_amt": "105000"},
                {"pdno": "360750", "hldg_qty": "0", "prpr": "20000", "evlu_amt": "0"},
            ],
            "output2": [{"dnca_tot_amt": "1000000"}],
        },
    )

    holdings = make_client(MemoryTokenStore(valid_token())).get_holdings()

    assert [(h.stock_code, h.quantity, h.price, h.value) for h in holdings] == [
        ("069500", 3, 35_000, 105_000)
    ]
    assert responses.calls[0].request.headers["tr_id"] == "VTTC8434R"


@responses.activate
def test_get_orderable_cash() -> None:
    responses.get(
        PAPER_BASE_URL + ORDERABLE_PATH,
        json={"rt_cd": "0", "output": {"ord_psbl_cash": "1500000"}},
    )

    cash = make_client(MemoryTokenStore(valid_token())).get_orderable_cash("069500", 35_000)

    assert cash == 1_500_000
    assert "ORD_UNPR=35000" in (responses.calls[0].request.url or "")


@responses.activate
def test_sell_market_sends_paper_sell_order() -> None:
    responses.post(
        PAPER_BASE_URL + ORDER_PATH,
        json={"rt_cd": "0", "output": {"ODNO": "0000000077", "KRX_FWDG_ORD_ORGNO": "00950"}},
    )

    ack = make_client(MemoryTokenStore(valid_token())).sell_market("069500", 3)

    assert ack.order_no == "0000000077"
    request = responses.calls[0].request
    assert request.headers["tr_id"] == "VTTC0011U"
    body = json.loads(request.body or b"")
    assert (body["SLL_TYPE"], body["ORD_DVSN"], body["ORD_QTY"]) == ("01", "01", "3")
