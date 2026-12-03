import argparse
import sys
import uuid
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path

from buycycle.services.diagnostics import check_connections
from buycycle.services.factory import (
    Components,
    SetupError,
    build_components,
    create_liquidation_service,
    create_rebalance_service,
    create_run_service,
    create_target_service,
    run_lock,
)
from buycycle.services.liquidation import LiquidationError, SellLine
from buycycle.services.lock import LockBusyError
from buycycle.services.messages import mode_header, percent, won
from buycycle.services.rebalance import RebalanceError
from buycycle.services.runs import RunError, RunView
from buycycle.services.targets import TargetError
from buycycle.services.trading_hours import KST


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    handler: Callable[[Components, argparse.Namespace], list[str]] = args.handler
    try:
        parts = build_components()
        lines = handler(parts, args)
        code = 0
    except (
        SetupError,
        RunError,
        TargetError,
        LockBusyError,
        LiquidationError,
        RebalanceError,
    ) as error:
        parts = None
        lines = [f"오류: {error}"]
        code = 1
    _emit(lines, parts)
    return code


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="buycycle", description="Buycycle 작업 명령")
    commands = parser.add_subparsers(required=True, metavar="명령")

    def add(
        name: str, help_text: str, handler: Callable[..., list[str]]
    ) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=help_text)
        sub.set_defaults(handler=handler)
        return sub

    imported = add("import-targets", "목표 비중 CSV를 DB로 가져오기", _import_targets)
    imported.add_argument(
        "--file", type=Path, default=None, help="CSV 경로 (기본 input/targets.csv)"
    )
    add("targets", "현재 목표 비중 보기", _show_targets)
    add("plan", "다음 정기 매수 예상 계획 보기", _plan)
    notify_plan = add("notify-plan", "전 영업일 저녁 계획 알림 (스케줄러용)", _notify_plan)
    run = add("run", "장중 정기·예약 매수 실행 (스케줄러용)", _run)
    for sub in (notify_plan, run):
        sub.add_argument(
            "--month",
            type=_month_arg,
            default=None,
            help="정기 매수를 이 달(YYYY-MM)의 실행으로 처리 (모의 전용, 월 사이클 빠른 검증용)",
        )
    buy = add("buy", "임의 매수 요청", _buy)
    buy.add_argument("amount", type=int, help="매수 금액(원)")
    buy.add_argument("--confirm-large", action="store_true", help="1회 상한을 넘는 금액 확인")
    buy.add_argument("--key", default=None, help="중복 제출 방지 키 (생략하면 새로 만듦)")
    cancel = add("cancel", "임의 매수 예약 취소", _cancel)
    cancel.add_argument("run_id", type=int)
    add("stop", "이번 실행 정지", _stop)
    resolve = add("resolve", "실패-주문 후 실행 확인 처리", _resolve)
    resolve.add_argument("run_id", type=int)
    resolve.add_argument("choice", choices=["carry", "rebuy"], help="carry: 이월, rebuy: 다시 매수")
    add("status", "최근 실행과 이월액 보기", _status)
    add("check", "증권사·알림 연결 확인 (주문하지 않음)", _check)
    sell_all = add("sell-all", "모의 계좌 보유 종목 전량 시장가 매도 (모의 전용)", _sell_all)
    sell_all.add_argument(
        "--confirm",
        default=None,
        help="목록 확인 후 받은 확인 문자열 (예: 069500=10,360750=5). 없으면 목록만 보여 줌",
    )
    rebalance = add(
        "rebalance",
        "목표 비중으로 정리: 많은 종목을 팔고 모자란 종목을 매수 (모의 전용)",
        _rebalance,
    )
    rebalance.add_argument("--all", action="store_true", help="차이분 대신 전량 매도 후 재매수")
    rebalance.add_argument("--yes", action="store_true", help="예상 목록 확인 후 실행 요청")
    return parser


def _month_arg(value: str) -> str:
    try:
        return f"{datetime.strptime(value, '%Y-%m'):%Y-%m}"
    except ValueError as error:
        raise argparse.ArgumentTypeError("YYYY-MM 형식이어야 합니다 (예: 2027-01)") from error


def _import_targets(parts: Components, args: argparse.Namespace) -> list[str]:
    targets = create_target_service(parts).import_csv(args.file)
    return ["목표 비중을 가져왔습니다", *_target_lines(targets)]


def _show_targets(parts: Components, args: argparse.Namespace) -> list[str]:
    targets = create_target_service(parts).current()
    return _target_lines(targets) or ["등록된 목표 비중이 없습니다. import-targets로 가져와 주세요"]


def _plan(parts: Components, args: argparse.Namespace) -> list[str]:
    preview = create_run_service(parts).preview()
    lines = [
        f"{mode_header(parts.settings.trading_mode)} {preview.month} 예상 계획",
        f"투입 금액 {won(preview.budget)} = 월 금액 {won(preview.monthly_amount)} "
        f"+ 이월액 {won(preview.carry)}",
        *preview.lines(),
    ]
    if preview.note:
        lines.append(preview.note)
    return lines


def _notify_plan(parts: Components, args: argparse.Namespace) -> list[str]:
    with run_lock(parts):
        return [create_run_service(parts).notify_plan(args.month)]


def _run(parts: Components, args: argparse.Namespace) -> list[str]:
    with run_lock(parts):
        lines = create_rebalance_service(parts).run_due()
        return [*lines, *create_run_service(parts).run_due(args.month)]


