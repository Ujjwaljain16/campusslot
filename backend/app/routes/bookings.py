import logging
import time
from datetime import UTC, date, datetime, timedelta, timezone, tzinfo
from weakref import WeakKeyDictionary
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import DateTime, and_, cast, func, literal_column, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from ..auth import User, current_user
from ..config import get_settings
from ..db import get_db
from ..metrics import BOOKING_CONFLICTS, BOOKING_OPERATIONS
from ..models import Booking, Room
from ..schemas import (
    BookingCreate,
    BookingRead,
    BookingStats,
    BookingStatus,
    BookingUpdate,
    RecordId,
    RoomUtilisation,
)

router = APIRouter(prefix="/api/bookings", tags=["bookings"], dependencies=[Depends(current_user)])

# SQLSTATEs of PostgreSQL.
EXCLUSION_VIOLATION = "23P01"
FOREIGN_KEY_VIOLATION = "23503"

# Day arithmetic near year 1 or 9999 overflows datetime.
FIRST_DAY = date(1970, 1, 1)
LAST_DAY = date(2999, 12, 31)

# Counting every confirmed booking reads the whole table, and every open browser tab asks for it
# twice a minute.
TOTAL_TTL_S = 30
_totals: WeakKeyDictionary = WeakKeyDictionary()  # database -> (when it was counted, the number)


def caller_zone(
    tz: str | None = Query(
        None, max_length=64, description="The caller's timezone, for example Europe/Berlin"
    ),
    tz_offset_minutes: int = Query(
        0,
        ge=-840,
        le=840,
        description="Minutes the caller is ahead of UTC. Used when tz is not given, and wrong for "
        "part of a day on which the clocks change",
    ),
) -> tzinfo:
    if tz is None:
        return timezone(timedelta(minutes=tz_offset_minutes))
    try:
        return ZoneInfo(tz)
    except (KeyError, ValueError, OSError) as exc:  # OSError: the name of a directory of zones
        raise HTTPException(status_code=422, detail="Unknown timezone") from exc


def _local_hour_utc(day: date, hour: int, zone: tzinfo) -> datetime:
    """A wall clock hour of `day` in the caller's timezone, in UTC. Hour 24 is the next midnight."""
    wall_clock = datetime(day.year, day.month, day.day) + timedelta(hours=hour)
    return wall_clock.replace(tzinfo=zone).astimezone(UTC)


def _overlaps(db: Session, start: datetime, end: datetime):
    """Condition: the booking's period overlaps [start, end). Back-to-back bookings do not.

    On PostgreSQL this uses the range overlap operator, which the GiST indexes (the exclusion
    constraint and ix_bookings_time_range) can answer without reading the whole table. Written
    as two comparisons, the same question matches almost every old row and forces a full scan, so
    the cost grew with the table (docs/engineering/data-scale.md). The bound characters must be
    written into the SQL text, not sent as a parameter, or the planner cannot match the index
    expression.
    SQLite, used for the fast tests, has no range types and keeps the two comparisons.
    """
    if db.get_bind().dialect.name == "postgresql":
        bounds = literal_column("'[)'")
        stored = func.tstzrange(Booking.start_time, Booking.end_time, bounds)
        return stored.op("&&")(func.tstzrange(start, end, bounds))
    return and_(Booking.start_time < end, Booking.end_time > start)


def _contains(db: Session, instant: datetime):
    """Condition: the booking is running at `instant` (it has started and has not yet ended)."""
    if db.get_bind().dialect.name == "postgresql":
        stored = func.tstzrange(Booking.start_time, Booking.end_time, literal_column("'[)'"))
        return stored.op("@>")(cast(instant, DateTime(timezone=True)))
    return and_(Booking.start_time <= instant, Booking.end_time > instant)


def _find_conflict(
    db: Session,
    room_id: int,
    start: datetime,
    end: datetime,
    exclude_id: int | None = None,
) -> Booking | None:
    """Return a confirmed booking that overlaps [start, end), if one exists.

    The comparison is strict on both sides, so back-to-back bookings (one ending exactly when the
    next starts) are allowed.
    """
    stmt = select(Booking).where(
        Booking.room_id == room_id,
        Booking.status == "confirmed",
        _overlaps(db, start, end),
    )
    if exclude_id is not None:
        stmt = stmt.where(Booking.id != exclude_id)
    return db.scalars(stmt.limit(1)).first()


logger = logging.getLogger("campusslot.bookings")


