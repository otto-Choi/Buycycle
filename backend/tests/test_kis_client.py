import json
from datetime import date, datetime, timedelta

import pytest
import requests
import responses

from buycycle.core.broker.kis import (
    DAILY_FILLS_PATH,
    KST,
    ORDER_PATH,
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
def test_buy_limit_sends_paper_limit_order() -> None:
    responses.post(
        PAPER_BASE_URL + ORDER_PATH,
        json={"rt_cd": "0", "msg_cd": "APBK0013", "output": {"ODNO": "0000117057"}},
    )

    ack = make_client(MemoryTokenStore(valid_token())).buy_limit("069500", 2, 35_000)

    assert ack.order_no == "0000117057"
    request = responses.calls[0].request
    assert request.headers["tr_id"] == "VTTC0012U"
    assert request.body is not None
    body = json.loads(request.body)
    assert body["ORD_DVSN"] == "00"
    assert (body["PDNO"], body["ORD_QTY"], body["ORD_UNPR"]) == ("069500", "2", "35000")
    assert (body["CANO"], body["ACNT_PRDT_CD"]) == ("12345678", "01")


@responses.activate
def test_buy_limit_rejection() -> None:
    responses.post(
        PAPER_BASE_URL + ORDER_PATH,
        json={"rt_cd": "1", "msg_cd": "APBK0919", "msg1": "주문가능금액을 초과 했습니다"},
    )

    with pytest.raises(OrderRejectedError, match="주문가능금액"):
        make_client(MemoryTokenStore(valid_token())).buy_limit("069500", 2, 35_000)


@responses.activate
def test_buy_limit_timeout_is_unknown_status() -> None:
    responses.post(PAPER_BASE_URL + ORDER_PATH, body=requests.Timeout("slow"))

    with pytest.raises(OrderStatusUnknownError):
        make_client(MemoryTokenStore(valid_token())).buy_limit("069500", 2, 35_000)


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
