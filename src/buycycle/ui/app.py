import uuid
from collections.abc import Callable

import streamlit as st

from buycycle.services import (
    FILL_WAIT_SECONDS,
    ORDER_STEP_TEXT,
    PLAN_ALERT_TEXT,
    REBALANCE_MODE_LABELS,
    OrderView,
    Quote,
    RebalanceMode,
    RebalancePlan,
    SellPlan,
    SellQuote,
    Services,
    SetupError,
    TradeError,
    create_services,
    describe_reservation,
    plan_text,
)

MODE_LABELS = {"paper": "모의투자", "live": "실전투자"}
STATUS_NOTICES = {"rejected": st.error, "unknown": st.warning}
SELL_INPUTS = ("수량", "금액")


@st.cache_resource
def get_services() -> Services:
    return create_services()


def render_mode_banner(services: Services) -> None:
    label = MODE_LABELS.get(services.mode, services.mode)
    if services.mode == "paper":
        st.info(f"현재 모드: {label}")
    else:
        st.error(f"현재 모드: {label}")


def render_account(services: Services) -> None:
    st.subheader("잔고")
    if st.button("잔고 조회"):
        try:
            st.session_state["account"] = services.account.summary()
        except TradeError as error:
            st.session_state.pop("account", None)
            st.error(str(error))
    summary = st.session_state.get("account")
    if summary is None:
        return
    columns = st.columns(3)
    columns[0].metric("예수금(D+2)", f"{summary.cash:,}원")
    columns[1].metric("주문가능금액", f"{summary.orderable_cash:,}원")
    columns[2].metric("총평가금액", f"{summary.total_value:,}원")
    if not summary.holdings:
        st.write("보유 종목이 없습니다.")
        return
    st.dataframe(
        [
            {
                "종목": h.stock_code,
                "이름": h.name,
                "보유 수량": h.quantity,
                "매도가능수량": h.sellable_quantity,
                "현재가": h.price,
                "평가금액": h.value,
            }
            for h in summary.holdings
        ],
        hide_index=True,
    )


def render_buy(services: Services) -> None:
    st.subheader("매수")
    with st.form("quote_form"):
        stock_code = st.text_input("ETF 종목코드", value="069500", max_chars=6)
        amount = st.number_input("매수 금액(원)", min_value=0, value=100_000, step=10_000)
        submitted = st.form_submit_button("시세 조회")
    if submitted:
        try:
            st.session_state["quote"] = services.buy.quote(stock_code, int(amount))
            st.session_state["request_key"] = uuid.uuid4().hex
        except TradeError as error:
            st.session_state.pop("quote", None)
            st.error(str(error))

    quote: Quote | None = st.session_state.get("quote")
    if quote is None:
        return
    columns = st.columns(4)
    columns[0].metric("현재가", f"{quote.price:,}원")
    columns[1].metric("매수 수량", f"{quote.quantity:,}주")
    columns[2].metric("예상 주문 금액", f"{quote.estimated_cost:,}원")
    columns[3].metric("남는 금액", f"{quote.leftover:,}원")
    st.caption(
        "주문 직전에 시세를 다시 조회해 수량을 다시 계산하고 시장가로 냅니다. "
        "체결가가 조회가보다 높으면 입력 금액을 조금 넘을 수 있습니다."
    )
    if st.button(f"{quote.stock_code} 매수 주문", type="primary", disabled=quote.quantity < 1):
        try:
            order = services.buy.place_buy(
                quote.stock_code, quote.amount, st.session_state["request_key"]
            )
        except TradeError as error:
            st.error(str(error))
            return
        st.session_state.pop("quote", None)
        show_order_result(order)


def render_sell_one(services: Services) -> None:
    with st.form("sell_form"):
        stock_code = st.text_input("매도 종목코드", value="069500", max_chars=6)
        mode = st.radio("입력 방식", SELL_INPUTS, horizontal=True)
        value = st.number_input("수량(주) 또는 금액(원)", min_value=0, value=1, step=1)
        submitted = st.form_submit_button("매도 미리보기")
    if submitted:
        by_quantity = mode == SELL_INPUTS[0]
        try:
            st.session_state["sell_quote"] = services.sell.quote(
                stock_code,
                quantity=int(value) if by_quantity else None,
                amount=None if by_quantity else int(value),
            )
            st.session_state["sell_key"] = uuid.uuid4().hex
        except TradeError as error:
            st.session_state.pop("sell_quote", None)
            st.error(str(error))

    quote: SellQuote | None = st.session_state.get("sell_quote")
    if quote is None:
        return
    columns = st.columns(3)
    columns[0].metric("현재가", f"{quote.price:,}원")
    columns[1].metric("매도 수량", f"{quote.quantity:,}주 / 가능 {quote.sellable_quantity:,}주")
    columns[2].metric("예상 매도 금액", f"{quote.estimated_amount:,}원")
    if st.button(f"{quote.stock_code} 매도 주문", type="primary"):
        try:
            order = services.sell.place_sell(
                quote.stock_code,
                st.session_state["sell_key"],
                quantity=quote.quantity if quote.requested_amount is None else None,
                amount=quote.requested_amount,
            )
        except TradeError as error:
            st.error(str(error))
            return
        st.session_state.pop("sell_quote", None)
        show_order_result(order)