def _conflict_error(conflict: Booking | None, layer: str) -> HTTPException:
    BOOKING_CONFLICTS.labels(layer=layer).inc()
    logger.warning(
        "booking rejected: overlapping slot",
        extra={"layer": layer, "blocking_booking_id": conflict.id if conflict else None},
    )
    detail: dict = {"message": "The room is already booked for part of this time"}
    if conflict is not None:
        detail["conflicting_booking"] = BookingRead.model_validate(conflict).model_dump(mode="json")
    return HTTPException(status_code=409, detail=detail)


def _changed_meanwhile() -> HTTPException:
    return HTTPException(
        status_code=409,
        detail="This booking was changed by someone else in the meantime. Reload it and try again.",
    )


def _commit(
    db: Session,
    payload: BookingCreate | BookingUpdate | None = None,
    exclude_id: int | None = None,
) -> None:
    """Commit, and turn what the database refuses into an answer that explains it. A write that
    takes a time slot gives its payload."""
    try:
        db.commit()
    except StaleDataError as exc:
        db.rollback()
        raise _changed_meanwhile() from exc
    except IntegrityError as exc:
        db.rollback()
        sqlstate = getattr(exc.orig, "sqlstate", None)
        # Layer 2: another request won the race between our check and our write.
        if sqlstate == EXCLUSION_VIOLATION and payload is not None:
            winner = _find_conflict(
                db, payload.room_id, payload.start_time, payload.end_time, exclude_id
            )
            raise _conflict_error(winner, layer="database") from exc
        if sqlstate == FOREIGN_KEY_VIOLATION:
            raise HTTPException(status_code=404, detail="Room not found") from exc
        raise
    _totals.pop(db.get_bind(), None)


def _get_booking_or_404(db: Session, booking_id: int) -> Booking:
    booking = db.get(Booking, booking_id)
    if booking is None:
        raise HTTPException(status_code=404, detail="Booking not found")
    return booking


def _get_own_booking(db: Session, booking_id: int, user: User) -> Booking:
    booking = _get_booking_or_404(db, booking_id)
    if not user.is_admin and booking.owner != user.email:
        raise HTTPException(status_code=403, detail="Only the person who booked can change this")
    return booking


def _total_confirmed(db: Session) -> int:
    counted = _totals.get(db.get_bind())
    if counted is None or time.monotonic() - counted[0] > TOTAL_TTL_S:
        total = db.scalar(
            select(func.count()).select_from(Booking).where(Booking.status == "confirmed")
        )
        counted = (time.monotonic(), total or 0)
        _totals[db.get_bind()] = counted
    return counted[1]


def _require_room(db: Session, room_id: int, *, must_accept_bookings: bool) -> Room:
    room = db.get(Room, room_id)
    if room is None:
        raise HTTPException(status_code=404, detail="Room not found")
    if must_accept_bookings and not room.is_active:
        raise HTTPException(status_code=409, detail="This room is switched off for bookings")
    return room


@router.get("", response_model=list[BookingRead], summary="List bookings")
def list_bookings(
    room_id: RecordId | None = Query(None),
    day: date | None = Query(
        None, ge=FIRST_DAY, le=LAST_DAY, description="Only bookings touching this local day"
    ),
    zone: tzinfo = Depends(caller_zone),
    status: BookingStatus | None = Query(None),
    limit: int = Query(200, ge=1, le=500),
    offset: int = Query(0, ge=0, le=2**31 - 1),
    db: Session = Depends(get_db),
):
    stmt = select(Booking).order_by(Booking.start_time, Booking.id)
    if room_id is not None:
        stmt = stmt.where(Booking.room_id == room_id)
    if status is not None:
        stmt = stmt.where(Booking.status == status)
    if day is not None:
        stmt = stmt.where(
            _overlaps(db, _local_hour_utc(day, 0, zone), _local_hour_utc(day, 24, zone))
        )
    return db.scalars(stmt.limit(limit).offset(offset)).all()


