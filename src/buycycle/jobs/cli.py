import argparse
import sys
import uuid
from collections.abc import Sequence

from buycycle.services import (
    SELL_KIND_LABELS,
    OrderView,
    SellKind,
    Services,
    SetupError,
    TradeError,
    create_services,
)

PLAN_COMMANDS = {"rebalance-sell": SellKind.REBALANCE, "sell-all": SellKind.ALL}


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

    for name, kind in PLAN_COMMANDS.items():
        plan = commands.add_parser(name, help=f"{SELL_KIND_LABELS[kind]}: 목록 확인 후 매도")
        plan.add_argument(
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
    kind = PLAN_COMMANDS[args.command]
    if args.confirm is None:
        plan = services.sell.plan(kind)
        if not plan.lines:
            print("팔 종목이 없습니다.")
            return 0
        for line in plan.lines:
            print(
                f"{line.stock_code} {line.name}: {line.quantity}주 매도 "
                f"(보유 {line.held_quantity}주, 현재가 {line.price:,}원, "
                f"예상 {line.estimated_amount:,}원)"
            )
        print(f"매도하려면: buycycle {args.command} --confirm {plan.confirmation}")
        return 0
    orders = services.sell.place_plan(kind, args.confirm, uuid.uuid4().hex)
    for order in orders:
        print(describe(order))
    return 0 if all(order.status != "rejected" for order in orders) else 1


def describe(order: OrderView) -> str:
    return (
        f"주문 {order.id}번: {order.side_label} {order.status_label} "
        f"({order.stock_code} {order.quantity}주, 주문번호 {order.order_no or '-'}, "
        f"체결 {order.filled_quantity}주 {order.filled_amount:,}원) {order.message or ''}"
    ).rstrip()