def render_sell_all(services: Services) -> None:
    label = "전량 매도"
    state_key = "plan_all"
    if st.button(f"{label} 목록 보기"):
        try:
            st.session_state[state_key] = services.sell.plan_all()
            st.session_state[f"{state_key}_key"] = uuid.uuid4().hex
        except TradeError as error:
            st.session_state.pop(state_key, None)
            st.error(str(error))
    plan: SellPlan | None = st.session_state.get(state_key)
    if plan is None:
        return
    if not plan.lines:
        st.write("팔 종목이 없습니다.")
        return
    st.dataframe(
        [
            {
                "종목": line.stock_code,
                "이름": line.name,
                "보유 수량": line.held_quantity,
                "매도가능수량": line.sellable_quantity,
                "현재가": line.price,
                "매도 수량": line.quantity,
                "예상 매도 금액": line.estimated_amount,
            }
            for line in plan.lines
        ],
        hide_index=True,
    )
    st.caption("확인하면 잔고를 다시 조회해 목록이 그대로일 때만 시장가로 매도합니다.")
    if st.button(f"목록대로 {label}", type="primary"):
        try:
            orders = services.sell.place_all(
                plan.confirmation, st.session_state[f"{state_key}_key"]
            )
        except TradeError as error:
            st.error(str(error))
            return
        st.session_state.pop(state_key, None)
        for order in orders:
            show_order_result(order)


def render_sell(services: Services) -> None:
    st.subheader("매도")
    one, everything = st.tabs(["종목 지정", "전량"])
    with one:
        render_sell_one(services)
    with everything:
        render_sell_all(services)


def render_rebalance(services: Services) -> None:
    st.subheader("리밸런싱")
    with st.form("rebalance_form"):
        mode, amount = mode_and_amount_inputs()
        submitted = st.form_submit_button("리밸런싱 목록 보기")
        notify = st.form_submit_button("계획 알림 보내기")
    if notify and mode is not None:
        try:
            services.rebalance.notify_plan(mode, rebalance_amount(mode, amount), "계획")
        except TradeError as error:
            st.error(str(error))
        else:
            st.success("계획 알림을 보냈습니다.")
    if submitted and mode is not None:
        try:
            st.session_state["rebalance"] = services.rebalance.plan(
                mode, rebalance_amount(mode, amount)
            )
            st.session_state["rebalance_key"] = uuid.uuid4().hex
        except TradeError as error:
            st.session_state.pop("rebalance", None)
            st.error(str(error))
    plan: RebalancePlan | None = st.session_state.get("rebalance")
    if plan is None:
        return
    st.dataframe(
        [
            {
                "종목": line.stock_code,
                "이름": line.name,
                "현재가": line.price,
                "보유 수량": line.held_quantity,
                "매도가능수량": line.sellable_quantity,
                "매도 수량": line.sell_quantity,
                "매수 수량": line.buy_quantity,
                "지금 비중(%)": line.weight_before / 100,
                "주문 뒤 비중(%)": line.weight_after / 100,
                "목표 비중(%)": line.target_weight / 100,
            }
            for line in plan.lines
        ],
        hide_index=True,
    )
    columns = st.columns(2)
    columns[0].metric("예상 매도 금액", f"{plan.sell_amount:,}원")
    columns[1].metric("예상 매수 금액", f"{plan.buy_amount:,}원")
    if not plan.sell_amount and not plan.buy_amount:
        st.write("사거나 팔 종목이 없습니다.")
        return
    caption = "확인하면 잔고를 다시 조회해 목록이 그대로일 때만 시장가로 주문합니다."
    if plan.mode is RebalanceMode.BOTH:
        caption += (
            f" 매도가 모두 체결되면(최대 {FILL_WAIT_SECONDS // 60}분 대기) "
            "그때 잔고와 판 돈으로 매수 수량을 다시 계산합니다."
        )
    st.caption(caption)
    if st.button(f"목록대로 {REBALANCE_MODE_LABELS[plan.mode]} 리밸런싱", type="primary"):
        try:
            with st.spinner("주문 중"):
                result = services.rebalance.place(
                    plan.mode, plan.amount, plan.confirmation, st.session_state["rebalance_key"]
                )
        except TradeError as error:
            st.error(str(error))
            return
        st.session_state.pop("rebalance", None)
        for order in result.orders:
            show_order_result(order)
        if result.note:
            st.warning(result.note)


