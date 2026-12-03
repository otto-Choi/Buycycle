from collections.abc import Mapping, Sequence

from buycycle.core.broker.models import Holding
from buycycle.core.rebalance.plan import Plan

MODE_LABELS = {"paper": "모의투자", "live": "실전투자"}


def mode_header(mode: str) -> str:
    return f"[{MODE_LABELS.get(mode, mode)}]"


def won(amount: int) -> str:
    return f"{amount:,}원"


def percent(basis_points: int) -> str:
    return f"{basis_points / 100:.2f}%"


def compose(mode: str, title: str, lines: list[str]) -> str:
    return "\n".join([f"{mode_header(mode)} {title}", *lines])


def plan_lines(
    plan: Plan,
    *,
    excluded: Mapping[str, str] | None = None,
    off_target: Sequence[Holding] = (),
    missed_streaks: Mapping[str, int] | None = None,
) -> list[str]:
    lines = []
    for item in plan.items:
        if item.target_bp == 0 and item.stock_code not in (excluded or {}):
            continue
        if item.excluded:
            reason = (excluded or {}).get(item.stock_code, "시세 없음")
            lines.append(f"- {item.stock_code}: 제외 ({reason})")
            continue
        lines.append(
            f"- {item.stock_code}: {item.quantity}주 {won(item.cost)} | "
            f"현재 {percent(item.current_bp)} → 예상 {percent(item.expected_bp)} "
            f"(목표 {percent(item.target_bp)})"
        )
    lines.append(f"예상 매수 합계 {won(plan.total_cost)}, 남는 금액 {won(plan.leftover)}")
    if off_target:
        names = ", ".join(f"{h.stock_code} {won(h.value)}" for h in off_target)
        lines.append(f"목표 밖 보유: {names}")
    streaks = {code: months for code, months in (missed_streaks or {}).items() if months >= 2}
    if streaks:
        names = ", ".join(f"{code} {months}회" for code, months in sorted(streaks.items()))
        lines.append(f"연속 미매수: {names}")
    return lines
