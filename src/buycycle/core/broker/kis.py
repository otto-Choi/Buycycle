import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import requests

from buycycle.core.broker.models import (
    BrokerError,
    CachedToken,
    OrderAck,
    OrderFill,
    OrderRejectedError,
    OrderStatusUnknownError,
    PriceUnavailableError,
    TokenStore,
)

PAPER_BASE_URL = "https://openapivts.koreainvestment.com:29443"
PAPER_MODE = "paper"
KST = ZoneInfo("Asia/Seoul")
TOKEN_REFRESH_MARGIN = timedelta(hours=1)
REQUEST_TIMEOUT_SECONDS = 10
# KIS 게이트웨이 오류코드: EGW00121 유효하지 않은 토큰, EGW00123 만료된 토큰
AUTH_ERROR_CODES = frozenset({"EGW00121", "EGW00123"})
# EGW00201 초당 거래건수 초과: 게이트웨이가 처리 전에 거절하므로 주문도 다시 보내도 된다.
RATE_LIMIT_CODE = "EGW00201"
RATE_LIMIT_ATTEMPTS = 5
# 모의투자는 초당 호출 한도가 낮아 호출 사이를 1초 띄운다.
MIN_REQUEST_INTERVAL_SECONDS = 1.0

PRICE_PATH = "/uapi/domestic-stock/v1/quotations/inquire-price"
ORDER_PATH = "/uapi/domestic-stock/v1/trading/order-cash"
DAILY_FILLS_PATH = "/uapi/domestic-stock/v1/trading/inquire-daily-ccld"
TOKEN_PATH = "/oauth2/tokenP"

PRICE_TR_ID = "FHKST01010100"
PAPER_BUY_TR_ID = "VTTC0012U"
PAPER_DAILY_FILLS_TR_ID = "VTTC0081R"
MARKET_ORDER = "01"

# KIS 응답 본문은 문자열 필드를 담은 JSON 객체라 구조를 타입으로 고정할 수 없다.
JsonObject = dict[str, Any]


@dataclass(frozen=True)
class KisAccount:
    app_key: str
    app_secret: str
    account_no: str
    account_product_code: str


def _now_kst() -> datetime:
    return datetime.now(KST)


