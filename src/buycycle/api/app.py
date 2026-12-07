import json
from datetime import date
from functools import cache
from typing import Annotated

from fastapi import Depends, FastAPI, Query, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from buycycle.config import PROJECT_ROOT, Settings
from buycycle.services import (
    FILL_WAIT_SECONDS,
    ORDER_STEP_TEXT,
    ORDER_TIME_TEXT,
    PLAN_ALERT_TEXT,
    REBALANCE_MODE_LABELS,
    AccountSummary,
    OrderView,
    Performance,
    Quote,
    RebalanceMode,
    RebalancePlan,
    RebalanceResult,
    ReservationView,
    Resolution,
    RunnerStatus,
    SellPlan,
    SellQuote,
    Services,
    SetupError,
    TargetWeight,
    TradeError,
    WeightLine,
    create_services,
    describe_error,
    describe_reservation,
    log,
    plan_text,
    start_log,
    weights_suggestion,
)

FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"
SCHEMA_FILE = PROJECT_ROOT / "frontend" / "openapi.json"
LOCAL_HOSTS = ["127.0.0.1", "localhost"]
MODE_LABELS = {"paper": "모의투자", "live": "실전투자"}
QUERY_ONLY_TEXT = " (조회만, 주문 꺼짐)"


class ModeOption(BaseModel):
    value: RebalanceMode
    label: str


class Info(BaseModel):
    mode: str
    mode_label: str
    mode_labels: dict[str, str]
    orders_enabled: bool
    rebalance_modes: list[ModeOption]
    fill_wait_minutes: int
    reservation_text: str
    order_time_text: str


class ErrorReply(BaseModel):
    detail: str


class BuyQuoteRequest(BaseModel):
    stock_code: str
    amount: int


class BuyRequest(BuyQuoteRequest):
    request_key: str


class SellQuoteRequest(BaseModel):
    stock_code: str
    quantity: int | None = None
    amount: int | None = None


class SellRequest(SellQuoteRequest):
    request_key: str


class ConfirmedRequest(BaseModel):
    confirmation: str
    request_key: str


class RebalanceRequest(BaseModel):
    mode: RebalanceMode
    amount: int | None = None


class RebalancePlaceRequest(RebalanceRequest):
    confirmation: str
    request_key: str


class ReserveRequest(RebalanceRequest):
    trade_date: date | None = None


class ResolveRequest(BaseModel):
    resolution: Resolution


class Runner(BaseModel):
    enabled: bool


class Overview(BaseModel):
    account: AccountSummary
    weights: list[WeightLine]
    targets_error: str | None
    rebalance_suggestion: str | None
    carry_balance: int
    monthly_amount: int


class Reserved(BaseModel):
    reservation: ReservationView
    description: str
    plan_text: str


@cache
def get_services() -> Services:
    return create_services()


Svc = Annotated[Services, Depends(get_services)]
ERRORS: dict[int | str, dict[str, object]] = {
    400: {"model": ErrorReply},
    503: {"model": ErrorReply},
}


