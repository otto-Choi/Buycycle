import argparse
import sys
import uuid
from collections.abc import Sequence
from datetime import date

from pydantic import ValidationError

from buycycle.config import Settings
from buycycle.services import (
    EVENING_START,
    PLAN_ALERT_TEXT,
    RUN_FAILED_TEXT,
    OrderView,
    RebalanceMode,
    Resolution,
    Services,
    SetupError,
    TargetWeight,
    TradeError,
    clock_text,
    create_services,
    describe_error,
    describe_order,
    describe_reservation,
    log,
    plan_text,
    profit_text,
    resolve_hint,
    start_log,
    total_profit_text,
)

MODE_HELP = (
    "buy: 매수만(--amount 필수), sell: 매도만(--amount 없으면 넘친 몫만), "
    "both: 매수+매도(--amount 추가 투자, 음수면 인출)"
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
    add_mode_and_amount(rebalance)
    rebalance.add_argument("--confirm", help="목록에서 받은 확인 문자열")

    plan = commands.add_parser("plan", help="매수만 리밸런싱 계획을 알림으로 보내기")
    plan.add_argument("--amount", type=int, required=True, help="매수 금액(원)")

    sell_all = commands.add_parser("sell-all", help="전량 매도: 목록 확인 후 매도")
    sell_all.add_argument(
        "--confirm", metavar="종목코드=수량,...", help="목록에서 받은 확인 문자열"
    )

    commands.add_parser("targets", help="목표 비중 (만분율, 합계 10000)")
    set_targets = commands.add_parser(
        "set-targets", help="목표 비중 전체를 바꿈 (다음 계획부터 반영)"
    )
    set_targets.add_argument(
        "weights", nargs="+", metavar="종목코드=비중", help="만분율, 합계 10000 (예: 069500=6000)"
    )

    commands.add_parser("orders", help="최근 주문과 체결 목록")
    for name, help_text in (
        ("fill", "주문 체결 확인"),
        ("cancel", "미체결 수량 전부 취소"),
        ("reorder", "취소된 수량을 한 번 다시 시장가 주문"),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("order_id", type=int)

    reserve = commands.add_parser("reserve", help="리밸런싱 예약 거래 (거래일 오전에 주문)")
    add_mode_and_amount(reserve)
    reserve.add_argument(
        "--date", type=date.fromisoformat, help="거래일 YYYY-MM-DD (기본: 다음 영업일)"
    )
    edit_reservation = commands.add_parser(
        "edit-reservation", help="거래 전 예약의 방식·금액·거래일 수정 (계획 알림을 다시 보냄)"
    )
    edit_reservation.add_argument("reservation_id", type=int)
    add_mode_and_amount(edit_reservation)
    edit_reservation.add_argument(
        "--date", type=date.fromisoformat, help="거래일 YYYY-MM-DD (기본: 다음 영업일)"
    )
    commands.add_parser("reservations", help="예약 거래 목록")
    cancel_reservation = commands.add_parser("cancel-reservation", help="예약 거래 취소")
    cancel_reservation.add_argument("reservation_id", type=int)
    resolve = commands.add_parser(
        "resolve-reservation", help="주문이 나간 뒤 실패한 예약 확인: 체결을 확인하고 끝냄"
    )
    resolve.add_argument("reservation_id", type=int)
    choice = resolve.add_mutually_exclusive_group(required=True)
    choice.add_argument(
        f"--{Resolution.CARRY.value}",
        dest="resolution",
        action="store_const",
        const=Resolution.CARRY,
        help="정기 예약은 남은 금액을 다음 정기 매수로 이월, 임의 예약은 그대로 끝냄",
    )
    choice.add_argument(
        f"--{Resolution.REBUY.value}",
        dest="resolution",
        action="store_const",
        const=Resolution.REBUY,
        help="못 산 금액을 다음 영업일 매수만 예약으로 다시 삼 (매수만 예약)",
    )
    runner = commands.add_parser(
        "runner", help="예약 실행기 상태 보기, on/off로 켜고 끔 (꺼지면 예약을 실행하지 않음)"
    )
    runner.add_argument("switch", nargs="?", choices=["on", "off"])
    commands.add_parser(
        "run-reservations",
        help=(
            f"예약 거래 실행 (OS 스케줄러용: {clock_text(EVENING_START)} 뒤 계획 알림, "
            "영업일 오전 주문)"
        ),
    )
    return parser


def add_mode_and_amount(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--mode", choices=[m.value for m in RebalanceMode], required=True, help=MODE_HELP
    )
    parser.add_argument("--amount", type=int, help="금액(원)")


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        settings = Settings()
    except ValidationError as error:
        print(f"오류: 설정 값이 잘못되었습니다. {error}", file=sys.stderr)
        return 1
    start_log(settings.log_path)
    services: Services | None = None
    try:
        services = create_services(settings)
        return run(services, args)
    except (SetupError, TradeError) as error:
        reason = str(error)
        log.error("buycycle %s 실패: %s", args.command, reason)
    except Exception as error:
        log.exception("buycycle %s 실패", args.command)
        reason = f"{describe_error(error)}. 자세한 내용: {settings.log_path}"
    print(f"오류: {reason}", file=sys.stderr)
    if args.command == "run-reservations" and services is not None:
        services.alerts.after(f"{RUN_FAILED_TEXT}: {reason}")
    return 1


def run(services: Services, args: argparse.Namespace) -> int:
    print(f"[{'모의투자' if services.mode == 'paper' else services.mode}]")
    command: str = args.command
    if command == "balance":
        summary = services.account.summary()
        print(
            f"예수금(D+2) {summary.cash:,}원, 주문가능금액 {summary.orderable_cash:,}원, "
            f"총평가금액 {summary.total_value:,}원, RP 평가금액 {summary.rp_value:,}원"
        )
        for h in summary.holdings:
            profit = profit_text(h.value, h.purchase_amount)
            print(
                f"{h.stock_code} {h.name}: 보유 {h.quantity}주, 매도가능 {h.sellable_quantity}주, "
                f"현재가 {h.price:,}원, 평가 {h.value:,}원{profit and ', ' + profit}"
            )
        if total := total_profit_text(summary.holdings):
            print(total)
        return 0
    if command == "buy":
        return report([services.buy.place_buy(args.stock_code, args.amount, new_key())])
    if command == "sell":
        order = services.sell.place_sell(
            args.stock_code, new_key(), quantity=args.quantity, amount=args.amount
        )
        return report([order])
    if command == "orders":
        orders = services.orders.list_orders()
        if not orders:
            print("아직 주문이 없습니다.")
        for order in orders:
            print(f"{order.created_at:%Y-%m-%d %H:%M:%S} {describe_order(order)}")
        return 0
    if command == "fill":
        return report([services.orders.refresh_fill(args.order_id)])
    if command == "cancel":
        return report([services.orders.cancel(args.order_id)])
    if command == "reorder":
        return report([services.orders.reorder(args.order_id)])
    if command == "rebalance":
        return run_rebalance(services, args)
    if command == "plan":
        plan = services.rebalance.notify_plan(RebalanceMode.BUY, args.amount, "매수 계획")
        print(plan_text(plan, "매수 계획"))
        print("알림을 보냈습니다.")
        return 0
    if command == "sell-all":
        return run_sell_all(services, args)
    if command in ("targets", "set-targets"):
        return run_targets(services, args)
    return run_reservations(services, args)


def run_rebalance(services: Services, args: argparse.Namespace) -> int:
    mode = RebalanceMode(args.mode)
    if args.confirm is None:
        plan = services.rebalance.plan(mode, args.amount)
        print(plan_text(plan, "리밸런싱"))
        if not plan.sell_amount and not plan.buy_amount:
            return 0
        amount = f" --amount {args.amount}" if args.amount is not None else ""
        print(
            f"주문하려면: buycycle rebalance --mode {mode.value}{amount} "
            f"--confirm {plan.confirmation}"
        )
        return 0
    result = services.rebalance.place(mode, args.amount, args.confirm, new_key())
    code = report(list(result.orders))
    if result.note:
        print(result.note)
    return code


def run_sell_all(services: Services, args: argparse.Namespace) -> int:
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
    return report(services.sell.place_all(args.confirm, new_key()))


def run_targets(services: Services, args: argparse.Namespace) -> int:
    if args.command == "set-targets":
        weights = services.targets.replace([target_weight(item) for item in args.weights])
        print("목표 비중을 바꿨습니다. 다음 계획(리밸런싱 목록, 계획 알림, 예약 주문)부터 씁니다.")
    else:
        weights = services.targets.weights()
    for target in weights:
        print(f"{target.stock_code}  {target.weight / 100:.2f}% ({target.weight})")
    return 0


def target_weight(item: str) -> TargetWeight:
    code, _, weight = item.partition("=")
    if not weight.isdigit():
        raise TradeError(f"종목코드=비중(만분율 정수) 꼴로 적어 주세요: {item}")
    return TargetWeight(code, int(weight))


def run_reservations(services: Services, args: argparse.Namespace) -> int:
    reservations = services.reservations
    if args.command in ("reserve", "edit-reservation"):
        mode = RebalanceMode(args.mode)
        reservation, plan = (
            reservations.reserve(mode, args.amount, args.date)
            if args.command == "reserve"
            else reservations.edit(args.reservation_id, mode, args.amount, args.date)
        )
        print(plan_text(plan, "지금 시세로 계산한 예상"))
        print(f"{describe_reservation(reservation)}. {PLAN_ALERT_TEXT}, 거래일 오전 주문")
        return 0
    if args.command == "reservations":
        listed = reservations.list_reservations()
        if not listed:
            print("예약이 없습니다.")
        for reservation in listed:
            print(describe_reservation(reservation))
            if reservation.resolutions:
                print(f"  {resolve_hint(reservation.id, reservation.resolutions)}")
        return 0
    if args.command == "runner":
        if args.switch is not None:
            reservations.set_runner(args.switch == "on")
        status = reservations.runner_status()
        print(f"예약 실행기: {'켜짐' if status.enabled else '꺼짐'}")
        if args.switch is None and status.last_run_at is not None:
            print(f"마지막 실행: {status.last_run_at:%Y-%m-%d %H:%M}")
            for line in status.last_run or ["할 일이 없습니다."]:
                print(f"  {line}")
        return 0
    if args.command == "cancel-reservation":
        print(describe_reservation(reservations.cancel(args.reservation_id)))
        return 0
    if args.command == "resolve-reservation":
        print(describe_reservation(reservations.resolve(args.reservation_id, args.resolution)))
        return 0
    for line in reservations.run() or ["할 일이 없습니다."]:
        print(line)
        log.info("run-reservations: %s", line)
    return 0


def report(orders: Sequence[OrderView]) -> int:
    for order in orders:
        print(describe_order(order))
    return 0 if all(order.status != "rejected" for order in orders) else 1


def new_key() -> str:
    return uuid.uuid4().hex