class KisPaperClient:
    def __init__(
        self,
        account: KisAccount,
        token_store: TokenStore,
        session: requests.Session | None = None,
        base_url: str = PAPER_BASE_URL,
        now: Callable[[], datetime] = _now_kst,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._account = account
        self._token_store = token_store
        self._session = session or requests.Session()
        self._base_url = base_url
        self._now = now
        self._sleep = sleep
        self._clock = clock
        self._last_request_at: float | None = None

    def get_price(self, stock_code: str) -> int:
        body = self._call(
            "GET",
            PRICE_PATH,
            PRICE_TR_ID,
            params={"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": stock_code},
        )
        output: JsonObject = body.get("output") or {}
        if output.get("temp_stop_yn") == "Y":
            raise PriceUnavailableError(f"{stock_code}: 거래정지 종목입니다")
        price = _to_int(output.get("stck_prpr"))
        if price <= 0:
            raise PriceUnavailableError(f"{stock_code}: 현재가를 받지 못했습니다")
        return price

    def buy_market(self, stock_code: str, quantity: int) -> OrderAck:
        payload = {
            "CANO": self._account.account_no,
            "ACNT_PRDT_CD": self._account.account_product_code,
            "PDNO": stock_code,
            "ORD_DVSN": MARKET_ORDER,
            "ORD_QTY": str(quantity),
            "ORD_UNPR": "0",
            "EXCG_ID_DVSN_CD": "KRX",
            "SLL_TYPE": "",
            "CNDT_PRIC": "",
        }
        try:
            body = self._call("POST", ORDER_PATH, PAPER_BUY_TR_ID, json=payload)
        except _KisTransportError as error:
            raise OrderStatusUnknownError(f"주문 응답을 받지 못했습니다: {error}") from error
        except _KisError as error:
            raise OrderRejectedError(str(error)) from error
        order_no = str((body.get("output") or {}).get("ODNO", ""))
        if not order_no:
            raise OrderStatusUnknownError("주문번호가 없는 응답을 받았습니다")
        return OrderAck(order_no=order_no)

    def get_fill(self, order_no: str, order_date: date) -> OrderFill | None:
        day = order_date.strftime("%Y%m%d")
        body = self._call(
            "GET",
            DAILY_FILLS_PATH,
            PAPER_DAILY_FILLS_TR_ID,
            params={
                "CANO": self._account.account_no,
                "ACNT_PRDT_CD": self._account.account_product_code,
                "INQR_STRT_DT": day,
                "INQR_END_DT": day,
                "SLL_BUY_DVSN_CD": "02",
                "PDNO": "",
                "CCLD_DVSN": "00",
                "INQR_DVSN": "00",
                "INQR_DVSN_3": "00",
                "ORD_GNO_BRNO": "",
                "ODNO": order_no,
                "INQR_DVSN_1": "",
                "CTX_AREA_FK100": "",
                "CTX_AREA_NK100": "",
                "EXCG_ID_DVSN_CD": "KRX",
            },
        )
        rows: list[JsonObject] = body.get("output1") or []
        for row in rows:
            if _same_order_no(str(row.get("odno", "")), order_no):
                return OrderFill(
                    order_no=order_no,
                    ordered_quantity=_to_int(row.get("ord_qty")),
                    filled_quantity=_to_int(row.get("tot_ccld_qty")),
                    filled_amount=_to_int(row.get("tot_ccld_amt")),
                    remaining_quantity=_to_int(row.get("rmn_qty")),
                    rejected_quantity=_to_int(row.get("rjct_qty")),
                )
        return None

    def _call(
        self,
        method: str,
        path: str,
        tr_id: str,
        params: Mapping[str, str] | None = None,
        json: Mapping[str, str] | None = None,
    ) -> JsonObject:
        try:
            token = self._valid_token()
            try:
                return self._request(method, path, tr_id, token, params, json)
            except _KisAuthError:
                token = self._issue_token()
                return self._request(method, path, tr_id, token, params, json)
        except requests.RequestException as error:
            raise _KisTransportError(str(error)) from error

    def _request(
        self,
        method: str,
        path: str,
        tr_id: str,
        token: str,
        params: Mapping[str, str] | None,
        json: Mapping[str, str] | None,
    ) -> JsonObject:
        headers = {
            "content-type": "application/json; charset=utf-8",
            "authorization": f"Bearer {token}",
            "appkey": self._account.app_key,
            "appsecret": self._account.app_secret,
            "tr_id": tr_id,
            "custtype": "P",
        }
        for _ in range(RATE_LIMIT_ATTEMPTS):
            self._wait_for_slot()
            response = self._session.request(
                method,
                self._base_url + path,
                headers=headers,
                params=params,
                json=json,
                timeout=REQUEST_TIMEOUT_SECONDS,
            )
            body = _json_body(response)
            msg_cd = str(body.get("msg_cd", ""))
            if msg_cd != RATE_LIMIT_CODE:
                break
        if msg_cd in AUTH_ERROR_CODES:
            raise _KisAuthError(msg_cd)
        if response.status_code != 200 or body.get("rt_cd") != "0":
            raise _KisError(f"[{msg_cd}] {body.get('msg1', response.text)}".strip())
        return body

    def _valid_token(self) -> str:
        cached = self._token_store.load(PAPER_MODE)
        if cached is not None and cached.expires_at - TOKEN_REFRESH_MARGIN > self._now():
            return cached.access_token
        return self._issue_token()

    def _wait_for_slot(self) -> None:
        if self._last_request_at is not None:
            remaining = self._last_request_at + MIN_REQUEST_INTERVAL_SECONDS - self._clock()
            if remaining > 0:
                self._sleep(remaining)
        self._last_request_at = self._clock()

    def _issue_token(self) -> str:
        self._wait_for_slot()
        response = self._session.post(
            self._base_url + TOKEN_PATH,
            json={
                "grant_type": "client_credentials",
                "appkey": self._account.app_key,
                "appsecret": self._account.app_secret,
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        body = _json_body(response)
        access_token = body.get("access_token")
        if response.status_code != 200 or not access_token:
            detail = body.get("error_description", response.text)
            raise BrokerError(f"접근 토큰 발급 실패: {detail}")
        # 만료 시각은 "YYYY-MM-DD HH:MM:SS" 형식의 한국 시간이다.
        expires_at = datetime.strptime(
            str(body["access_token_token_expired"]), "%Y-%m-%d %H:%M:%S"
        ).replace(tzinfo=KST)
        self._token_store.save(PAPER_MODE, CachedToken(str(access_token), expires_at))
        return str(access_token)


class _KisError(BrokerError):
    pass


class _KisAuthError(_KisError):
    pass


class _KisTransportError(BrokerError):
    pass


def _json_body(response: requests.Response) -> JsonObject:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _to_int(value: object) -> int:
    try:
        return int(float(str(value)))
    except ValueError:
        return 0


def _same_order_no(left: str, right: str) -> bool:
    return left.lstrip("0") == right.lstrip("0")
