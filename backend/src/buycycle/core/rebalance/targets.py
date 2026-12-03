import csv
import io

from buycycle.core.rebalance.plan import PlanError, validate_targets


def parse_targets_csv(text: str) -> dict[str, int]:
    reader = csv.reader(io.StringIO(text.lstrip("﻿")))
    targets: dict[str, int] = {}
    for number, row in enumerate(reader, start=1):
        cells = [cell.strip() for cell in row]
        if not cells or not cells[0] or cells[0].startswith("#"):
            continue
        if number == 1 and not cells[0][:1].isdigit():
            continue
        if len(cells) < 2:
            raise PlanError(f"{number}번째 줄에 종목코드와 비중이 모두 있어야 합니다")
        code = cells[0].upper()
        if len(code) != 6:
            raise PlanError(f"{number}번째 줄의 종목코드가 6자리가 아닙니다: {code}")
        try:
            weight = int(cells[1])
        except ValueError as error:
            raise PlanError(
                f"{number}번째 줄의 비중이 정수(만분율)가 아닙니다: {cells[1]}"
            ) from error
        if code in targets:
            raise PlanError(f"{number}번째 줄의 종목코드가 중복되었습니다: {code}")
        targets[code] = weight
    validate_targets(targets)
    return targets
