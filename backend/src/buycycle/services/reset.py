from collections.abc import Callable

from buycycle.services.liquidation import LiquidationError, LiquidationService
from buycycle.services.messages import won
from buycycle.services.runs import RunError, RunService

SELL_CHECK_ATTEMPTS = 30
SELL_CHECK_SECONDS = 30
CASH_USE_PERCENT = 99


def reset_paper_account(
    liquidation: LiquidationService,
    runs: RunService,
    expected: dict[str, int],
    request_key: str,
    sleep: Callable[[float], None],
) -> list[str]:
    lines: list[str] = []
    try:
        if expected:
            sold = liquidation.sell_all(expected)
            failed = [line for line in sold if line.order_no is None]
            if failed:
                raise LiquidationError(
                    "일부 매도가 실패해 매수하지 않았습니다: "
                    + ", ".join(f"{line.stock_code}({line.error})" for line in failed)
                )
            lines.append(f"{len(sold)}종목 매도 주문 접수")
            if not liquidation.wait_until_sold(
                set(expected), sleep, SELL_CHECK_ATTEMPTS, SELL_CHECK_SECONDS
            ):
                raise LiquidationError("15분 안에 매도 체결이 확인되지 않아 매수하지 않았습니다")
            lines.append("매도 체결 확인")
        preview = runs.preview()
        code = preview.plan.items[0].stock_code
        cash = liquidation.orderable_cash(code)
        monthly = 0 if preview.note else preview.budget
        amount = (cash - monthly) * CASH_USE_PERCENT // 100
        if amount <= 0:
            raise LiquidationError(f"주문가능금액 {won(cash)}으로는 정리 매수를 할 수 없습니다")
        lines.append(
            f"주문가능금액 {won(cash)}: 이번 달 정기 매수 {won(monthly)} 뒤 "
            f"{won(amount)}을 임의 매수로 목표 비중 매수"
        )
        runs.request_manual(amount, request_key, confirm_large=True)
        lines.extend(runs.run_due())
    except (LiquidationError, RunError) as error:
        liquidation.notify("계좌 정리 매수를 멈췄습니다", [*lines, str(error)])
        raise
    return lines
