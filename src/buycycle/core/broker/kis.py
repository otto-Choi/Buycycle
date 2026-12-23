import io
import time
import zipfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import requests

from buycycle.core.broker.models import (
    LIVE_ORDERS_OFF_TEXT,
    Balance,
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

KST = ZoneInfo("Asia/Seoul")
TOKEN_REFRESH_MARGIN = timedelta(hours=1)
REQUEST_TIMEOUT_SECONDS = 10
INVALID_TOKEN_CODE = "EGW00121"
EXPIRED_TOKEN_CODE = "EGW00123"
AUTH_ERROR_CODES = frozenset({INVALID_TOKEN_CODE, EXPIRED_TOKEN_CODE})
# EGW00201 초당 거래건수 초과: 게이트웨이가 처리 전에 거절하므로 주문도 다시 보내도 된다.
RATE_LIMIT_CODE = "EGW00201"
# EGW00215 원장의 초당 거래건수 초과: 같은 계좌를 여러 프로세스가 함께 조회할 때 나온다.
# 원장까지 간 요청이라 조회만 다시 보낸다.
LEDGER_RATE_LIMIT_CODE = "EGW00215"
RATE_LIMIT_ATTEMPTS = 5

PRICE_PATH = "/uapi/domestic-stock/v1/quotations/inquire-price"
ORDER_PATH = "/uapi/domestic-stock/v1/trading/order-cash"
DAILY_FILLS_PATH = "/uapi/domestic-stock/v1/trading/inquire-daily-ccld"
BALANCE_PATH = "/uapi/domestic-stock/v1/trading/inquire-balance"
ORDERABLE_PATH = "/uapi/domestic-stock/v1/trading/inquire-psbl-order"
ASSET_PATH = "/uapi/domestic-stock/v1/trading/inquire-account-balance"
# 투자계좌자산현황(HTS 0891 계좌 자산비중)의 output1은 자산 구분별 고정 순서다.
# RP/발행어음은 여덟째 줄이다.
RP_ROW = 7
# KIS 종목정보파일(키 없이 받는다). 종목 기본조회 API는 모의투자를 지원하지 않는다.
STOCK_MASTER_URL = "https://new.real.download.dws.co.kr/common/master/kospi_code.mst.zip"
# kospi_code.mst 한 줄(cp949): 단축코드 9바이트, 표준코드 12바이트, 한글명, 끝 228바이트는 다른 값.
MASTER_NAME_START = 21
MASTER_TAIL_BYTES = 228
CANCEL_PATH = "/uapi/domestic-stock/v1/trading/order-rvsecncl"
DAILY_PRICE_PATH = "/uapi/domestic-stock/v1/quotations/inquire-daily-itemchartprice"
TOKEN_PATH = "/oauth2/tokenP"

PRICE_TR_ID = "FHKST01010100"
DAILY_PRICE_TR_ID = "FHKST03010100"
# 기간별시세는 한 번에 100건까지 준다. 130일 안의 영업일은 100일을 넘지 않는다.
DAILY_PRICE_WINDOW = timedelta(days=130)
CANCEL_CODE = "02"
MARKET_ORDER = "01"
NORMAL_SELL = "01"
ALL_SIDES = "00"
SELL_SIDE = "01"
BUY_SIDE = "02"
TR_CONT_HAS_MORE = frozenset({"F", "M"})
MAX_PAGES = 20

# KIS 응답 본문은 문자열 필드를 담은 JSON 객체라 구조를 타입으로 고정할 수 없다.
JsonObject = dict[str, Any]


@dataclass(frozen=True)
class KisEnvironment:
    mode: str
    base_url: str
    min_request_interval_seconds: float
    buy_tr_id: str
    sell_tr_id: str
    daily_fills_tr_id: str
    balance_tr_id: str
    orderable_tr_id: str
    cancel_tr_id: str
    asset_tr_id: str | None


# 모의투자는 초당 2건, 실전은 초당 20건까지 받는다.
PAPER = KisEnvironment(
    mode="paper",
    base_url="https://openapivts.koreainvestment.com:29443",
    min_request_interval_seconds=1.0,
    buy_tr_id="VTTC0012U",
    sell_tr_id="VTTC0011U",
    daily_fills_tr_id="VTTC0081R",
    balance_tr_id="VTTC8434R",
    orderable_tr_id="VTTC8908R",
    cancel_tr_id="VTTC0013U",
    asset_tr_id=None,
)
LIVE = KisEnvironment(
    mode="live",
    base_url="https://openapi.koreainvestment.com:9443",
    min_request_interval_seconds=0.1,
    buy_tr_id="TTTC0012U",
    sell_tr_id="TTTC0011U",
    daily_fills_tr_id="TTTC0081R",
    balance_tr_id="TTTC8434R",
    orderable_tr_id="TTTC8908R",
    cancel_tr_id="TTTC0013U",
    asset_tr_id="CTRP6548R",
)


@dataclass(frozen=True)
class KisAccount:
    app_key: str
    app_secret: str
    account_no: str
    account_product_code: str


def _now_kst() -> datetime:
    return datetime.now(KST)


def parse_stock_master(data: bytes) -> dict[str, str]:
    names = {}
    for line in data.splitlines():
        code = line[:9].decode("ascii", "replace").strip()
        name = line[MASTER_NAME_START:-MASTER_TAIL_BYTES].decode("cp949", "replace").strip()
        if code and name:
            names[code] = name
    return names


class KisClient:
    def __init__(
        self,
        account: KisAccount,
        token_store: TokenStore,
        session: requests.Session | None = None,
        environment: KisEnvironment = PAPER,
        orders_enabled: bool = True,
        now: Callable[[], datetime] = _now_kst,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._account = account
        self._token_store = token_store
        self._session = session or requests.Session()
        self._env = environment
        self._orders_enabled = orders_enabled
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
        return self._market_order(self._env.buy_tr_id, stock_code, quantity, "")

    def sell_market(self, stock_code: str, quantity: int) -> OrderAck:
        return self._market_order(self._env.sell_tr_id, stock_code, quantity, NORMAL_SELL)

    def get_balance(self) -> Balance:
        pages = self._pages(
            BALANCE_PATH,
            self._env.balance_tr_id,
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
        holdings = tuple(
            Holding(
                stock_code=str(row.get("pdno", "")),
                name=str(row.get("prdt_name", "")),
                quantity=_to_int(row.get("hldg_qty")),
                sellable_quantity=_to_int(row.get("ord_psbl_qty")),
                price=_to_int(row.get("prpr")),
                value=_to_int(row.get("evlu_amt")),
                purchase_amount=_to_int(row.get("pchs_amt")),
            )
            for page in pages
            for row in page.get("output1") or []
            if _to_int(row.get("hldg_qty")) > 0
        )
        summaries: list[JsonObject] = pages[0].get("output2") or [{}]
        summary = summaries[0]
        # prvs_rcdl_excc_amt는 D+2 예수금이다. 당일 매매의 정산이 반영된 현금이라
        # 같은 날 다시 조회해도 이미 판 금액을 현금으로 센다.
        return Balance(
            holdings=holdings,
            cash=_to_int(summary.get("prvs_rcdl_excc_amt")),
            total_value=_to_int(summary.get("tot_evlu_amt")),
            rp_value=self._rp_value(),
        )

    def _rp_value(self) -> int:
        if self._env.asset_tr_id is None:
            return 0
        body = self._call(
            "GET",
            ASSET_PATH,
            self._env.asset_tr_id,
            params={
                "CANO": self._account.account_no,
                "ACNT_PRDT_CD": self._account.account_product_code,
                "INQR_DVSN_1": "",
                "BSPR_BF_DT_APLY_YN": "",
            },
        )
        rows: list[JsonObject] = body.get("output1") or []
        return _to_int(rows[RP_ROW].get("evlu_amt")) if len(rows) > RP_ROW else 0

    def get_orderable_cash(self) -> int:
        return _to_int(self._buyable("").get("ord_psbl_cash"))

    def get_max_buy_quantity(self, stock_code: str) -> int:
        return _to_int(self._buyable(stock_code).get("nrcvb_buy_qty"))

    def _buyable(self, stock_code: str) -> JsonObject:
        # 시장가(01)로 물어야 종목증거금율이 반영된 수량이 온다 (KIS 매수가능조회 v1_국내주식-007)
        body = self._call(
            "GET",
            ORDERABLE_PATH,
            self._env.orderable_tr_id,
            params={
                "CANO": self._account.account_no,
                "ACNT_PRDT_CD": self._account.account_product_code,
                "PDNO": stock_code,
                "ORD_UNPR": "",
                "ORD_DVSN": MARKET_ORDER,
                "CMA_EVLU_AMT_ICLD_YN": "N",
                "OVRS_ICLD_YN": "N",
            },
        )
        output: JsonObject = body.get("output") or {}
        return output

    def _market_order(self, tr_id: str, stock_code: str, quantity: int, sell_type: str) -> OrderAck:
        if not self._orders_enabled:
            raise OrderRejectedError(LIVE_ORDERS_OFF_TEXT)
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
        order_no = str((body.get("output") or {}).get("ODNO", ""))
        if not order_no:
            raise OrderStatusUnknownError("주문번호가 없는 응답을 받았습니다")
        return OrderAck(order_no=order_no)

    def _daily_orders(
        self, order_date: date, *, side: str, stock_code: str, order_no: str
    ) -> list[JsonObject]:
        day = order_date.strftime("%Y%m%d")
        pages = self._pages(
            DAILY_FILLS_PATH,
            self._env.daily_fills_tr_id,
            {
                "CANO": self._account.account_no,
                "ACNT_PRDT_CD": self._account.account_product_code,
                "INQR_STRT_DT": day,
                "INQR_END_DT": day,
                "SLL_BUY_DVSN_CD": side,
                "PDNO": stock_code,
                "CCLD_DVSN": "00",
                "INQR_DVSN": "00",
                "INQR_DVSN_3": "00",
                "ORD_GNO_BRNO": "",
                "ODNO": order_no,
                "INQR_DVSN_1": "",
                "EXCG_ID_DVSN_CD": "KRX",
            },
        )
        return [row for page in pages for row in page.get("output1") or []]

    def get_fill(self, order_no: str, order_date: date) -> OrderFill | None:
        rows = self._daily_orders(order_date, side=ALL_SIDES, stock_code="", order_no=order_no)
        for row in rows:
            if _same_order_no(str(row.get("odno", "")), order_no):
                ordered = _to_int(row.get("ord_qty"))
                filled = _to_int(row.get("tot_ccld_qty"))
                remaining = _to_int(row.get("rmn_qty"))
                rejected = _to_int(row.get("rjct_qty"))
                # 실전은 원주문 줄에 취소 수량을 싣지 않고 취소를 별도 줄(orgn_odno)로 낸다.
                return OrderFill(
                    order_no=order_no,
                    ordered_quantity=ordered,
                    filled_quantity=filled,
                    filled_amount=_to_int(row.get("tot_ccld_amt")),
                    remaining_quantity=remaining,
                    rejected_quantity=rejected,
                    cancelled_quantity=max(0, ordered - filled - remaining - rejected),
                    branch_no=str(row.get("ord_gno_brno", "")),
                )
        return None

    def find_orders(self, order_date: date, stock_code: str, *, buy: bool) -> list[tuple[str, int]]:
        side = BUY_SIDE if buy else SELL_SIDE
        rows = self._daily_orders(order_date, side=side, stock_code=stock_code, order_no="")
        return [
            (str(row.get("odno", "")), _to_int(row.get("ord_qty")))
            for row in rows
            if row.get("odno") and not str(row.get("orgn_odno") or "").strip()
        ]

    def cancel_order(self, order_no: str, branch_no: str) -> None:
        if not self._orders_enabled:
            raise OrderRejectedError(LIVE_ORDERS_OFF_TEXT)
        payload = {
            "CANO": self._account.account_no,
            "ACNT_PRDT_CD": self._account.account_product_code,
            "KRX_FWDG_ORD_ORGNO": branch_no,
            "ORGN_ODNO": order_no,
            "ORD_DVSN": MARKET_ORDER,
            "RVSE_CNCL_DVSN_CD": CANCEL_CODE,
            "ORD_QTY": "0",
            "ORD_UNPR": "0",
            "QTY_ALL_ORD_YN": "Y",
            "EXCG_ID_DVSN_CD": "KRX",
        }
        try:
            self._call("POST", CANCEL_PATH, self._env.cancel_tr_id, json=payload)
        except _KisTransportError as error:
            raise OrderStatusUnknownError(f"취소 응답을 받지 못했습니다: {error}") from error

    def stock_names(self) -> dict[str, str]:
        try:
            response = requests.get(STOCK_MASTER_URL, timeout=REQUEST_TIMEOUT_SECONDS)
            response.raise_for_status()
            with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                data = archive.read(archive.namelist()[0])
        except (requests.RequestException, zipfile.BadZipFile, IndexError) as error:
            raise BrokerError(f"종목정보파일을 받지 못했습니다: {error}") from error
        return parse_stock_master(data)

    def get_daily_closes(self, stock_code: str, start: date, end: date) -> list[tuple[date, int]]:
        closes: dict[date, int] = {}
        window_start = start
        while window_start <= end:
            window_end = min(window_start + DAILY_PRICE_WINDOW, end)
            body = self._call(
                "GET",
                DAILY_PRICE_PATH,
                DAILY_PRICE_TR_ID,
                params={
                    "FID_COND_MRKT_DIV_CODE": "J",
                    "FID_INPUT_ISCD": stock_code,
                    "FID_INPUT_DATE_1": window_start.strftime("%Y%m%d"),
                    "FID_INPUT_DATE_2": window_end.strftime("%Y%m%d"),
                    "FID_PERIOD_DIV_CODE": "D",
                    "FID_ORG_ADJ_PRC": "1",
                },
            )
            for row in body.get("output2") or []:
                day = str(row.get("stck_bsop_date") or "")
                close = _to_int(row.get("stck_clpr"))
                if day and close > 0:
                    closes[datetime.strptime(day, "%Y%m%d").date()] = close
            window_start = window_end + timedelta(days=1)
        return sorted(closes.items())

    def _pages(self, path: str, tr_id: str, params: Mapping[str, str]) -> list[JsonObject]:
        pages: list[JsonObject] = []
        fk = nk = continuation = ""
        for _ in range(MAX_PAGES):
            page_params = {**params, "CTX_AREA_FK100": fk, "CTX_AREA_NK100": nk}
            body, next_flag = self._call_with_flag(
                "GET", path, tr_id, params=page_params, continuation=continuation
            )
            pages.append(body)
            if next_flag not in TR_CONT_HAS_MORE:
                return pages
            fk = str(body.get("ctx_area_fk100", ""))
            nk = str(body.get("ctx_area_nk100", ""))
            continuation = "N"
        raise BrokerError(f"{tr_id}: {MAX_PAGES}쪽을 넘는 응답은 읽지 않습니다")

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
        for _ in range(RATE_LIMIT_ATTEMPTS):
            response = self._send(method, path, headers, params, json)
            body = _json_body(response)
            msg_cd = str(body.get("msg_cd", ""))
            retry = (
                {RATE_LIMIT_CODE, LEDGER_RATE_LIMIT_CODE} if method == "GET" else {RATE_LIMIT_CODE}
            )
            if msg_cd not in retry:
                break
        if msg_cd in AUTH_ERROR_CODES:
            raise _KisAuthError(msg_cd)
        if response.status_code != 200 or body.get("rt_cd") != "0":
            raise _KisError(f"[{msg_cd}] {body.get('msg1', response.text)}".strip())
        return body, str(response.headers.get("tr_cont", ""))

    def _send(
        self,
        method: str,
        path: str,
        headers: Mapping[str, str],
        params: Mapping[str, str] | None,
        json: Mapping[str, str] | None,
    ) -> requests.Response:
        def send() -> requests.Response:
            self._wait_for_slot()
            return self._session.request(
                method,
                self._env.base_url + path,
                headers=headers,
                params=params,
                json=json,
                timeout=REQUEST_TIMEOUT_SECONDS,
            )

        # KIS 서버는 쉬던 연결을 응답 없이 끊는다. 주문은 다시 보낼 수 없어 새 연결로 보내고,
        # 조회는 끊기면 한 번 다시 보낸다.
        if method != "GET":
            self._session.close()
            return send()
        try:
            return send()
        except requests.ConnectionError:
            return send()

    def _valid_token(self) -> str:
        cached = self._token_store.load(self._env.mode)
        if cached is not None and cached.expires_at - TOKEN_REFRESH_MARGIN > self._now():
            return cached.access_token
        return self._issue_token()

    def _wait_for_slot(self) -> None:
        if self._last_request_at is not None:
            remaining = (
                self._last_request_at + self._env.min_request_interval_seconds - self._clock()
            )
            if remaining > 0:
                self._sleep(remaining)
        self._last_request_at = self._clock()

    def _issue_token(self) -> str:
        response = self._send(
            "POST",
            TOKEN_PATH,
            {},
            None,
            {
                "grant_type": "client_credentials",
                "appkey": self._account.app_key,
                "appsecret": self._account.app_secret,
            },
        )
        body = _json_body(response)
        access_token = body.get("access_token")
        if response.status_code != 200 or not access_token:
            detail = body.get("error_description", response.text)
            raise BrokerError(f"접근 토큰 발급 실패: {detail}")
        try:
            expires_at = datetime.strptime(
                str(body["access_token_token_expired"]), "%Y-%m-%d %H:%M:%S"
            ).replace(tzinfo=KST)
        except (KeyError, ValueError) as error:
            raise BrokerError(f"접근 토큰 응답의 만료 시각을 읽지 못했습니다: {error}") from error
        self._token_store.save(self._env.mode, CachedToken(str(access_token), expires_at))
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
