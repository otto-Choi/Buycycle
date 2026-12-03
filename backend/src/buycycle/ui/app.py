import uuid

import streamlit as st

from buycycle.services import (
    AppServices,
    BuyError,
    BuyOrderView,
    BuyService,
    PlanPreview,
    Quote,
    RunError,
    RunService,
    RunView,
    SetupError,
    TargetError,
    TargetService,
    create_app_services,
)
from buycycle.services.background import start_background_run

MODE_LABELS = {"paper": "모의투자", "live": "실전투자"}


@st.cache_resource
def get_services() -> AppServices:
    return create_app_services()


def won(amount: int) -> str:
    return f"{amount:,}원"


def render_mode_banner(services: AppServices) -> None:
    label = MODE_LABELS.get(services.mode, services.mode)
    carry = services.runs.carry_balance()
    text = f"현재 모드: {label} · 다음 정기 매수 이월액 {won(carry)}"
    if services.mode == "paper":
        st.info(text)
    else:
        st.error(text)


# 현황


def render_overview(runs: RunService) -> None:
    render_attention(runs)
    st.subheader("현재 비중과 다음 정기 매수 계획")
    if st.button("계획 새로고침") or "preview" not in st.session_state:
        try:
            st.session_state["preview"] = runs.preview()
        except RunError as error:
            st.session_state.pop("preview", None)
            st.warning(str(error))
            return
    preview: PlanPreview | None = st.session_state.get("preview")
    if preview is None:
        return
    if preview.note:
        st.caption(preview.note)
    columns = st.columns(3)
    columns[0].metric("투입 금액", won(preview.budget))
    columns[1].metric("월 금액", won(preview.monthly_amount))
    columns[2].metric("이월액", won(preview.carry))
    st.dataframe(
        [
            {
                "종목": item.stock_code,
                "목표 비중(%)": item.target_bp / 100,
                "현재 비중(%)": item.current_bp / 100,
                "매수 후 예상(%)": item.expected_bp / 100,
                "보유 금액": item.held_value,
                "현재가": item.price or 0,
                "매수 수량": item.quantity,
                "예상 금액": item.cost,
                "비고": preview.excluded.get(item.stock_code, ""),
            }
            for item in preview.plan.items
        ],
        hide_index=True,
    )
    st.caption(
        f"예상 매수 합계 {won(preview.plan.total_cost)}, 남는 금액 {won(preview.plan.leftover)}"
    )
    if preview.off_target:
        names = ", ".join(f"{h.stock_code} {won(h.value)}" for h in preview.off_target)
        st.caption(f"목표 밖 보유: {names}")


def render_attention(runs: RunService) -> None:
    recent = runs.list_runs(30)
    stoppable = [run for run in recent if run.can_stop]
    if stoppable:
        ids = ", ".join(f"{run.id}번({run.status_label})" for run in stoppable)
        st.warning(f"진행 중이거나 예정된 실행: {ids}")
        if st.button("이번 실행 정지", type="primary"):
            stopped = runs.request_stop()
            st.toast(f"정지 요청: {', '.join(str(run.id) for run in stopped)}번")
            st.rerun()
    for run in recent:
        if not run.can_resolve:
            continue
        st.error(
            f"실행 {run.id}번({run.kind_label}, {run.month})이 '실패-주문 후'로 멈췄습니다. "
            f"못 산 금액 {won(run.budget - run.spent)}. 사유: {run.message or '-'}"
        )
        choices = [("carry", "다음 정기 매수로 이월")]
        if run.kind == "auto":
            choices.append(("rebuy", "이번 달 안에 다시 매수"))
        for choice, label in choices:
            if st.button(f"실행 {run.id}번 확인: {label}"):
                try:
                    runs.resolve(run.id, choice)
                except RunError as error:
                    st.error(str(error))
                else:
                    st.rerun()


# 목표 비중


