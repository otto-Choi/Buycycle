import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from buycycle.core.db.models import CarryEntryRow, RunOrderRow, RunRow
from buycycle.core.db.timeutil import from_utc_naive, to_utc_naive


@dataclass(frozen=True)
class RunRecord:
    id: int
    kind: str
    month: str
    request_key: str | None
    mode: str
    status: str
    budget: int
    carry_in: int
    spent: int
    targets: dict[str, int]
    planned: dict[str, int] | None
    plan_notified_on: date | None
    scheduled_on: date | None
    wait_until: datetime | None
    stop_requested_at: datetime | None
    resolution: str | None
    message: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class RunOrderRecord:
    id: int
    run_id: int
    stock_code: str
    attempt: int
    quantity: int
    quoted_price: int
    order_no: str | None
    org_no: str | None
    status: str
    filled_quantity: int
    filled_amount: int
    canceled_quantity: int
    message: str | None
    created_at: datetime

    @property
    def open_quantity(self) -> int:
        return max(self.quantity - self.filled_quantity - self.canceled_quantity, 0)


@dataclass(frozen=True)
class CarryEntry:
    id: int
    run_id: int | None
    amount: int
    reason: str
    created_at: datetime


class DuplicateRunError(Exception):
    pass


def _int_map(text: str | None) -> dict[str, int] | None:
    if text is None:
        return None
    return {str(key): int(value) for key, value in json.loads(text).items()}


def _optional_utc(moment: datetime | None) -> datetime | None:
    return None if moment is None else from_utc_naive(moment)


def _run(row: RunRow) -> RunRecord:
    return RunRecord(
        id=row.id,
        kind=row.kind,
        month=row.month,
        request_key=row.request_key,
        mode=row.mode,
        status=row.status,
        budget=row.budget,
        carry_in=row.carry_in,
        spent=row.spent,
        targets=_int_map(row.targets_json) or {},
        planned=_int_map(row.planned_json),
        plan_notified_on=row.plan_notified_on,
        scheduled_on=row.scheduled_on,
        wait_until=_optional_utc(row.wait_until_utc),
        stop_requested_at=_optional_utc(row.stop_requested_at_utc),
        resolution=row.resolution,
        message=row.message,
        created_at=from_utc_naive(row.created_at_utc),
        updated_at=from_utc_naive(row.updated_at_utc),
    )


def _order(row: RunOrderRow) -> RunOrderRecord:
    return RunOrderRecord(
        id=row.id,
        run_id=row.run_id,
        stock_code=row.stock_code,
        attempt=row.attempt,
        quantity=row.quantity,
        quoted_price=row.quoted_price,
        order_no=row.order_no,
        org_no=row.org_no,
        status=row.status,
        filled_quantity=row.filled_quantity,
        filled_amount=row.filled_amount,
        canceled_quantity=row.canceled_quantity,
        message=row.message,
        created_at=from_utc_naive(row.created_at_utc),
    )


class RunRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def create(
        self,
        *,
        kind: str,
        month: str,
        mode: str,
        status: str,
        budget: int,
        carry_in: int,
        targets: dict[str, int],
        now: datetime,
        active_key: str | None = None,
        request_key: str | None = None,
        scheduled_on: date | None = None,
    ) -> RunRecord:
        try:
            with self._sessions.begin() as session:
                row = RunRow(
                    kind=kind,
                    month=month,
                    active_key=active_key,
                    request_key=request_key,
                    mode=mode,
                    status=status,
                    budget=budget,
                    carry_in=carry_in,
                    spent=0,
                    targets_json=json.dumps(targets, sort_keys=True),
                    planned_json=None,
                    plan_notified_on=None,
                    scheduled_on=scheduled_on,
                    wait_until_utc=None,
                    stop_requested_at_utc=None,
                    resolution=None,
                    message=None,
                    created_at_utc=to_utc_naive(now),
                    updated_at_utc=to_utc_naive(now),
                )
                session.add(row)
                session.flush()
                return _run(row)
        except IntegrityError as error:
            raise DuplicateRunError(str(error.orig)) from error

    def get(self, run_id: int) -> RunRecord | None:
        with self._sessions() as session:
            row = session.get(RunRow, run_id)
            return None if row is None else _run(row)

    def find_by_request_key(self, request_key: str) -> RunRecord | None:
        with self._sessions() as session:
            row = session.scalar(select(RunRow).where(RunRow.request_key == request_key))
            return None if row is None else _run(row)

    def find_active(self, active_key: str) -> RunRecord | None:
        with self._sessions() as session:
            row = session.scalar(select(RunRow).where(RunRow.active_key == active_key))
            return None if row is None else _run(row)

    def list_month(self, kind: str, month: str) -> list[RunRecord]:
        with self._sessions() as session:
            rows = session.scalars(
                select(RunRow).where(RunRow.kind == kind, RunRow.month == month).order_by(RunRow.id)
            )
            return [_run(row) for row in rows]

    def list_by_status(self, statuses: Iterable[str], kind: str | None = None) -> list[RunRecord]:
        query = select(RunRow).where(RunRow.status.in_(list(statuses)))
        if kind is not None:
            query = query.where(RunRow.kind == kind)
        with self._sessions() as session:
            return [_run(row) for row in session.scalars(query.order_by(RunRow.id))]

    def list_recent(self, limit: int = 50) -> list[RunRecord]:
        with self._sessions() as session:
            rows = session.scalars(select(RunRow).order_by(RunRow.id.desc()).limit(limit))
            return [_run(row) for row in rows]

    def claim(
        self, run_id: int, from_statuses: Iterable[str], to_status: str, now: datetime
    ) -> bool:
        with self._sessions.begin() as session:
            result = session.execute(
                update(RunRow)
                .where(RunRow.id == run_id, RunRow.status.in_(list(from_statuses)))
                .values(status=to_status, updated_at_utc=to_utc_naive(now))
            )
            return bool(getattr(result, "rowcount", 0))

    def update(self, run_id: int, *, now: datetime, **fields: object) -> RunRecord:
        with self._sessions.begin() as session:
            row = session.get_one(RunRow, run_id)
            for name, value in fields.items():
                if name in {"targets", "planned"}:
                    setattr(row, f"{name}_json", None if value is None else json.dumps(value))
                elif name in {"wait_until", "stop_requested_at"}:
                    moment = value if isinstance(value, datetime) else None
                    setattr(row, f"{name}_utc", None if moment is None else to_utc_naive(moment))
                else:
                    setattr(row, name, value)
            row.updated_at_utc = to_utc_naive(now)
            session.flush()
            return _run(row)

    def add_order(
        self,
        *,
        run_id: int,
        stock_code: str,
        attempt: int,
        quantity: int,
        quoted_price: int,
        status: str,
        now: datetime,
    ) -> RunOrderRecord:
        with self._sessions.begin() as session:
            row = RunOrderRow(
                run_id=run_id,
                stock_code=stock_code,
                attempt=attempt,
                quantity=quantity,
                quoted_price=quoted_price,
                order_no=None,
                org_no=None,
                status=status,
                filled_quantity=0,
                filled_amount=0,
                canceled_quantity=0,
                message=None,
                created_at_utc=to_utc_naive(now),
                updated_at_utc=to_utc_naive(now),
            )
            session.add(row)
            session.flush()
            return _order(row)

    def update_order(self, order_id: int, *, now: datetime, **fields: object) -> RunOrderRecord:
        with self._sessions.begin() as session:
            row = session.get_one(RunOrderRow, order_id)
            for name, value in fields.items():
                setattr(row, name, value)
            row.updated_at_utc = to_utc_naive(now)
            session.flush()
            return _order(row)

    def orders(self, run_id: int) -> list[RunOrderRecord]:
        with self._sessions() as session:
            rows = session.scalars(
                select(RunOrderRow).where(RunOrderRow.run_id == run_id).order_by(RunOrderRow.id)
            )
            return [_order(row) for row in rows]

    def add_carry(self, *, run_id: int | None, amount: int, reason: str, now: datetime) -> None:
        with self._sessions.begin() as session:
            session.add(
                CarryEntryRow(
                    run_id=run_id, amount=amount, reason=reason, created_at_utc=to_utc_naive(now)
                )
            )

    def carry_balance(self) -> int:
        with self._sessions() as session:
            total = session.scalar(select(func.coalesce(func.sum(CarryEntryRow.amount), 0)))
            return int(total or 0)

    def carry_entries(self, limit: int = 50) -> list[CarryEntry]:
        with self._sessions() as session:
            rows = session.scalars(
                select(CarryEntryRow).order_by(CarryEntryRow.id.desc()).limit(limit)
            )
            return [
                CarryEntry(
                    row.id, row.run_id, row.amount, row.reason, from_utc_naive(row.created_at_utc)
                )
                for row in rows
            ]