def _buy(parts: Components, args: argparse.Namespace) -> list[str]:
    service = create_run_service(parts)
    run = service.request_manual(args.amount, args.key or uuid.uuid4().hex, args.confirm_large)
    lines = [_run_line(run)]
    today = datetime.now(KST).date()
    if run.status == "reserved" and run.scheduled_on == today:
        try:
            with run_lock(parts):
                lines.extend(service.run_due())
        except LockBusyError:
            lines.append("다른 실행이 끝난 뒤 다음 실행 때 주문합니다")
    return lines


def _cancel(parts: Components, args: argparse.Namespace) -> list[str]:
    return [_run_line(create_run_service(parts).cancel_reservation(args.run_id))]


def _stop(parts: Components, args: argparse.Namespace) -> list[str]:
    runs = create_run_service(parts).request_stop()
    if not runs:
        return ["정지할 실행이 없습니다"]
    return ["정지를 요청했습니다", *(_run_line(run) for run in runs)]


def _resolve(parts: Components, args: argparse.Namespace) -> list[str]:
    return [_run_line(create_run_service(parts).resolve(args.run_id, args.choice))]


def _status(parts: Components, args: argparse.Namespace) -> list[str]:
    service = create_run_service(parts)
    lines = [f"이월액 합계 {won(service.carry_balance())}"]
    lines.extend(_run_line(run) for run in service.list_runs(10))
    return lines


def _check(parts: Components, args: argparse.Namespace) -> list[str]:
    targets = create_target_service(parts).current()
    ok, lines = check_connections(
        parts.broker, parts.notifier, parts.settings.trading_mode, targets
    )
    header = (
        f"{mode_header(parts.settings.trading_mode)} 연결 확인 "
        f"(증권사 {parts.settings.broker}, 알림 {parts.settings.notifier})"
    )
    if not ok:
        raise RunError("\n".join([header, *lines]))
    return [header, *lines]


def _sell_all(parts: Components, args: argparse.Namespace) -> list[str]:
    service = create_liquidation_service(parts)
    if args.confirm is None:
        lines = service.preview()
        if not lines:
            return ["매도할 보유 종목이 없습니다"]
        total = sum(line.value for line in lines)
        code = ",".join(f"{line.stock_code}={line.quantity}" for line in lines)
        return [
            f"{mode_header(parts.settings.trading_mode)} 전량 매도 예정 목록 (아직 주문하지 않음)",
            *(f"- {line.stock_code} {line.quantity}주, 평가 {won(line.value)}" for line in lines),
            f"평가금액 합계 {won(total)}",
            f"진행하려면: uv run buycycle sell-all --confirm {code}",
        ]
    expected = _parse_confirm(args.confirm)
    with run_lock(parts):
        results = service.sell_all(expected)
    return ["전량 매도 주문 결과", *(_sell_line(result) for result in results)]


def _rebalance(parts: Components, args: argparse.Namespace) -> list[str]:
    service = create_rebalance_service(parts)
    method = "all" if args.all else "diff"
    if not args.yes:
        preview = service.preview(method)
        title = "전량 정리" if args.all else "차이 정리"
        return [
            f"{mode_header(parts.settings.trading_mode)} {title} 예상 (아직 주문하지 않음)",
            *preview.summary(),
            "실행 시점 시세로 다시 계산합니다. 진행하려면 같은 명령에 --yes를 붙여 주세요",
        ]
    key = f"rebalance-{method}-{datetime.now(KST):%Y%m%d%H%M}"
    run = service.request(method, key)
    lines = [_run_line(run)]
    if run.status == "reserved" and run.scheduled_on == datetime.now(KST).date():
        try:
            with run_lock(parts):
                lines.extend(service.run_due())
        except LockBusyError:
            lines.append("다른 실행이 끝난 뒤 다음 실행 때 진행합니다")
    return lines


def _parse_confirm(text: str) -> dict[str, int]:
    expected: dict[str, int] = {}
    for part in text.split(","):
        code, _, quantity = part.strip().partition("=")
        if not code or not quantity.isdigit():
            raise LiquidationError("확인 문자열 형식은 종목코드=수량,종목코드=수량 입니다")
        expected[code] = int(quantity)
    return expected


def _sell_line(line: SellLine) -> str:
    if line.order_no:
        return f"- {line.stock_code} {line.quantity}주: 접수 (주문번호 {line.order_no})"
    return f"- {line.stock_code} {line.quantity}주: 실패 ({line.error})"


def _target_lines(targets: dict[str, int]) -> list[str]:
    return [f"- {code}: {percent(weight)}" for code, weight in sorted(targets.items())]


def _run_line(run: RunView) -> str:
    line = (
        f"실행 {run.id}번 [{run.kind_label}] {run.status_label}, 투입 {won(run.budget)}, "
        f"체결 {won(run.spent)}"
    )
    if run.scheduled_on is not None and run.status == "reserved":
        line += f", 예약일 {run.scheduled_on}"
    if run.message:
        line += f" ({run.message})"
    return line


def _emit(lines: list[str], parts: Components | None) -> None:
    text = "\n".join(lines)
    print(text)
    if parts is None:
        return
    log = parts.settings.output_dir / "jobs.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(KST).isoformat(timespec="seconds")
    command = " ".join(sys.argv[1:])
    with log.open("a", encoding="utf-8") as file:
        file.write(f"--- {stamp} {command}\n{text}\n")


if __name__ == "__main__":
    sys.exit(main())
