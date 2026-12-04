import argparse
import sys
import uuid
from collections.abc import Sequence

from buycycle.services import (
    REBALANCE_MODE_LABELS,
    OrderView,
    RebalanceMode,
    Services,
    SetupError,
    TradeError,
    create_services,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="buycycle", description="Buycycle 모의투자 명령")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("balance", help="잔고, 예수금, 주문가능금액, 매도가능수량 조회")

    buy = commands.add_parser("buy", help="금액으로 시장가 매수")
    buy.add_argument("stock_code")
    buy.add_argument("--amount", type=int, required=True, help="매수 금액(원), 내림 수량")

    sell = commands.add_parser("sell", help="종목 지정 시장가 매도")
    sell.add_argument("stock_code")
    amount = sell.add_mutually_exclusive_group(required=True)
    amount.add_argument("--quantity", type=int, help="매도 수량(주)")
    amount.add_argument("--amount", type=int, help="매도 금액(원), 현재가로 나눈 내림 수량")

    rebalance = commands.add_parser("rebalance", help="목표 비중 리밸런싱: 목록 확인 후 주문")
    rebalance.add_argument(
        "--mode",
        choices=[m.value for m in RebalanceMode],
        required=True,
        help="buy: 매수만(--amount 필수), sell: 매도만(--amount 없으면 넘친 몫만), "
        "both: 매수+매도(--amount 추가 투자, 음수면 인출)",
    )
    rebalance.add_argument("--amount", type=int, help="금액(원)")
    rebalance.add_argument("--confirm", help="목록에서 받은 확인 문자열")

    sell_all = commands.add_parser("sell-all", help="전량 매도: 목록 확인 후 매도")
    sell_all.add_argument(
        "--confirm", metavar="종목코드=수량,...", help="목록에서 받은 확인 문자열"
    )

    commands.add_parser("orders", help="최근 주문과 체결 목록")
    fill = commands.add_parser("fill", help="주문 체결 확인")
    fill.add_argument("order_id", type=int)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        services = create_services()
        return run(services, args)
    except (SetupError, TradeError) as error:
        print(f"오류: {error}", file=sys.stderr)
        return 1


def run(services: Services, args: argparse.Namespace) -> int:
    print(f"[{'모의투자' if services.mode == 'paper' else services.mode}]")
    if args.command == "balance":
        summary = services.account.summary()
        print(
            f"예수금(D+2) {summary.cash:,}원, 주문가능금액 {summary.orderable_cash:,}원, "
            f"총평가금액 {summary.total_value:,}원"
        )
        for h in summary.holdings:
            print(
                f"{h.stock_code} {h.name}: 보유 {h.quantity}주, 매도가능 {h.sellable_quantity}주, "
                f"현재가 {h.price:,}원, 평가 {h.value:,}원"
            )
        return 0
    if args.command in ("buy", "sell"):
        if args.command == "buy":
            order = services.buy.place_buy(args.stock_code, args.amount, uuid.uuid4().hex)
        else:
            order = services.sell.place_sell(
                args.stock_code, uuid.uuid4().hex, quantity=args.quantity, amount=args.amount
            )
        print(describe(order))
        return 0 if order.status != "rejected" else 1
    if args.command == "orders":
        orders = services.orders.list_orders()
        if not orders:
            print("아직 주문이 없습니다.")
        for order in orders:
            print(f"{order.created_at:%Y-%m-%d %H:%M:%S} {describe(order)}")
        return 0
    if args.command == "fill":
        print(describe(services.orders.refresh_fill(args.order_id)))
        return 0
    if args.command == "rebalance":
        return run_rebalance(services, args)
    if args.confirm is None:
        plan = services.sell.plan_all()
        if not plan.lines:
            print("팔 종목이 없습니다.")
            return 0
        for line in plan.lines:
            print(
                f"{line.stock_code} {line.name}: {line.quantity}주 매도 "
                f"(보유 {line.held_quantity}주, 현재가 {line.price:,}원, "
                f"예상 {line.estimated_amount:,}원)"
            )
        print(f"매도하려면: buycycle sell-all --confirm {plan.confirmation}")
        return 0
    orders = services.sell.place_all(args.confirm, uuid.uuid4().hex)
    for order in orders:
        print(describe(order))
    return 0 if all(order.status != "rejected" for order in orders) else 1


def run_rebalance(services: Services, args: argparse.Namespace) -> int:
    mode = RebalanceMode(args.mode)
    if args.confirm is None:
        plan = services.rebalance.plan(mode, args.amount)
        print(f"리밸런싱 {REBALANCE_MODE_LABELS[mode]} (비중: 지금 → 주문 뒤 / 목표)")
        for line in plan.lines:
            change = f"매도 {line.sell_quantity}주" if line.sell_quantity else ""
            change += f"매수 {line.buy_quantity}주" if line.buy_quantity else ""
            print(
                f"{line.stock_code} {line.name}: 보유 {line.held_quantity}주, "
                f"현재가 {line.price:,}원, {change or '그대로'}, "
                f"{percent(line.weight_before)} → {percent(line.weight_after)} "
                f"/ {percent(line.target_weight)}"
            )
        print(f"예상 매도 {plan.sell_amount:,}원, 예상 매수 {plan.buy_amount:,}원")
        if mode is RebalanceMode.BOTH:
            print("매수 수량은 매도 체결 뒤 그때 잔고와 판 돈으로 다시 계산합니다.")
        if not plan.sell_amount and not plan.buy_amount:
            print("사거나 팔 종목이 없습니다.")
            return 0
        amount = f" --amount {args.amount}" if args.amount is not None else ""
        print(
            f"주문하려면: buycycle rebalance --mode {mode.value}{amount} "
            f"--confirm {plan.confirmation}"
        )
        return 0
    result = services.rebalance.place(mode, args.amount, args.confirm, uuid.uuid4().hex)
    for order in result.orders:
        print(describe(order))
    if result.note:
        print(result.note)
    return 0 if all(order.status != "rejected" for order in result.orders) else 1


def percent(weight: int) -> str:
    return f"{weight / 100:.2f}%"


def describe(order: OrderView) -> str:
    return (
        f"주문 {order.id}번: {order.side_label} {order.status_label} "
        f"({order.stock_code} {order.quantity}주, 주문번호 {order.order_no or '-'}, "
        f"체결 {order.filled_quantity}주 {order.filled_amount:,}원) {order.message or ''}"
    ).rstrip()
