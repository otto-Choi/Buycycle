import csv
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from buycycle.core.db.repository import TargetRepository
from buycycle.core.rebalance.quantity import WEIGHT_SCALE
from buycycle.services.orders import STOCK_CODE_PATTERN, TradeError, now_kst
from buycycle.services.trading_hours import KST

CODE_COLUMN = "종목코드"
WEIGHT_COLUMN = "비중"


@dataclass(frozen=True)
class TargetWeight:
    stock_code: str
    weight: int


class TargetService:
    def __init__(
        self,
        repository: TargetRepository,
        csv_path: Path,
        now: Callable[[], datetime] = now_kst,
    ) -> None:
        self._repository = repository
        self._csv_path = csv_path
        self._now = now

    def current(self) -> dict[str, int]:
        saved = self._repository.latest()
        if saved:
            return saved
        imported = _load_csv(self._csv_path)
        self._repository.save(imported, self._now())
        return imported

    def weights(self) -> list[TargetWeight]:
        return [TargetWeight(code, weight) for code, weight in self.current().items()]

    def targeted_since(self) -> dict[str, date]:
        history = self._repository.history()
        if not history:
            return {}
        since = {}
        for code in history[-1][1]:
            first = len(history) - 1
            while first > 0 and code in history[first - 1][1]:
                first -= 1
            if first:
                since[code] = history[first][0].astimezone(KST).date()
        return since

    def replace(self, weights: Iterable[TargetWeight]) -> list[TargetWeight]:
        self._repository.save(_checked((w.stock_code, w.weight) for w in weights), self._now())
        return self.weights()


def _checked(pairs: Iterable[tuple[str, int]]) -> dict[str, int]:
    targets: dict[str, int] = {}
    for code, weight in pairs:
        if not STOCK_CODE_PATTERN.fullmatch(code):
            raise TradeError(f"종목코드는 6자리로 적어 주세요 (예: 069500): '{code}'")
        if weight <= 0:
            raise TradeError(f"{code}의 비중은 0보다 커야 합니다")
        if code in targets:
            raise TradeError(f"{code}가 두 번 있습니다")
        targets[code] = weight
    total = sum(targets.values())
    if total != WEIGHT_SCALE:
        raise TradeError(f"비중 합계가 100%({WEIGHT_SCALE})가 아닙니다 ({total})")
    return dict(sorted(targets.items()))


def _load_csv(path: Path) -> dict[str, int]:
    if not path.exists():
        raise TradeError(
            "목표 비중이 없습니다. 화면 '목표 비중'이나 buycycle set-targets로 정해 주세요. "
            f"처음 한 번은 {path}를 가져옵니다(같은 폴더의 targets.example.csv처럼 "
            f"{CODE_COLUMN},{WEIGHT_COLUMN} 열, 만분율 합계 {WEIGHT_SCALE})"
        )
    with path.open(encoding="utf-8-sig", newline="") as file:
        rows = [
            ((row.get(CODE_COLUMN) or "").strip(), (row.get(WEIGHT_COLUMN) or "").strip())
            for row in csv.DictReader(file)
        ]
    try:
        if bad := [weight for _, weight in rows if not weight.isdigit()]:
            raise TradeError(f"비중은 만분율 정수로 적어 주세요: {bad}")
        return _checked((code, int(weight)) for code, weight in rows)
    except TradeError as error:
        raise TradeError(f"{path}: {error}") from error
