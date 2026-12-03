from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from buycycle.core.db.targets import TargetChange, TargetRepository
from buycycle.core.rebalance.plan import PlanError, validate_targets
from buycycle.core.rebalance.targets import parse_targets_csv
from buycycle.services.trading_hours import KST


class TargetError(Exception):
    pass


def _now_kst() -> datetime:
    return datetime.now(KST)


class TargetService:
    def __init__(
        self,
        targets: TargetRepository,
        csv_path: Path,
        now: Callable[[], datetime] = _now_kst,
    ) -> None:
        self._targets = targets
        self.csv_path = csv_path
        self._now = now

    def current(self) -> dict[str, int]:
        return self._targets.current()

    def import_csv(self, path: Path | None = None) -> dict[str, int]:
        source = path or self.csv_path
        if not source.exists():
            raise TargetError(
                f"{source} 파일이 없습니다. '종목코드,비중(만분율)' 형식으로 만들어 주세요"
            )
        try:
            targets = parse_targets_csv(source.read_text(encoding="utf-8"))
        except PlanError as error:
            raise TargetError(str(error)) from error
        self._targets.replace(targets, source="csv", now=self._now())
        return targets

    def save(self, targets: dict[str, int]) -> dict[str, int]:
        cleaned = {code.strip().upper(): weight for code, weight in targets.items() if code.strip()}
        if any(len(code) != 6 for code in cleaned):
            raise TargetError("종목코드는 6자리로 입력해 주세요")
        try:
            validate_targets(cleaned)
        except PlanError as error:
            raise TargetError(str(error)) from error
        if cleaned == self.current():
            return cleaned
        self._targets.replace(cleaned, source="screen", now=self._now())
        return cleaned

    def history(self, limit: int = 20) -> list[TargetChange]:
        return self._targets.history(limit)
