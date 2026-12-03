import json
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from buycycle.core.db.models import TargetChangeRow, TargetWeightRow
from buycycle.core.db.timeutil import from_utc_naive, to_utc_naive


@dataclass(frozen=True)
class TargetChange:
    id: int
    changed_at: datetime
    source: str
    targets: dict[str, int]


class TargetRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def current(self) -> dict[str, int]:
        with self._sessions() as session:
            rows = session.scalars(select(TargetWeightRow).order_by(TargetWeightRow.stock_code))
            return {row.stock_code: row.weight_bp for row in rows}

    def replace(self, targets: dict[str, int], *, source: str, now: datetime) -> None:
        with self._sessions.begin() as session:
            session.execute(delete(TargetWeightRow))
            for code, weight in sorted(targets.items()):
                session.add(TargetWeightRow(stock_code=code, weight_bp=weight))
            session.add(
                TargetChangeRow(
                    changed_at_utc=to_utc_naive(now),
                    source=source,
                    targets_json=json.dumps(targets, sort_keys=True),
                )
            )

    def history(self, limit: int = 20) -> list[TargetChange]:
        with self._sessions() as session:
            rows = session.scalars(
                select(TargetChangeRow).order_by(TargetChangeRow.id.desc()).limit(limit)
            )
            return [
                TargetChange(
                    id=row.id,
                    changed_at=from_utc_naive(row.changed_at_utc),
                    source=row.source,
                    targets={str(k): int(v) for k, v in json.loads(row.targets_json).items()},
                )
                for row in rows
            ]
