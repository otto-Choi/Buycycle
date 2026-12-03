import uuid

import streamlit as st

from buycycle.services import (
    BuyError,
    BuyOrderView,
    BuyService,
    Quote,
    SetupError,
    create_buy_service,
)

MODE_LABELS = {"paper": "모의투자", "live": "실전투자"}


@st.cache_resource
def get_service() -> BuyService:
    return create_buy_service()


def render_mode_banner(service: BuyService) -> None:
    label = MODE_LABELS.get(service.mode, service.mode)
    if service.mode == "paper":
        st.info(f"현재 모드: {label}")
    else:
        st.error(f"현재 모드: {label}")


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
        "주문 전에 텔레그램으로 알림을 보내고, 알림이 실패하면 주문하지 않습니다."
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
    st.dataframe([_row(order) for order in orders], hide_index=True)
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


def _row(order: BuyOrderView) -> dict[str, object]:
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
        service = get_service()
    except SetupError as error:
        st.error(str(error))
        return
    render_mode_banner(service)
    render_quote_form(service)
    render_order_step(service)
    render_orders(service)


main()
