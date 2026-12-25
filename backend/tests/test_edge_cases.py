"""Input at the edges, outdated copies, and days on which the clocks change."""

import pytest
from sqlalchemy import text

from app import schemas
from app.config import Settings
from tests.test_bookings import book, slot

STATS = "/api/bookings/stats"


@pytest.mark.parametrize(
    "path",
    [
        "/api/bookings?day=0001-01-01&tz_offset_minutes=60",
        "/api/bookings?day=9999-12-31",
        f"{STATS}?day=9999-12-31",
        f"/api/bookings?offset={2**63}",
        f"/api/bookings/{2**63}",
        f"/api/rooms/{2**31}",
        "/api/bookings?day=2026-10-06&tz=Nowhere/Land",
        "/api/bookings?day=2026-10-06&tz=America",
        "/api/bookings?day=2026-10-06&tz=../../etc/passwd",
        "/api/bookings?day=2026-10-06&tz=",
    ],
)
def test_impossible_parameters_are_a_422(client, path):
    assert client.get(path).status_code == 422


@pytest.mark.parametrize(
    "change",
    [
        {"purpose": "   "},
        {"purpose": "a\x00b"},
        {"booked_by": "\t"},
        {"room_id": 2**31},
        {
            "start_time": "0001-01-01T00:00:00+05:30",
            "end_time": "0001-01-01T01:00:00+05:30",
        },
    ],
)
def test_impossible_bookings_are_a_422(client, room, change):
    body = {**slot(room["id"], 9, 10), **change}
    assert client.post("/api/bookings", json=body).status_code == 422


def test_a_lower_length_limit_does_not_break_the_bookings_that_exist(client, room, monkeypatch):
    long = book(client, room["id"], 8, 14)
    monkeypatch.setattr(schemas, "get_settings", lambda: Settings(max_booking_hours=4))

    assert client.get(f"/api/bookings/{long['id']}").status_code == 200
    assert client.get("/api/bookings").status_code == 200
    assert client.post("/api/bookings", json=slot(room["id"], 9, 10)).status_code == 409
    assert client.post("/api/bookings", json=slot(room["id"], 14, 20)).status_code == 422
    cancelled = {**slot(room["id"], 8, 14), "status": "cancelled"}
    assert client.put(f"/api/bookings/{long['id']}", json=cancelled).status_code == 200


def test_an_edit_from_an_outdated_copy_is_refused(client, room):
    booking = book(client, room["id"], 9, 10)
    assert booking["version"] == 1
    url = f"/api/bookings/{booking['id']}"
    client.post(f"{url}/cancel")

    # The dialog was opened before the cancellation, and must not bring the booking back.
    stale = {**slot(room["id"], 9, 10), "status": "confirmed", "version": 1}
    assert client.put(url, json=stale).status_code == 409
    assert client.get(url).json()["status"] == "cancelled"

    assert client.put(url, json={**stale, "version": 2}).status_code == 200


def test_cancel_changes_only_the_status_and_can_be_repeated(client, room):
    booking = book(client, room["id"], 9, 10)
    url = f"/api/bookings/{booking['id']}/cancel"
    first = client.post(url)
    assert first.status_code == 200
    assert first.json() == {**booking, "status": "cancelled", "version": 2}
    assert client.post(url).json() == first.json()
    assert client.post("/api/bookings/9999/cancel").status_code == 404


def test_the_total_is_cached_but_follows_changes_made_here(client, room, db_session):
    booking = book(client, room["id"], 9, 10)
    assert client.get(STATS).json()["total_confirmed"] == 1
    # Another pod adds a booking: this one may show the old number for a while.
    db_session.execute(
        text(
            "INSERT INTO bookings (room_id, purpose, booked_by, start_time, end_time, status) "
            "VALUES (1, 'x', 'y', '2026-10-07 09:00', '2026-10-07 10:00', 'confirmed')"
        )
    )
    assert client.get(STATS).json()["total_confirmed"] == 1
    client.post(f"/api/bookings/{booking['id']}/cancel")
    assert client.get(STATS).json()["total_confirmed"] == 1
    client.delete(f"/api/bookings/{booking['id']}")
    book(client, room["id"], 11, 12)
    assert client.get(STATS).json()["total_confirmed"] == 2


def test_a_day_with_a_clock_change_has_23_or_25_hours(client, room):
    """In New York, 1 November 2026 lasts from 04:00 UTC to 05:00 UTC on the next day."""

    def on(day, zone="tz=America/New_York"):
        return client.get(f"/api/bookings?day={day}&{zone}").json()

    body = {
        **slot(room["id"], 9, 10),
        "start_time": "2026-11-02T04:15:00Z",
        "end_time": "2026-11-02T04:45:00Z",
    }
    assert client.post("/api/bookings", json=body).status_code == 201
    assert len(on("2026-11-01")) == 1
    assert on("2026-11-02") == []


def test_opening_hours_follow_the_wall_clock_on_a_clock_change(client, room):
    # 08:00 to 09:00 in New York after the change is 13:00 to 14:00 UTC.
    body = {
        **slot(room["id"], 9, 10),
        "start_time": "2026-11-01T13:00:00Z",
        "end_time": "2026-11-01T14:00:00Z",
    }
    assert client.post("/api/bookings", json=body).status_code == 201
    stats = client.get(f"{STATS}?day=2026-11-01&tz=America/New_York").json()
    assert stats["rooms"][0]["booked_minutes"] == 60