def create_app() -> FastAPI:
    log_path = Settings().log_path
    start_log(log_path)
    app = FastAPI(title="Buycycle", responses=ERRORS)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOCAL_HOSTS)

    @app.exception_handler(TradeError)
    def trade_error(request: Request, error: TradeError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=400)

    @app.exception_handler(SetupError)
    def setup_error(request: Request, error: SetupError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=503)

    @app.exception_handler(Exception)
    def unexpected(request: Request, error: Exception) -> JSONResponse:
        log.exception("%s %s 실패", request.method, request.url.path)
        detail = f"{describe_error(error)}. 자세한 내용: {log_path}"
        return JSONResponse({"detail": detail}, status_code=500)

    @app.get("/api/info")
    def info(services: Svc) -> Info:
        return Info(
            mode=services.mode,
            mode_label=MODE_LABELS.get(services.mode, services.mode)
            + ("" if services.alerts.orders_enabled else QUERY_ONLY_TEXT),
            mode_labels=MODE_LABELS,
            orders_enabled=services.alerts.orders_enabled,
            rebalance_modes=[
                ModeOption(value=m, label=REBALANCE_MODE_LABELS[m]) for m in RebalanceMode
            ],
            fill_wait_minutes=FILL_WAIT_SECONDS // 60,
            reservation_text=f"{PLAN_ALERT_TEXT}, {ORDER_STEP_TEXT}하고 결과를 알립니다.",
            order_time_text=f"{ORDER_TIME_TEXT}.",
        )

    @app.get("/api/account")
    def account(services: Svc) -> AccountSummary:
        return services.account.last_summary()

    @app.get("/api/stock-names")
    def stock_names(services: Svc, codes: Annotated[list[str], Query()]) -> dict[str, str]:
        return services.stock_names.names(codes)

    @app.post("/api/account/refresh")
    def refresh_account(services: Svc) -> AccountSummary:
        return services.account.summary()

    @app.get("/api/overview")
    def overview(services: Svc) -> Overview:
        summary = services.account.summary()
        try:
            weights, targets_error = list(services.rebalance.weights(summary.holdings)), None
        except TradeError as error:
            weights, targets_error = [], str(error)
        return Overview(
            account=summary,
            weights=weights,
            targets_error=targets_error,
            rebalance_suggestion=weights_suggestion(weights),
            carry_balance=services.reservations.carry_balance(),
            monthly_amount=services.reservations.monthly_amount,
        )

    @app.get("/api/targets")
    def targets(services: Svc) -> list[TargetWeight]:
        return services.targets.weights()

    @app.put("/api/targets")
    def replace_targets(body: list[TargetWeight], services: Svc) -> list[TargetWeight]:
        return services.targets.replace(body)

    @app.get("/api/performance")
    def performance(services: Svc) -> Performance:
        return services.performance.history()

    @app.post("/api/buy/quote")
    def buy_quote(body: BuyQuoteRequest, services: Svc) -> Quote:
        return services.buy.quote(body.stock_code, body.amount)

    @app.post("/api/buy")
    def buy(body: BuyRequest, services: Svc) -> OrderView:
        return services.buy.place_buy(body.stock_code, body.amount, body.request_key)

    @app.post("/api/sell/quote")
    def sell_quote(body: SellQuoteRequest, services: Svc) -> SellQuote:
        return services.sell.quote(body.stock_code, quantity=body.quantity, amount=body.amount)

    @app.post("/api/sell")
    def sell(body: SellRequest, services: Svc) -> OrderView:
        return services.sell.place_sell(
            body.stock_code, body.request_key, quantity=body.quantity, amount=body.amount
        )

    @app.get("/api/sell/all")
    def sell_all_plan(services: Svc) -> SellPlan:
        return services.sell.plan_all()

    @app.post("/api/sell/all")
    def sell_all(body: ConfirmedRequest, services: Svc) -> list[OrderView]:
        return services.sell.place_all(body.confirmation, body.request_key)

    @app.post("/api/rebalance/plan")
    def rebalance_plan(body: RebalanceRequest, services: Svc) -> RebalancePlan:
        return services.rebalance.plan(body.mode, body.amount)

    @app.post("/api/rebalance/notify")
    def rebalance_notify(body: RebalanceRequest, services: Svc) -> RebalancePlan:
        return services.rebalance.notify_plan(body.mode, body.amount, "계획")

    @app.post("/api/rebalance")
    def rebalance(body: RebalancePlaceRequest, services: Svc) -> RebalanceResult:
        return services.rebalance.place(body.mode, body.amount, body.confirmation, body.request_key)

    @app.get("/api/runner")
    def runner(services: Svc) -> RunnerStatus:
        return services.reservations.runner_status()

    @app.put("/api/runner")
    def set_runner(body: Runner, services: Svc) -> RunnerStatus:
        services.reservations.set_runner(body.enabled)
        return services.reservations.runner_status()

    @app.get("/api/reservations")
    def reservations(services: Svc) -> list[ReservationView]:
        return services.reservations.list_reservations()

    @app.post("/api/reservations")
    def reserve(body: ReserveRequest, services: Svc) -> Reserved:
        reservation, plan = services.reservations.reserve(body.mode, body.amount, body.trade_date)
        return Reserved(
            reservation=reservation,
            description=describe_reservation(reservation),
            plan_text=plan_text(plan, "지금 시세로 계산한 예상"),
        )

    @app.put("/api/reservations/{reservation_id}")
    def edit_reservation(reservation_id: int, body: ReserveRequest, services: Svc) -> Reserved:
        reservation, plan = services.reservations.edit(
            reservation_id, body.mode, body.amount, body.trade_date
        )
        return Reserved(
            reservation=reservation,
            description=describe_reservation(reservation),
            plan_text=plan_text(plan, "지금 시세로 계산한 예상"),
        )

    @app.post("/api/reservations/{reservation_id}/cancel")
    def cancel_reservation(reservation_id: int, services: Svc) -> ReservationView:
        return services.reservations.cancel(reservation_id)

    @app.post("/api/reservations/{reservation_id}/resolve")
    def resolve_reservation(
        reservation_id: int, body: ResolveRequest, services: Svc
    ) -> ReservationView:
        return services.reservations.resolve(reservation_id, body.resolution)

    @app.get("/api/orders")
    def orders(services: Svc) -> list[OrderView]:
        return services.orders.list_orders()

    @app.post("/api/orders/{order_id}/fill")
    def refresh_fill(order_id: int, services: Svc) -> OrderView:
        return services.orders.refresh_fill(order_id)

    @app.post("/api/orders/{order_id}/cancel")
    def cancel_order(order_id: int, services: Svc) -> OrderView:
        return services.orders.cancel(order_id)

    @app.post("/api/orders/{order_id}/reorder")
    def reorder(order_id: int, services: Svc) -> OrderView:
        return services.orders.reorder(order_id)

    if FRONTEND_DIST.is_dir():
        app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
    return app


def schema_text() -> str:
    return json.dumps(create_app().openapi(), ensure_ascii=False, indent=2) + "\n"


def write_schema() -> None:
    SCHEMA_FILE.write_text(schema_text(), encoding="utf-8")
