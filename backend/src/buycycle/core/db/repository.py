from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from buycycle.core.broker.models import CachedToken
from buycycle.core.db.models import BuyOrderRow, KisTokenRow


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
class BuyOrderRecord:
    id: int
    request_key: str
    mode: str
    stock_code: str
    requested_amount: int
    quoted_price: int
    quantity: int
    order_no: str | None
    org_no: str | None
    status: str
    filled_quantity: int
    filled_amount: int
    canceled_quantity: int
    message: str | None
    created_at: datetime
    updated_at: datetime


def _record(row: BuyOrderRow) -> BuyOrderRecord:
    return BuyOrderRecord(
        id=row.id,
        request_key=row.request_key,
        mode=row.mode,
        stock_code=row.stock_code,
        requested_amount=row.requested_amount,
        quoted_price=row.quoted_price,
        quantity=row.quantity,
        order_no=row.order_no,
        org_no=row.org_no,
        status=row.status,
        filled_quantity=row.filled_quantity,
        filled_amount=row.filled_amount,
        canceled_quantity=row.canceled_quantity,
        message=row.message,
        created_at=_from_utc_naive(row.created_at_utc),
        updated_at=_from_utc_naive(row.updated_at_utc),
    )


class BuyOrderRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def create(
        self,
        *,
        request_key: str,
        mode: str,
        stock_code: str,
        requested_amount: int,
        quoted_price: int,
        quantity: int,
        status: str,
        now: datetime,
    ) -> BuyOrderRecord:
        with self._sessions.begin() as session:
            row = BuyOrderRow(
                request_key=request_key,
                mode=mode,
                stock_code=stock_code,
                requested_amount=requested_amount,
                quoted_price=quoted_price,
                quantity=quantity,
                order_no=None,
                org_no=None,
                status=status,
                filled_quantity=0,
                filled_amount=0,
                canceled_quantity=0,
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
        org_no: str | None = None,
        filled_quantity: int | None = None,
        filled_amount: int | None = None,
        canceled_quantity: int | None = None,
        message: str | None = None,
    ) -> BuyOrderRecord:
        with self._sessions.begin() as session:
            row = session.get_one(BuyOrderRow, order_id)
            if status is not None:
                row.status = status
            if order_no is not None:
                row.order_no = order_no
            if org_no is not None:
                row.org_no = org_no
            if canceled_quantity is not None:
                row.canceled_quantity = canceled_quantity
            if filled_quantity is not None:
                row.filled_quantity = filled_quantity
            if filled_amount is not None:
                row.filled_amount = filled_amount
            if message is not None:
                row.message = message
            row.updated_at_utc = _to_utc_naive(now)
            session.flush()
            return _record(row)

    def get(self, order_id: int) -> BuyOrderRecord | None:
        with self._sessions() as session:
            row = session.get(BuyOrderRow, order_id)
            return None if row is None else _record(row)

    def find_by_request_key(self, request_key: str) -> BuyOrderRecord | None:
        with self._sessions() as session:
            row = session.scalar(select(BuyOrderRow).where(BuyOrderRow.request_key == request_key))
            return None if row is None else _record(row)

    def list_recent(self, limit: int = 50) -> list[BuyOrderRecord]:
        with self._sessions() as session:
            rows = session.scalars(select(BuyOrderRow).order_by(BuyOrderRow.id.desc()).limit(limit))
            return [_record(row) for row in rows]
