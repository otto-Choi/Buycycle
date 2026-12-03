from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import requests

from buycycle.core.broker.models import (
    BrokerError,
    CachedToken,
    Holding,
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

PRICE_PATH = "/uapi/domestic-stock/v1/quotations/inquire-price"
ORDER_PATH = "/uapi/domestic-stock/v1/trading/order-cash"
DAILY_FILLS_PATH = "/uapi/domestic-stock/v1/trading/inquire-daily-ccld"
TOKEN_PATH = "/oauth2/tokenP"
CANCEL_PATH = "/uapi/domestic-stock/v1/trading/order-rvsecncl"
BALANCE_PATH = "/uapi/domestic-stock/v1/trading/inquire-balance"
ORDERABLE_PATH = "/uapi/domestic-stock/v1/trading/inquire-psbl-order"

PRICE_TR_ID = "FHKST01010100"
PAPER_BUY_TR_ID = "VTTC0012U"
PAPER_SELL_TR_ID = "VTTC0011U"
NORMAL_SELL = "01"
PAPER_DAILY_FILLS_TR_ID = "VTTC0081R"
PAPER_CANCEL_TR_ID = "VTTC0013U"
PAPER_BALANCE_TR_ID = "VTTC8434R"
PAPER_ORDERABLE_TR_ID = "VTTC8908R"
MARKET_ORDER = "01"
LIMIT_ORDER = "00"
CANCEL_CODE = "02"
BUY_CODE = "02"
# 응답 헤더 tr_cont가 F 또는 M이면 다음 페이지가 있다.
MORE_PAGES = frozenset({"F", "M"})
MAX_PAGES = 10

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
    ) -> None:
        self._account = account
        self._token_store = token_store
        self._session = session or requests.Session()
        self._base_url = base_url
        self._now = now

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
        return self._market_order(PAPER_BUY_TR_ID, stock_code, quantity, "")

    def sell_market(self, stock_code: str, quantity: int) -> OrderAck:
        return self._market_order(PAPER_SELL_TR_ID, stock_code, quantity, NORMAL_SELL)

    def _market_order(self, tr_id: str, stock_code: str, quantity: int, sell_type: str) -> OrderAck:
        payload = {
            "CANO": self._account.account_no,
            "ACNT_PRDT_CD": self._account.account_product_code,
            "PDNO": stock_code,
            "ORD_DVSN": MARKET_ORDER,
            "ORD_QTY": str(quantity),
            "ORD_UNPR": "0",
            "EXCG_ID_DVSN_CD": "KRX",
            "SLL_TYPE": sell_type,
            "CNDT_PRIC": "",
        }
        try:
            body = self._call("POST", ORDER_PATH, tr_id, json=payload)
        except _KisTransportError as error:
            raise OrderStatusUnknownError(f"주문 응답을 받지 못했습니다: {error}") from error
        except _KisError as error:
            raise OrderRejectedError(str(error)) from error
        output: JsonObject = body.get("output") or {}
        order_no = str(output.get("ODNO", ""))
        if not order_no:
            raise OrderStatusUnknownError("주문번호가 없는 응답을 받았습니다")
        return OrderAck(order_no=order_no, org_no=str(output.get("KRX_FWDG_ORD_ORGNO", "")))

    def get_fill(self, order_no: str, order_date: date) -> OrderFill | None:
        rows = self._daily_rows(order_date, order_no)
        canceled = sum(
            _to_int(row.get("cnc_cfrm_qty"))
            for row in rows
            if _same_order_no(str(row.get("orgn_odno", "")), order_no)
        )
        for row in rows:
            if _same_order_no(str(row.get("odno", "")), order_no):
                fill = _fill_from_row(row)
                return OrderFill(
                    order_no=order_no,
                    ordered_quantity=fill.ordered_quantity,
                    filled_quantity=fill.filled_quantity,
                    filled_amount=fill.filled_amount,
                    remaining_quantity=fill.remaining_quantity,
                    rejected_quantity=fill.rejected_quantity,
                    canceled_quantity=max(fill.canceled_quantity, canceled),
                    stock_code=fill.stock_code,
                    org_no=fill.org_no,
                )
        return None

    def list_buy_orders(self, order_date: date) -> list[OrderFill]:
        return [
            _fill_from_row(row)
            for row in self._daily_rows(order_date, "")
            if not str(row.get("orgn_odno", "")).strip("0 ")
        ]

    def cancel_order(self, order_no: str, org_no: str) -> None:
        payload = {
            "CANO": self._account.account_no,
            "ACNT_PRDT_CD": self._account.account_product_code,
            "KRX_FWDG_ORD_ORGNO": org_no,
            "ORGN_ODNO": order_no,
            "ORD_DVSN": LIMIT_ORDER,
            "RVSE_CNCL_DVSN_CD": CANCEL_CODE,
            "ORD_QTY": "0",
            "ORD_UNPR": "0",
            "QTY_ALL_ORD_YN": "Y",
            "EXCG_ID_DVSN_CD": "KRX",
        }
        self._call("POST", CANCEL_PATH, PAPER_CANCEL_TR_ID, json=payload)

    def get_holdings(self) -> list[Holding]:
        rows = self._pages(
            BALANCE_PATH,
            PAPER_BALANCE_TR_ID,
            {
                "CANO": self._account.account_no,
                "ACNT_PRDT_CD": self._account.account_product_code,
                "AFHR_FLPR_YN": "N",
                "OFL_YN": "",
                "INQR_DVSN": "02",
                "UNPR_DVSN": "01",
                "FUND_STTL_ICLD_YN": "N",
                "FNCG_AMT_AUTO_RDPT_YN": "N",
                "PRCS_DVSN": "00",
            },
        )
        holdings = []
        for row in rows:
            quantity = _to_int(row.get("hldg_qty"))
            if quantity <= 0:
                continue
            holdings.append(
                Holding(
                    stock_code=str(row.get("pdno", "")),
                    quantity=quantity,
                    price=_to_int(row.get("prpr")),
                    value=_to_int(row.get("evlu_amt")),
                    orderable_quantity=_to_int(row.get("ord_psbl_qty")),
                )
            )
        return holdings

    def get_orderable_cash(self, stock_code: str, price: int) -> int:
        body = self._call(
            "GET",
            ORDERABLE_PATH,
            PAPER_ORDERABLE_TR_ID,
            params={
                "CANO": self._account.account_no,
                "ACNT_PRDT_CD": self._account.account_product_code,
                "PDNO": stock_code,
                "ORD_UNPR": str(price),
                "ORD_DVSN": LIMIT_ORDER,
                "CMA_EVLU_AMT_ICLD_YN": "N",
                "OVRS_ICLD_YN": "N",
            },
        )
        output: JsonObject = body.get("output") or {}
        return _to_int(output.get("ord_psbl_cash"))

    def _daily_rows(self, order_date: date, order_no: str) -> list[JsonObject]:
        day = order_date.strftime("%Y%m%d")
        return self._pages(
            DAILY_FILLS_PATH,
            PAPER_DAILY_FILLS_TR_ID,
            {
                "CANO": self._account.account_no,
                "ACNT_PRDT_CD": self._account.account_product_code,
                "INQR_STRT_DT": day,
                "INQR_END_DT": day,
                "SLL_BUY_DVSN_CD": BUY_CODE,
                "PDNO": "",
                "CCLD_DVSN": "00",
                "INQR_DVSN": "00",
                "INQR_DVSN_3": "00",
                "ORD_GNO_BRNO": "",
                "ODNO": order_no,
                "INQR_DVSN_1": "",
                "EXCG_ID_DVSN_CD": "KRX",
            },
        )

    def _pages(self, path: str, tr_id: str, params: Mapping[str, str]) -> list[JsonObject]:
        rows: list[JsonObject] = []
        fk = nk = ""
        continuation = ""
        for _ in range(MAX_PAGES):
            page_params = {**params, "CTX_AREA_FK100": fk, "CTX_AREA_NK100": nk}
            body, next_flag = self._call_with_flag(
                "GET", path, tr_id, params=page_params, continuation=continuation
            )
            rows.extend(body.get("output1") or [])
            if next_flag not in MORE_PAGES:
                break
            fk = str(body.get("ctx_area_fk100", ""))
            nk = str(body.get("ctx_area_nk100", ""))
            continuation = "N"
        return rows

    def _call(
        self,
        method: str,
        path: str,
        tr_id: str,
        params: Mapping[str, str] | None = None,
        json: Mapping[str, str] | None = None,
    ) -> JsonObject:
        body, _ = self._call_with_flag(method, path, tr_id, params=params, json=json)
        return body

    def _call_with_flag(
        self,
        method: str,
        path: str,
        tr_id: str,
        params: Mapping[str, str] | None = None,
        json: Mapping[str, str] | None = None,
        continuation: str = "",
    ) -> tuple[JsonObject, str]:
        try:
            token = self._valid_token()
            try:
                return self._request(method, path, tr_id, token, params, json, continuation)
            except _KisAuthError:
                token = self._issue_token()
                return self._request(method, path, tr_id, token, params, json, continuation)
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
        continuation: str,
    ) -> tuple[JsonObject, str]:
        headers = {
            "content-type": "application/json; charset=utf-8",
            "authorization": f"Bearer {token}",
            "appkey": self._account.app_key,
            "appsecret": self._account.app_secret,
            "tr_id": tr_id,
            "custtype": "P",
            "tr_cont": continuation,
        }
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
        if msg_cd in AUTH_ERROR_CODES:
            raise _KisAuthError(msg_cd)
        if response.status_code != 200 or body.get("rt_cd") != "0":
            raise _KisError(f"[{msg_cd}] {body.get('msg1', response.text)}".strip())
        return body, str(response.headers.get("tr_cont", ""))

    def _valid_token(self) -> str:
        cached = self._token_store.load(PAPER_MODE)
        if cached is not None and cached.expires_at - TOKEN_REFRESH_MARGIN > self._now():
            return cached.access_token
        return self._issue_token()

    def _issue_token(self) -> str:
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


def _fill_from_row(row: JsonObject) -> OrderFill:
    return OrderFill(
        order_no=str(row.get("odno", "")),
        ordered_quantity=_to_int(row.get("ord_qty")),
        filled_quantity=_to_int(row.get("tot_ccld_qty")),
        filled_amount=_to_int(row.get("tot_ccld_amt")),
        remaining_quantity=_to_int(row.get("rmn_qty")),
        rejected_quantity=_to_int(row.get("rjct_qty")),
        canceled_quantity=_to_int(row.get("cnc_cfrm_qty")),
        stock_code=str(row.get("pdno", "")),
        org_no=str(row.get("ord_gno_brno", "")),
    )


def _same_order_no(left: str, right: str) -> bool:
    return left.lstrip("0") == right.lstrip("0")
