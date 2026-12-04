import csv
from pathlib import Path

from buycycle.core.rebalance.quantity import WEIGHT_SCALE
from buycycle.services.orders import STOCK_CODE_PATTERN, TradeError

CODE_COLUMN = "종목코드"
WEIGHT_COLUMN = "비중"


def load_targets(path: Path) -> dict[str, int]:
    if not path.exists():
        raise TradeError(
            f"{path}가 없습니다. 같은 폴더의 targets.example.csv처럼 "
            f"{CODE_COLUMN},{WEIGHT_COLUMN}(만분율, 합계 {WEIGHT_SCALE}) 열로 만들어 주세요"
        )
    targets: dict[str, int] = {}
    with path.open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            code = (row.get(CODE_COLUMN) or "").strip()
            weight = (row.get(WEIGHT_COLUMN) or "").strip()
            if not STOCK_CODE_PATTERN.match(code) or not weight.isdigit():
                raise TradeError(f"{path}: 잘못된 줄입니다 {row}")
            if code in targets:
                raise TradeError(f"{path}: {code}가 두 번 있습니다")
            targets[code] = int(weight)
    if sum(targets.values()) != WEIGHT_SCALE:
        raise TradeError(f"{path}: 비중 합계가 {WEIGHT_SCALE}이 아닙니다 ({sum(targets.values())})")
    return targets
