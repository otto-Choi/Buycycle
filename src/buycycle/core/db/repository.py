from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from buycycle.core.broker.models import CachedToken, Holding
from buycycle.core.db.models import (
    AccountSnapshotRow,
    CarryEntryRow,
    KisTokenRow,
    OrderRow,
    ReservationRow,
    RunnerSwitchRow,
    SnapshotHoldingRow,
    TargetSetRow,
    TargetWeightRow,
)


def _to_utc_naive(moment: datetime) -> datetime:
    return moment.astimezone(UTC).replace(tzinfo=None)


def _from_utc_naive(moment: datetime) -> datetime:
    return moment.replace(tzinfo=UTC)


class DbTokenStore:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def load(self, mode: str) -> CachedToken | None:
        with self._sessions() as session:
            row = session.get(KisTokenRow, mode)
            if row is None:
                return None
            return CachedToken(row.access_token, _from_utc_naive(row.expires_at_utc))

    def save(self, mode: str, token: CachedToken) -> None:
        with self._sessions.begin() as session:
            session.merge(
                KisTokenRow(
                    mode=mode,
                    access_token=token.access_token,
                    expires_at_utc=_to_utc_naive(token.expires_at),
                )
            )


@dataclass(frozen=True)
class OrderRecord:
    id: int
    request_key: str
    mode: str
    side: str
    stock_code: str
    requested_amount: int | None
    quoted_price: int
    quantity: int
    order_no: str | None
    status: str
    filled_quantity: int
    filled_amount: int
    message: str | None
    created_at: datetime
    updated_at: datetime


def _record(row: OrderRow) -> OrderRecord:
    return OrderRecord(
        id=row.id,
        request_key=row.request_key,
        mode=row.mode,
        side=row.side,
        stock_code=row.stock_code,
        requested_amount=row.requested_amount,
        quoted_price=row.quoted_price,
        quantity=row.quantity,
        order_no=row.order_no,
        status=row.status,
        filled_quantity=row.filled_quantity,
        filled_amount=row.filled_amount,
        message=row.message,
        created_at=_from_utc_naive(row.created_at_utc),
        updated_at=_from_utc_naive(row.updated_at_utc),
    )


class OrderRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def create(
        self,
        *,
        request_key: str,
        mode: str,
        side: str,
        stock_code: str,
        requested_amount: int | None,
        quoted_price: int,
        quantity: int,
        status: str,
        now: datetime,
    ) -> OrderRecord:
        with self._sessions.begin() as session:
            row = OrderRow(
                request_key=request_key,
                mode=mode,
                side=side,
                stock_code=stock_code,
                requested_amount=requested_amount,
                quoted_price=quoted_price,
                quantity=quantity,
                order_no=None,
                status=status,
                filled_quantity=0,
                filled_amount=0,
                message=None,
                created_at_utc=_to_utc_naive(now),
                updated_at_utc=_to_utc_naive(now),
            )
            session.add(row)
            session.flush()
            return _record(row)

    def update(
        self,
        order_id: int,
        *,
        now: datetime,
        status: str | None = None,
        order_no: str | None = None,
        filled_quantity: int | None = None,
        filled_amount: int | None = None,
        message: str | None = None,
    ) -> OrderRecord:
        with self._sessions.begin() as session:
            row = session.get_one(OrderRow, order_id)
            if status is not None:
                row.status = status
            if order_no is not None:
                row.order_no = order_no
            if filled_quantity is not None:
                row.filled_quantity = filled_quantity
            if filled_amount is not None:
                row.filled_amount = filled_amount
            if message is not None:
                row.message = message
            row.updated_at_utc = _to_utc_naive(now)
            session.flush()
            return _record(row)

    def get(self, order_id: int) -> OrderRecord | None:
        with self._sessions() as session:
            row = session.get(OrderRow, order_id)
            return None if row is None else _record(row)

    def find_by_request_key(self, request_key: str) -> OrderRecord | None:
        with self._sessions() as session:
            row = session.scalar(select(OrderRow).where(OrderRow.request_key == request_key))
            return None if row is None else _record(row)

    def find_by_request_key_prefix(self, prefix: str) -> list[OrderRecord]:
        with self._sessions() as session:
            rows = session.scalars(
                select(OrderRow)
                .where(OrderRow.request_key.startswith(prefix, autoescape=True))
                .order_by(OrderRow.id)
            )
            return [_record(row) for row in rows]

    def list_recent(self, limit: int = 50) -> list[OrderRecord]:
        with self._sessions() as session:
            rows = session.scalars(select(OrderRow).order_by(OrderRow.id.desc()).limit(limit))
            return [_record(row) for row in rows]

    def list_created_between(self, start: datetime, end: datetime) -> list[OrderRecord]:
        with self._sessions() as session:
            rows = session.scalars(
                select(OrderRow)
                .where(
                    OrderRow.created_at_utc >= _to_utc_naive(start),
                    OrderRow.created_at_utc < _to_utc_naive(end),
                )
                .order_by(OrderRow.id)
            )
            return [_record(row) for row in rows]

    def list_filled(self) -> list[OrderRecord]:
        with self._sessions() as session:
            rows = session.scalars(
                select(OrderRow).where(OrderRow.filled_quantity > 0).order_by(OrderRow.id)
            )
            return [_record(row) for row in rows]