def rebalance_amount(mode: RebalanceMode, value: int) -> int | None:
    return None if mode is RebalanceMode.SELL and value == 0 else value


def mode_and_amount_inputs() -> tuple[RebalanceMode | None, int]:
    mode = st.radio(
        "방식",
        list(RebalanceMode),
        format_func=lambda m: REBALANCE_MODE_LABELS[m],
        horizontal=True,
    )
    amount = st.number_input(
        "금액(원): 매수만은 매수 금액, 매도만은 매도 금액(0이면 넘친 몫만), "
        "매수+매도는 추가 투자(음수면 인출)",
        value=0,
        step=100_000,
    )
    return mode, int(amount)


def render_reservations(services: Services) -> None:
    st.subheader("예약 거래")
    st.caption(
        f"{PLAN_ALERT_TEXT}, {ORDER_STEP_TEXT}하고 결과를 알립니다. "
        "OS 스케줄러가 buycycle run-reservations를 실행해야 합니다."
    )
    with st.form("reservation_form"):
        mode, amount = mode_and_amount_inputs()
        trade_date = st.date_input("거래일 (비우면 다음 영업일)", value=None)
        submitted = st.form_submit_button("예약")
    if submitted and mode is not None:
        try:
            reservation, plan = services.reservations.reserve(
                mode, rebalance_amount(mode, amount), trade_date
            )
        except TradeError as error:
            st.error(str(error))
        else:
            st.success(describe_reservation(reservation))
            st.text(plan_text(plan, "지금 시세로 계산한 예상"))
    reservations = services.reservations.list_reservations()
    if not reservations:
        st.write("예약이 없습니다.")
        return
    st.dataframe(
        [
            {
                "번호": r.id,
                "구분": "정기" if r.monthly else "임의",
                "거래일": r.trade_date.isoformat(),
                "방식": r.mode_label,
                "금액": r.amount,
                "상태": r.status_label,
                "메모": r.message or "",
            }
            for r in reservations
        ],
        hide_index=True,
    )
    for reservation in reservations:
        if reservation.can_cancel and st.button(f"예약 {reservation.id}번 취소"):
            try:
                cancelled = services.reservations.cancel(reservation.id)
            except TradeError as error:
                st.error(str(error))
            else:
                st.toast(describe_reservation(cancelled))
                st.rerun()


def show_order_result(order: OrderView) -> None:
    notice = STATUS_NOTICES.get(order.status, st.success)
    notice(
        f"주문 {order.id}번: {order.side_label} {order.status_label} "
        f"({order.stock_code} {order.quantity}주, 시장가, 조회가 {order.quoted_price:,}원) "
        f"{order.message or ''}"
    )


def render_orders(services: Services) -> None:
    st.subheader("주문과 체결")
    orders = services.orders.list_orders()
    if not orders:
        st.write("아직 주문이 없습니다.")
        return
    st.dataframe([_row(order) for order in orders], hide_index=True)
    for order in orders:
        shown: list[tuple[str, Callable[[int], OrderView]]] = []
        if order.can_check_fill:
            shown += [("체결 확인", services.orders.refresh_fill)]
        if order.can_cancel:
            shown += [("미체결 취소", services.orders.cancel)]
        if order.can_reorder:
            shown += [("재주문", services.orders.reorder)]
        if not shown:
            continue
        for column, (label, act) in zip(st.columns(len(shown)), shown, strict=True):
            if column.button(f"주문 {order.id}번 {label}"):
                try:
                    updated = act(order.id)
                except TradeError as error:
                    st.error(str(error))
                else:
                    st.toast(f"주문 {updated.id}번: {updated.status_label}")
                    st.rerun()


def _row(order: OrderView) -> dict[str, object]:
    return {
        "번호": order.id,
        "주문 시각": order.created_at.strftime("%Y-%m-%d %H:%M:%S"),
        "모드": MODE_LABELS.get(order.mode, order.mode),
        "구분": order.side_label,
        "종목": order.stock_code,
        "입력 금액": order.requested_amount,
        "조회가": order.quoted_price,
        "주문 수량": order.quantity,
        "주문번호": order.order_no or "",
        "상태": order.status_label,
        "체결 수량": order.filled_quantity,
        "체결 금액": order.filled_amount,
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
    render_account(services)
    render_buy(services)
    render_rebalance(services)
    render_sell(services)
    render_reservations(services)
    render_orders(services)


main()
