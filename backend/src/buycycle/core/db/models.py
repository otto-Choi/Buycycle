from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class KisTokenRow(Base):
    __tablename__ = "kis_tokens"

    mode: Mapped[str] = mapped_column(String(8), primary_key=True)
    access_token: Mapped[str] = mapped_column(String)
    expires_at_utc: Mapped[datetime] = mapped_column(DateTime)


class BuyOrderRow(Base):
    __tablename__ = "buy_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_key: Mapped[str] = mapped_column(String(64), unique=True)
    mode: Mapped[str] = mapped_column(String(8))
    stock_code: Mapped[str] = mapped_column(String(12))
    requested_amount: Mapped[int] = mapped_column(Integer)
    quoted_price: Mapped[int] = mapped_column(Integer)
    quantity: Mapped[int] = mapped_column(Integer)
    order_no: Mapped[str | None] = mapped_column(String(20))
    org_no: Mapped[str | None] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(16))
    filled_quantity: Mapped[int] = mapped_column(Integer, default=0)
    filled_amount: Mapped[int] = mapped_column(Integer, default=0)
    canceled_quantity: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[str | None] = mapped_column(String)
    created_at_utc: Mapped[datetime] = mapped_column(DateTime)
    updated_at_utc: Mapped[datetime] = mapped_column(DateTime)


class TargetWeightRow(Base):
    __tablename__ = "target_weights"

    stock_code: Mapped[str] = mapped_column(String(12), primary_key=True)
    weight_bp: Mapped[int] = mapped_column(Integer)


class TargetChangeRow(Base):
    __tablename__ = "target_changes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    changed_at_utc: Mapped[datetime] = mapped_column(DateTime)
    source: Mapped[str] = mapped_column(String(16))
    targets_json: Mapped[str] = mapped_column(String)


class RunRow(Base):
    __tablename__ = "runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(8))
    month: Mapped[str] = mapped_column(String(7))
    active_key: Mapped[str | None] = mapped_column(String(32), unique=True)
    request_key: Mapped[str | None] = mapped_column(String(64), unique=True)
    mode: Mapped[str] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(16))
    budget: Mapped[int] = mapped_column(Integer)
    carry_in: Mapped[int] = mapped_column(Integer)
    spent: Mapped[int] = mapped_column(Integer, default=0)
    targets_json: Mapped[str] = mapped_column(String)
    planned_json: Mapped[str | None] = mapped_column(String)
    plan_notified_on: Mapped[date | None] = mapped_column(Date)
    scheduled_on: Mapped[date | None] = mapped_column(Date)
    wait_until_utc: Mapped[datetime | None] = mapped_column(DateTime)
    stop_requested_at_utc: Mapped[datetime | None] = mapped_column(DateTime)
    resolution: Mapped[str | None] = mapped_column(String(8))
    message: Mapped[str | None] = mapped_column(String)
    created_at_utc: Mapped[datetime] = mapped_column(DateTime)
    updated_at_utc: Mapped[datetime] = mapped_column(DateTime)


class RunOrderRow(Base):
    __tablename__ = "run_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id"), index=True)
    stock_code: Mapped[str] = mapped_column(String(12))
    attempt: Mapped[int] = mapped_column(Integer)
    quantity: Mapped[int] = mapped_column(Integer)
    quoted_price: Mapped[int] = mapped_column(Integer)
    order_no: Mapped[str | None] = mapped_column(String(20))
    org_no: Mapped[str | None] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(16))
    filled_quantity: Mapped[int] = mapped_column(Integer, default=0)
    filled_amount: Mapped[int] = mapped_column(Integer, default=0)
    canceled_quantity: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[str | None] = mapped_column(String)
    created_at_utc: Mapped[datetime] = mapped_column(DateTime)
    updated_at_utc: Mapped[datetime] = mapped_column(DateTime)


class CarryEntryRow(Base):
    __tablename__ = "carry_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id"))
    amount: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String)
    created_at_utc: Mapped[datetime] = mapped_column(DateTime)