@dataclass(frozen=True)
class ReservationRecord:
    id: int
    trade_date: date
    mode: str
    amount: int | None
    status: str
    message: str | None
    monthly_key: str | None
    created_at: datetime
    updated_at: datetime


def _reservation(row: ReservationRow) -> ReservationRecord:
    return ReservationRecord(
        id=row.id,
        trade_date=row.trade_date,
        mode=row.mode,
        amount=row.amount,
        status=row.status,
        message=row.message,
        monthly_key=row.monthly_key,
        created_at=_from_utc_naive(row.created_at_utc),
        updated_at=_from_utc_naive(row.updated_at_utc),
    )


@dataclass(frozen=True)
class Carry:
    amount: int
    note: str


class ReservationRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def create(
        self,
        *,
        trade_date: date,
        mode: str,
        amount: int | None,
        status: str,
        now: datetime,
        monthly_key: str | None = None,
        message: str | None = None,
    ) -> ReservationRecord:
        with self._sessions.begin() as session:
            row = ReservationRow(
                trade_date=trade_date,
                mode=mode,
                amount=amount,
                status=status,
                message=message,
                monthly_key=monthly_key,
                created_at_utc=_to_utc_naive(now),
                updated_at_utc=_to_utc_naive(now),
            )
            session.add(row)
            session.flush()
            return _reservation(row)

    def create_monthly(
        self,
        monthly_key: str,
        *,
        trade_date: date,
        mode: str,
        amount: int,
        status: str,
        now: datetime,
        message: str | None = None,
    ) -> ReservationRecord | None:
        try:
            return self.create(
                trade_date=trade_date,
                mode=mode,
                amount=amount,
                status=status,
                now=now,
                monthly_key=monthly_key,
                message=message,
            )
        except IntegrityError:
            return None

    def get(self, reservation_id: int) -> ReservationRecord | None:
        with self._sessions() as session:
            row = session.get(ReservationRow, reservation_id)
            return None if row is None else _reservation(row)

    def list_recent(self, limit: int = 50) -> list[ReservationRecord]:
        with self._sessions() as session:
            rows = session.scalars(
                select(ReservationRow).order_by(ReservationRow.id.desc()).limit(limit)
            )
            return [_reservation(row) for row in rows]

    def latest_monthly_key(self) -> str | None:
        with self._sessions() as session:
            return session.scalar(select(func.max(ReservationRow.monthly_key)))

    def list_with_status(self, statuses: Collection[str]) -> list[ReservationRecord]:
        with self._sessions() as session:
            rows = session.scalars(
                select(ReservationRow)
                .where(ReservationRow.status.in_(statuses))
                .order_by(ReservationRow.trade_date, ReservationRow.id)
            )
            return [_reservation(row) for row in rows]

    def move(
        self,
        reservation_id: int,
        *,
        from_statuses: Collection[str],
        to_status: str,
        now: datetime,
        message: str | None = None,
        trade_date: date | None = None,
        carry: Carry | None = None,
        unchanged_since: datetime | None = None,
    ) -> bool:
        with self._sessions.begin() as session:
            result = session.connection().execute(
                update(ReservationRow)
                .where(
                    ReservationRow.id == reservation_id,
                    ReservationRow.status.in_(from_statuses),
                    *(
                        ()
                        if unchanged_since is None
                        else (ReservationRow.updated_at_utc == _to_utc_naive(unchanged_since),)
                    ),
                )
                .values(
                    status=to_status,
                    updated_at_utc=_to_utc_naive(now),
                    **({} if message is None else {"message": message}),
                    **({} if trade_date is None else {"trade_date": trade_date}),
                )
            )
            if result.rowcount and carry is not None:
                session.add(
                    CarryEntryRow(
                        reservation_id=reservation_id,
                        amount=carry.amount,
                        note=carry.note,
                        created_at_utc=_to_utc_naive(now),
                    )
                )
            return bool(result.rowcount)

    def edit(
        self,
        reservation_id: int,
        *,
        from_statuses: Collection[str],
        to_status: str,
        now: datetime,
        trade_date: date,
        mode: str,
        amount: int | None,
        message: str,
    ) -> bool:
        with self._sessions.begin() as session:
            result = session.connection().execute(
                update(ReservationRow)
                .where(
                    ReservationRow.id == reservation_id,
                    ReservationRow.status.in_(from_statuses),
                )
                .values(
                    status=to_status,
                    trade_date=trade_date,
                    mode=mode,
                    amount=amount,
                    message=message,
                    updated_at_utc=_to_utc_naive(now),
                )
            )
            return bool(result.rowcount)


class CarryRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def balance(self) -> int:
        with self._sessions() as session:
            return int(session.scalar(select(func.sum(CarryEntryRow.amount))) or 0)


@dataclass(frozen=True)
class RunnerRecord:
    enabled: bool
    last_run_at: datetime | None
    last_run_lines: list[str]


