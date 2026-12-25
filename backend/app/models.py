from datetime import UTC, datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    func,
)
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from .db import Base

ROOM_KINDS = ("lab", "classroom", "seminar")
BOOKING_STATUSES = ("confirmed", "cancelled")


class UTCDateTime(TypeDecorator):
    """Always store UTC and always return timezone-aware UTC.

    PostgreSQL keeps the zone natively; SQLite (used by the fast tests) does not, so this
    type makes both engines behave identically.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


class Room(Base):
    __tablename__ = "rooms"
    __table_args__ = (
        CheckConstraint("capacity > 0", name="ck_rooms_capacity_positive"),
        CheckConstraint("kind IN ('lab', 'classroom', 'seminar')", name="ck_rooms_kind"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    building: Mapped[str] = mapped_column(String(80), nullable=False)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)

    # The foreign key refuses to delete a room with bookings. Without "all", SQLAlchemy would first
    # try to detach the bookings from the room.
    bookings: Mapped[list["Booking"]] = relationship(back_populates="room", passive_deletes="all")


class Booking(Base):
    __tablename__ = "bookings"
    __table_args__ = (
        CheckConstraint("end_time > start_time", name="ck_bookings_end_after_start"),
        CheckConstraint("status IN ('confirmed', 'cancelled')", name="ck_bookings_status"),
        Index("ix_bookings_room_start", "room_id", "start_time"),
        Index("ix_bookings_start_time", "start_time"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    room_id: Mapped[int] = mapped_column(
        ForeignKey("rooms.id", ondelete="RESTRICT"), nullable=False
    )
    purpose: Mapped[str] = mapped_column(String(120), nullable=False)
    booked_by: Mapped[str] = mapped_column(String(80), nullable=False)
    start_time: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    end_time: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="confirmed", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime, server_default=func.now(), nullable=False
    )

    # Counted up by SQLAlchemy on every change. A write from an outdated copy matches no row.
    version: Mapped[int] = mapped_column(Integer, server_default="1", nullable=False)
    # The signed-in person who made the booking. Empty while authentication is off.
    owner: Mapped[str | None] = mapped_column(String(254))

    room: Mapped[Room] = relationship(back_populates="bookings")

    __mapper_args__ = {"version_id_col": version}