# Declared before "/{booking_id}" so that the word "stats" is never parsed as an id.
@router.get("/stats", response_model=BookingStats, summary="Utilisation for one day")
def booking_stats(
    day: date | None = Query(
        None, ge=FIRST_DAY, le=LAST_DAY, description="Defaults to today in the caller's timezone"
    ),
    zone: tzinfo = Depends(caller_zone),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    now = datetime.now(UTC)
    if day is None:
        day = now.astimezone(zone).date()

    window_start = _local_hour_utc(day, settings.day_open_hour, zone)
    window_end = _local_hour_utc(day, settings.day_close_hour, zone)
    window_minutes = int((window_end - window_start).total_seconds() // 60)

    rooms = db.scalars(select(Room).where(Room.is_active.is_(True)).order_by(Room.name)).all()
    day_bookings = db.scalars(
        select(Booking).where(
            Booking.status == "confirmed",
            _overlaps(db, _local_hour_utc(day, 0, zone), _local_hour_utc(day, 24, zone)),
        )
    ).all()

    booked: dict[int, int] = {room.id: 0 for room in rooms}
    for booking in day_bookings:
        if booking.room_id not in booked:
            continue
        overlap_start = max(booking.start_time, window_start)
        overlap_end = min(booking.end_time, window_end)
        if overlap_end > overlap_start:
            booked[booking.room_id] += int((overlap_end - overlap_start).total_seconds() // 60)

    per_room = [
        RoomUtilisation(
            room_id=room.id,
            name=room.name,
            booked_minutes=booked[room.id],
            utilisation_pct=round(booked[room.id] / window_minutes * 100, 1)
            if window_minutes
            else 0.0,
        )
        for room in rooms
    ]
    average = (
        round(sum(r.utilisation_pct for r in per_room) / len(per_room), 1) if per_room else 0.0
    )
    busiest = max(
        (r for r in per_room if r.booked_minutes > 0), key=lambda r: r.booked_minutes, default=None
    )

    in_use_now = db.scalar(
        select(func.count(func.distinct(Booking.room_id))).where(
            Booking.status == "confirmed", _contains(db, now)
        )
    )

    return BookingStats(
        day=day,
        total_confirmed=_total_confirmed(db),
        day_confirmed=len(day_bookings),
        rooms_in_use_now=in_use_now or 0,
        average_utilisation_pct=average,
        busiest_room=busiest,
        rooms=per_room,
    )


@router.post("", response_model=BookingRead, status_code=201, summary="Create a booking")
def create_booking(
    payload: BookingCreate, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    _require_room(db, payload.room_id, must_accept_bookings=True)

    # Layer 1: friendly application check that explains which booking is in the way.
    conflict = _find_conflict(db, payload.room_id, payload.start_time, payload.end_time)
    if conflict is not None:
        raise _conflict_error(conflict, layer="application")

    booking = Booking(**payload.model_dump(), status="confirmed", owner=user.email)
    db.add(booking)
    _commit(db, payload)
    BOOKING_OPERATIONS.labels(action="created").inc()
    return booking


@router.get("/{booking_id}", response_model=BookingRead, summary="Get one booking")
def get_booking(booking_id: RecordId, db: Session = Depends(get_db)):
    return _get_booking_or_404(db, booking_id)


@router.put("/{booking_id}", response_model=BookingRead, summary="Replace a booking")
def update_booking(
    booking_id: RecordId,
    payload: BookingUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    booking = _get_own_booking(db, booking_id, user)
    if payload.version is not None and payload.version != booking.version:
        raise _changed_meanwhile()
    _require_room(db, payload.room_id, must_accept_bookings=payload.status == "confirmed")

    if payload.status == "confirmed":
        conflict = _find_conflict(
            db, payload.room_id, payload.start_time, payload.end_time, exclude_id=booking.id
        )
        if conflict is not None:
            raise _conflict_error(conflict, layer="application")

    for field, value in payload.model_dump(exclude={"version"}).items():
        setattr(booking, field, value)
    _commit(db, payload, exclude_id=booking_id)
    BOOKING_OPERATIONS.labels(action="updated").inc()
    return booking


@router.post("/{booking_id}/cancel", response_model=BookingRead, summary="Cancel a booking")
def cancel_booking(
    booking_id: RecordId, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    """Changes the status and nothing else. Cancelling a cancelled booking is not an error."""
    booking = _get_own_booking(db, booking_id, user)
    if booking.status != "cancelled":
        booking.status = "cancelled"
        _commit(db)
        BOOKING_OPERATIONS.labels(action="cancelled").inc()
    return booking


@router.delete("/{booking_id}", status_code=204, summary="Delete a booking")
def delete_booking(
    booking_id: RecordId, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    booking = _get_own_booking(db, booking_id, user)
    db.delete(booking)
    _commit(db)
    BOOKING_OPERATIONS.labels(action="deleted").inc()
    return Response(status_code=204)