def render_targets(targets: TargetService) -> None:
    st.subheader("목표 비중")
    current = targets.current()
    rows = [{"종목코드": code, "비중(%)": weight / 100} for code, weight in current.items()]
    edited = st.data_editor(
        rows or [{"종목코드": "", "비중(%)": 0.0}],
        num_rows="dynamic",
        hide_index=True,
        key="targets_editor",
    )
    left, right = st.columns(2)
    if left.button("목표 비중 저장"):
        try:
            saved = targets.save(
                {
                    str(row.get("종목코드") or ""): round(float(str(row.get("비중(%)") or 0)) * 100)
                    for row in edited
                }
            )
        except (TargetError, ValueError) as error:
            st.error(str(error))
        else:
            st.success(f"저장했습니다. 다음 실행부터 반영됩니다 ({len(saved)}종목)")
    if right.button(f"CSV에서 가져오기 ({targets.csv_path.name})"):
        try:
            targets.import_csv()
        except TargetError as error:
            st.error(str(error))
        else:
            st.rerun()
    history = targets.history()
    if history:
        st.caption("변경 이력")
        st.dataframe(
            [
                {
                    "시각": change.changed_at.astimezone().strftime("%Y-%m-%d %H:%M"),
                    "출처": change.source,
                    "비중": ", ".join(f"{c} {w / 100:.2f}%" for c, w in change.targets.items()),
                }
                for change in history
            ],
            hide_index=True,
        )


# 임의 매수


def render_manual(services: AppServices) -> None:
    runs = services.runs
    st.subheader("임의 매수")
    with st.form("manual_form"):
        amount = st.number_input("매수 금액(원)", min_value=0, value=500_000, step=100_000)
        confirm = st.checkbox(
            f"1회 상한({won(runs.policy.max_single_run_amount)})을 넘는 금액임을 확인합니다"
        )
        submitted = st.form_submit_button("임의 매수 요청")
    if submitted:
        key = st.session_state.setdefault("manual_key", uuid.uuid4().hex)
        try:
            run = runs.request_manual(int(amount), key, confirm)
        except RunError as error:
            st.error(str(error))
        else:
            st.session_state.pop("manual_key", None)
            if run.status == "reserved" and runs.is_order_window_now():
                start_background_run(services.background_log)
                st.success(
                    f"실행 {run.id}번: 지금 주문을 시작합니다. "
                    "결과는 텔레그램과 이력에서 확인해 주세요"
                )
            else:
                st.success(f"실행 {run.id}번: {run.scheduled_on} 장중에 주문하도록 예약했습니다")
    reserved = [run for run in runs.list_runs(50) if run.can_cancel]
    if reserved:
        st.caption("예약된 임의 매수")
        for run in reserved:
            if st.button(f"실행 {run.id}번 예약 취소 ({won(run.budget)}, {run.scheduled_on})"):
                try:
                    runs.cancel_reservation(run.id)
                except RunError as error:
                    st.error(str(error))
                else:
                    st.rerun()


# 이력


def render_history(runs: RunService) -> None:
    st.subheader("실행 이력")
    recent = runs.list_runs(50)
    if not recent:
        st.write("아직 실행이 없습니다.")
        return
    st.dataframe([_run_row(run) for run in recent], hide_index=True)
    selected = st.selectbox(
        "주문 내역 보기", [run.id for run in recent], format_func=lambda i: f"실행 {i}번"
    )
    run = next(run for run in recent if run.id == selected)
    st.dataframe(
        [
            {
                "주문번호": order.order_no or "",
                "종목": order.stock_code,
                "차수": order.attempt,
                "수량": order.quantity,
                "조회가": order.quoted_price,
                "상태": order.status_label,
                "체결 수량": order.filled_quantity,
                "체결 금액": order.filled_amount,
                "취소 수량": order.canceled_quantity,
                "메모": order.message or "",
            }
            for order in run.orders
        ],
        hide_index=True,
    )


def _run_row(run: RunView) -> dict[str, object]:
    return {
        "번호": run.id,
        "시작": run.created_at.strftime("%Y-%m-%d %H:%M"),
        "종류": run.kind_label,
        "대상 월": run.month,
        "상태": run.status_label,
        "투입 금액": run.budget,
        "체결 금액": run.spent,
        "이월액": run.carry_out if run.carry_out is not None else "",
        "확인 처리": {"carry": "이월", "rebuy": "다시 매수"}.get(run.resolution or "", ""),
        "메모": run.message or "",
    }


# 단일 종목 시험 주문


