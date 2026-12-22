"""Database tables. No names, faces or images from the cameras are stored."""
import secrets
from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, ForeignKey, String, TypeDecorator
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def now() -> datetime:
    return datetime.now(timezone.utc)


def token() -> str:
    return secrets.token_urlsafe(9)


class UtcDateTime(TypeDecorator):
    """SQLite drops time zones, so put UTC back when reading."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_result_value(self, value, dialect):
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value


class Base(DeclarativeBase):
    type_annotation_map = {datetime: UtcDateTime}


class Waiter(Base):
    __tablename__ = "waiters"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60))
    section: Mapped[str] = mapped_column(String(4))
    available: Mapped[bool] = mapped_column(default=True)


class DiningTable(Base):
    __tablename__ = "tables"
    id: Mapped[int] = mapped_column(primary_key=True)
    label: Mapped[str] = mapped_column(String(10), unique=True)
    code: Mapped[str] = mapped_column(String(24), unique=True, default=token)
    capacity: Mapped[int]
    section: Mapped[str] = mapped_column(String(4))
    # ready | ordering | dining | finishing | billing | cleaning
    status: Mapped[str] = mapped_column(String(12), default="ready")
    status_since: Mapped[datetime] = mapped_column(default=now)
    people: Mapped[int] = mapped_column(default=0)


class Session(Base):
    """One party's visit to one table. This is the future training data."""

    __tablename__ = "sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    table_id: Mapped[int] = mapped_column(ForeignKey("tables.id"), index=True)
    party_size: Mapped[int]
    source: Mapped[str] = mapped_column(String(10))  # camera | staff
    started_at: Mapped[datetime] = mapped_column(default=now)
    ended_at: Mapped[datetime | None]


class StageEvent(Base):
    """Every table status change, for measuring real stage durations later."""

    __tablename__ = "stage_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    table_id: Mapped[int] = mapped_column(ForeignKey("tables.id"), index=True)
    session_id: Mapped[int | None] = mapped_column(ForeignKey("sessions.id"))
    status: Mapped[str] = mapped_column(String(12))
    source: Mapped[str] = mapped_column(String(10))
    at: Mapped[datetime] = mapped_column(default=now)


class QueueEntry(Base):
    __tablename__ = "queue"
    id: Mapped[int] = mapped_column(primary_key=True)
    token: Mapped[str] = mapped_column(String(24), unique=True, default=token)
    name: Mapped[str] = mapped_column(String(40))
    party_size: Mapped[int]
    # waiting | called | seated | cancelled | no_show
    status: Mapped[str] = mapped_column(String(10), default="waiting", index=True)
    table_id: Mapped[int | None] = mapped_column(ForeignKey("tables.id"))
    joined_at: Mapped[datetime] = mapped_column(default=now)
    called_at: Mapped[datetime | None]
    seated_at: Mapped[datetime | None]
    # What we told the guest when they joined, to score predictions later
    quoted_low: Mapped[int] = mapped_column(default=0)
    quoted_high: Mapped[int] = mapped_column(default=0)


class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[int] = mapped_column(primary_key=True)
    table_id: Mapped[int] = mapped_column(ForeignKey("tables.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # hand_raise | assistance | water | bill
    source: Mapped[str] = mapped_column(String(10))  # camera | customer
    priority: Mapped[str] = mapped_column(String(8))
    confidence: Mapped[float | None]
    # open | acknowledged | resolved | false_alarm
    status: Mapped[str] = mapped_column(String(12), default="open", index=True)
    waiter_id: Mapped[int | None] = mapped_column(ForeignKey("waiters.id"))
    escalation: Mapped[int] = mapped_column(default=0)  # 0 none, 1 backup, 2 manager
    created_at: Mapped[datetime] = mapped_column(default=now)
    acknowledged_at: Mapped[datetime | None]
    closed_at: Mapped[datetime | None]


class Camera(Base):
    __tablename__ = "cameras"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    last_seen: Mapped[datetime] = mapped_column(default=now)


class MenuItem(Base):
    __tablename__ = "menu"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)
    category: Mapped[str] = mapped_column(String(30))
    price: Mapped[int]  # in paise, so money never touches floating point
    veg: Mapped[bool]
    target_min: Mapped[int]  # promised minutes from confirmation to the table
    available: Mapped[bool] = mapped_column(default=True)
    pairs_with: Mapped[list] = mapped_column(JSON, default=list)  # names of other items


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    # Made by the guest's phone, so a repeated tap or retry is not a second order
    client_key: Mapped[str] = mapped_column(String(64), unique=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("sessions.id"), index=True)
    # placed | confirmed | rejected
    status: Mapped[str] = mapped_column(String(10), default="placed", index=True)
    alert_id: Mapped[int | None] = mapped_column(ForeignKey("alerts.id"))
    created_at: Mapped[datetime] = mapped_column(default=now)
    confirmed_at: Mapped[datetime | None]


class OrderItem(Base):
    """One dish line. Name and price are copied so later menu edits change no bill."""

    __tablename__ = "order_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    menu_id: Mapped[int] = mapped_column(ForeignKey("menu.id"))
    name: Mapped[str] = mapped_column(String(60))
    price: Mapped[int]
    qty: Mapped[int]
    note: Mapped[str] = mapped_column(String(120), default="")
    target_min: Mapped[int]
    # placed | queued | preparing | ready | delivered | cancelled
    status: Mapped[str] = mapped_column(String(10), default="placed", index=True)
    due_at: Mapped[datetime | None]
    revised_due_at: Mapped[datetime | None]
    delivered_at: Mapped[datetime | None]
    alert_id: Mapped[int | None] = mapped_column(ForeignKey("alerts.id"))


class Bill(Base):
    """Created when a discount is given or the bill is paid. Totals freeze on payment."""

    __tablename__ = "bills"
    session_id: Mapped[int] = mapped_column(ForeignKey("sessions.id"), primary_key=True)
    discount_percent: Mapped[int] = mapped_column(default=0)
    method: Mapped[str | None] = mapped_column(String(10))  # cash | card | upi
    total: Mapped[int | None]
    paid_at: Mapped[datetime | None]