class RunnerSwitchRepository:
    def __init__(self, sessions: sessionmaker[Session], default: bool) -> None:
        self._sessions = sessions
        self._default = default

    def get(self) -> RunnerRecord:
        with self._sessions() as session:
            row = session.get(RunnerSwitchRow, 1)
            if row is None:
                return RunnerRecord(self._default, None, [])
            return RunnerRecord(
                row.enabled,
                None if row.last_run_at_utc is None else _from_utc_naive(row.last_run_at_utc),
                row.last_run_text.split("\n") if row.last_run_text else [],
            )

    def enabled(self) -> bool:
        return self.get().enabled

    def set(self, enabled: bool, now: datetime) -> None:
        with self._sessions.begin() as session:
            row = self._row(session, now)
            row.enabled = enabled
            row.changed_at_utc = _to_utc_naive(now)

    def record_run(self, lines: list[str], now: datetime) -> None:
        with self._sessions.begin() as session:
            row = self._row(session, now)
            row.last_run_at_utc = _to_utc_naive(now)
            row.last_run_text = "\n".join(lines)

    def _row(self, session: Session, now: datetime) -> RunnerSwitchRow:
        row = session.get(RunnerSwitchRow, 1)
        if row is None:
            row = RunnerSwitchRow(id=1, enabled=self._default, changed_at_utc=_to_utc_naive(now))
            session.add(row)
        return row


class TargetRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def latest(self) -> dict[str, int]:
        newest = select(func.max(TargetSetRow.id)).scalar_subquery()
        with self._sessions() as session:
            rows = session.execute(
                select(TargetWeightRow.stock_code, TargetWeightRow.weight)
                .where(TargetWeightRow.set_id == newest)
                .order_by(TargetWeightRow.stock_code)
            )
            return {code: weight for code, weight in rows}

    def history(self) -> list[tuple[datetime, frozenset[str]]]:
        with self._sessions() as session:
            rows = session.execute(
                select(TargetSetRow.id, TargetSetRow.saved_at_utc, TargetWeightRow.stock_code)
                .join(TargetWeightRow, TargetWeightRow.set_id == TargetSetRow.id)
                .order_by(TargetSetRow.id)
            )
            sets: dict[int, tuple[datetime, set[str]]] = {}
            for set_id, saved_at, code in rows:
                sets.setdefault(set_id, (_from_utc_naive(saved_at), set()))[1].add(code)
        return [(saved_at, frozenset(codes)) for saved_at, codes in sets.values()]

    def save(self, weights: Mapping[str, int], now: datetime) -> None:
        with self._sessions.begin() as session:
            target_set = TargetSetRow(saved_at_utc=_to_utc_naive(now))
            session.add(target_set)
            session.flush()
            session.add_all(
                TargetWeightRow(set_id=target_set.id, stock_code=code, weight=weight)
                for code, weight in weights.items()
            )


@dataclass(frozen=True)
class AccountSnapshot:
    saved_at: datetime
    holdings: tuple[Holding, ...]
    cash: int
    orderable_cash: int
    total_value: int
    rp_value: int


class AccountSnapshotRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def save(self, snapshot: AccountSnapshot) -> None:
        with self._sessions.begin() as session:
            row = AccountSnapshotRow(
                saved_at_utc=_to_utc_naive(snapshot.saved_at),
                cash=snapshot.cash,
                orderable_cash=snapshot.orderable_cash,
                total_value=snapshot.total_value,
                rp_value=snapshot.rp_value,
            )
            session.add(row)
            session.flush()
            session.add_all(
                SnapshotHoldingRow(
                    snapshot_id=row.id,
                    stock_code=holding.stock_code,
                    name=holding.name,
                    quantity=holding.quantity,
                    sellable_quantity=holding.sellable_quantity,
                    price=holding.price,
                    value=holding.value,
                    purchase_amount=holding.purchase_amount,
                )
                for holding in snapshot.holdings
            )

    def latest(self) -> AccountSnapshot | None:
        with self._sessions() as session:
            row = session.scalar(select(AccountSnapshotRow).order_by(AccountSnapshotRow.id.desc()))
            if row is None:
                return None
            holdings = session.scalars(
                select(SnapshotHoldingRow)
                .where(SnapshotHoldingRow.snapshot_id == row.id)
                .order_by(SnapshotHoldingRow.stock_code)
            )
            return AccountSnapshot(
                saved_at=_from_utc_naive(row.saved_at_utc),
                holdings=tuple(
                    Holding(
                        h.stock_code,
                        h.name,
                        h.quantity,
                        h.sellable_quantity,
                        h.price,
                        h.value,
                        h.purchase_amount,
                    )
                    for h in holdings
                ),
                cash=row.cash,
                orderable_cash=row.orderable_cash,
                total_value=row.total_value,
                rp_value=row.rp_value,
            )

    def names(self) -> dict[str, str]:
        with self._sessions() as session:
            rows = session.execute(
                select(SnapshotHoldingRow.stock_code, SnapshotHoldingRow.name).order_by(
                    SnapshotHoldingRow.snapshot_id
                )
            )
            return {code: name for code, name in rows if name and name != code}
