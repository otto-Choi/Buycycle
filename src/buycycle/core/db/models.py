from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Integer, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class KisTokenRow(Base):
    __tablename__ = "kis_tokens"

    mode: Mapped[str] = mapped_column(String(8), primary_key=True)
    access_token: Mapped[str] = mapped_column(String)
    expires_at_utc: Mapped[datetime] = mapped_column(DateTime)


class OrderRow(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_key: Mapped[str] = mapped_column(String(64), unique=True)
    mode: Mapped[str] = mapped_column(String(8))
    side: Mapped[str] = mapped_column(String(4), server_default="buy")
    stock_code: Mapped[str] = mapped_column(String(12))
    requested_amount: Mapped[int | None] = mapped_column(Integer)
    quoted_price: Mapped[int] = mapped_column(Integer)
    quantity: Mapped[int] = mapped_column(Integer)
    order_no: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(16))
    filled_quantity: Mapped[int] = mapped_column(Integer, default=0)
    filled_amount: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[str | None] = mapped_column(String)
    created_at_utc: Mapped[datetime] = mapped_column(DateTime)
    updated_at_utc: Mapped[datetime] = mapped_column(DateTime)


class ReservationRow(Base):
    __tablename__ = "reservations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trade_date: Mapped[date] = mapped_column(Date)
    mode: Mapped[str] = mapped_column(String(8))
    amount: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16))
    message: Mapped[str | None] = mapped_column(String)
    monthly_key: Mapped[str | None] = mapped_column(String(16), unique=True)
    created_at_utc: Mapped[datetime] = mapped_column(DateTime)
    updated_at_utc: Mapped[datetime] = mapped_column(DateTime)


class CarryEntryRow(Base):
    __tablename__ = "carry_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    reservation_id: Mapped[int] = mapped_column(Integer)
    amount: Mapped[int] = mapped_column(Integer)
    note: Mapped[str] = mapped_column(String)
    created_at_utc: Mapped[datetime] = mapped_column(DateTime)


class RunnerSwitchRow(Base):
    __tablename__ = "runner_switch"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean)
    changed_at_utc: Mapped[datetime] = mapped_column(DateTime)
    last_run_at_utc: Mapped[datetime | None] = mapped_column(DateTime)
    last_run_text: Mapped[str | None] = mapped_column(String)


class TargetSetRow(Base):
    __tablename__ = "target_sets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    saved_at_utc: Mapped[datetime] = mapped_column(DateTime)


class TargetWeightRow(Base):
    __tablename__ = "target_weights"

    set_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    stock_code: Mapped[str] = mapped_column(String(12), primary_key=True)
    weight: Mapped[int] = mapped_column(Integer)


class AccountSnapshotRow(Base):
    __tablename__ = "account_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    saved_at_utc: Mapped[datetime] = mapped_column(DateTime)
    cash: Mapped[int] = mapped_column(Integer)
    orderable_cash: Mapped[int] = mapped_column(Integer)
    total_value: Mapped[int] = mapped_column(Integer)
    rp_value: Mapped[int] = mapped_column(Integer)


class SnapshotHoldingRow(Base):
    __tablename__ = "snapshot_holdings"

    snapshot_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    stock_code: Mapped[str] = mapped_column(String(12), primary_key=True)
    name: Mapped[str] = mapped_column(String)
    quantity: Mapped[int] = mapped_column(Integer)
    sellable_quantity: Mapped[int] = mapped_column(Integer)
    price: Mapped[int] = mapped_column(Integer)
    value: Mapped[int] = mapped_column(Integer)
    purchase_amount: Mapped[int | None] = mapped_column(Integer, nullable=True)
