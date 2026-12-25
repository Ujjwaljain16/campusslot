from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from .config import get_settings

RoomKind = Literal["lab", "classroom", "seminar"]
BookingStatus = Literal["confirmed", "cancelled"]


# The ids are PostgreSQL integers, so a larger number can never exist and must not reach the driver.
RecordId = Annotated[int, Field(ge=1, le=2**31 - 1)]


def _reject_nul(value: str) -> str:
    if "\x00" in value:
        raise ValueError("must not contain NUL characters")
    return value


def _text(max_length: int):
    return Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=max_length),
        AfterValidator(_reject_nul),
    ]


Text80 = _text(80)
Text120 = _text(120)


class RoomBase(BaseModel):
    name: Text80
    building: Text80
    capacity: int = Field(ge=1, le=1000)
    kind: RoomKind
    is_active: bool = True


class RoomCreate(RoomBase):
    pass


class RoomUpdate(RoomBase):
    pass


class RoomRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    building: str
    capacity: int
    kind: RoomKind
    is_active: bool


class BookingBase(BaseModel):
    room_id: RecordId
    purpose: Text120
    booked_by: Text80
    start_time: datetime
    end_time: datetime

    @field_validator("start_time", "end_time")
    @classmethod
    def normalise_to_utc(cls, value: datetime) -> datetime:
        # A timestamp without a zone is interpreted as UTC so comparisons are never ambiguous.
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        try:
            return value.astimezone(UTC)
        except OverflowError as exc:
            raise ValueError("timestamp is out of range") from exc

    @model_validator(mode="after")
    def check_time_range(self) -> "BookingBase":
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")
        # A booking made under an older, longer limit must still be possible to cancel.
        if getattr(self, "status", "confirmed") == "confirmed":
            longest = timedelta(hours=get_settings().max_booking_hours)
            if self.end_time - self.start_time > longest:
                raise ValueError(f"a booking cannot be longer than {longest}")
        return self


class BookingCreate(BookingBase):
    pass


class BookingUpdate(BookingBase):
    status: BookingStatus = "confirmed"
    # The version that the caller has seen. When given, a booking that changed since is not
    # overwritten.
    version: int | None = None


class BookingRead(BaseModel):
    """What is stored. The rules for new bookings are not applied again to existing rows."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    room_id: int
    purpose: str
    booked_by: str
    start_time: datetime
    end_time: datetime
    status: BookingStatus
    created_at: datetime
    version: int


class RoomUtilisation(BaseModel):
    room_id: int
    name: str
    booked_minutes: int
    utilisation_pct: float


class BookingStats(BaseModel):
    day: date
    total_confirmed: int
    day_confirmed: int
    rooms_in_use_now: int
    average_utilisation_pct: float
    busiest_room: RoomUtilisation | None
    rooms: list[RoomUtilisation]