def render_quote_form(service: BuyService) -> None:
    st.subheader("1. 시세 조회와 수량 계산")
    with st.form("quote_form"):
        stock_code = st.text_input("ETF 종목코드", value="069500", max_chars=6)
        amount = st.number_input("매수 금액(원)", min_value=0, value=100_000, step=10_000)
        submitted = st.form_submit_button("시세 조회")
    if submitted:
        try:
            st.session_state["quote"] = service.quote(stock_code, int(amount))
            st.session_state["request_key"] = uuid.uuid4().hex
        except BuyError as error:
            st.session_state.pop("quote", None)
            st.error(str(error))


def render_order_step(service: BuyService) -> None:
    quote: Quote | None = st.session_state.get("quote")
    if quote is None:
        return
    st.subheader("2. 매수 주문")
    columns = st.columns(4)
    columns[0].metric("현재가", f"{quote.price:,}원")
    columns[1].metric("매수 수량", f"{quote.quantity:,}주")
    columns[2].metric("예상 주문 금액", f"{quote.estimated_cost:,}원")
    columns[3].metric("남는 금액", f"{quote.leftover:,}원")
    st.caption(
        "주문 직전에 시세를 다시 조회해 수량을 다시 계산하고 시장가로 냅니다. "
        "체결가가 조회가보다 높으면 입력 금액을 조금 넘을 수 있습니다. "
        "주문 전에 알림을 보내고, 알림이 실패하면 주문하지 않습니다."
    )
    if st.button(f"{quote.stock_code} 매수 주문", type="primary", disabled=quote.quantity < 1):
        try:
            order = service.place_buy(
                quote.stock_code, quote.amount, st.session_state["request_key"]
            )
        except BuyError as error:
            st.error(str(error))
            return
        st.session_state.pop("quote", None)
        st.success(
            f"주문 {order.id}번: {order.status_label} "
            f"({order.quantity}주, 시장가, 조회가 {order.quoted_price:,}원)"
        )


def render_orders(service: BuyService) -> None:
    st.subheader("3. 주문과 체결")
    orders = service.list_orders()
    if not orders:
        st.write("아직 주문이 없습니다.")
        return
    st.dataframe([_order_row(order) for order in orders], hide_index=True)
    for order in orders:
        actions = []
        if order.can_check_fill:
            actions.append((f"주문 {order.id}번 체결 확인", service.refresh_fill))
        if order.can_cancel:
            actions.append((f"주문 {order.id}번 미체결 취소", service.cancel_unfilled))
        if order.reorder_quantity:
            actions.append(
                (
                    f"주문 {order.id}번 취소 수량 {order.reorder_quantity}주 재주문",
                    service.reorder_canceled,
                )
            )
        for label, action in actions:
            if st.button(label):
                try:
                    updated = action(order.id)
                except BuyError as error:
                    st.error(str(error))
                else:
                    st.toast(f"주문 {updated.id}번: {updated.status_label}")
                    st.rerun()


def _order_row(order: BuyOrderView) -> dict[str, object]:
    return {
        "번호": order.id,
        "주문 시각": order.created_at.strftime("%Y-%m-%d %H:%M:%S"),
        "모드": MODE_LABELS.get(order.mode, order.mode),
        "종목": order.stock_code,
        "입력 금액": order.requested_amount,
        "조회가": order.quoted_price,
        "주문 수량": order.quantity,
        "주문번호": order.order_no or "",
        "상태": order.status_label,
        "체결 수량": order.filled_quantity,
        "체결 금액": order.filled_amount,
        "취소 수량": order.canceled_quantity,
        "메모": order.message or "",
    }


def main() -> None:
    st.set_page_config(page_title="Buycycle", layout="wide")
    st.title("Buycycle")
    try:
        services = get_services()
    except SetupError as error:
        st.error(str(error))
        return
    render_mode_banner(services)
    overview, targets, manual, history, single = st.tabs(
        ["현황", "목표 비중", "임의 매수", "이력", "단일 종목 시험 주문"]
    )
    with overview:
        render_overview(services.runs)
    with targets:
        render_targets(services.targets)
    with manual:
        render_manual(services)
    with history:
        render_history(services.runs)
    with single:
        render_quote_form(services.buy)
        render_order_step(services.buy)
        render_orders(services.buy)


main()
