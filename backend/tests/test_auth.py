"""Authentication is off by default (every other test runs that way). These switch it on."""

import pytest

from app import auth
from app.config import Settings
from tests.test_bookings import slot

ANA = {"X-Auth-Request-Email": "ana@example.edu"}
BEN = {"X-Auth-Request-Email": "ben@example.edu"}
ADMIN = {"X-Auth-Request-Email": "Admin@Example.edu"}
ROOM = {"name": "Lab B", "building": "Block 1", "capacity": 30, "kind": "lab"}


@pytest.fixture()
def secured(client, room, monkeypatch):
    settings = Settings(auth_enabled=True, auth_admins=" admin@example.edu, ,other@example.edu")
    monkeypatch.setattr(auth, "get_settings", lambda: settings)
    return client


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/rooms"),
        ("GET", "/api/rooms/1"),
        ("GET", "/api/bookings"),
        ("GET", "/api/bookings/stats"),
        ("POST", "/api/bookings"),
        ("POST", "/api/bookings/1/cancel"),
        ("PUT", "/api/bookings/1"),
        ("DELETE", "/api/bookings/1"),
        ("DELETE", "/api/rooms/1"),
    ],
)
@pytest.mark.parametrize("headers", [{}, {"X-Auth-Request-Email": " "}])
def test_nothing_is_readable_or_writable_without_a_sign_in(secured, method, path, headers):
    assert secured.request(method, path, headers=headers, json={}).status_code == 401


def test_the_probes_stay_open(secured):
    assert secured.get("/health").status_code == 200
    assert secured.get("/ready").status_code == 200
    assert secured.get("/metrics").status_code == 200


def test_only_the_owner_or_an_admin_can_change_a_booking(secured, room):
    body = slot(room["id"], 9, 10)
    created = secured.post("/api/bookings", json=body, headers=ANA)
    assert created.status_code == 201
    assert "owner" not in created.json()  # the address is not shown to other people
    url = f"/api/bookings/{created.json()['id']}"

    assert secured.get(url, headers=BEN).status_code == 200
    assert secured.put(url, json=body, headers=BEN).status_code == 403
    assert secured.post(f"{url}/cancel", headers=BEN).status_code == 403
    assert secured.delete(url, headers=BEN).status_code == 403

    assert secured.put(url, json={**body, "purpose": "Moved"}, headers=ANA).status_code == 200
    assert secured.post(f"{url}/cancel", headers=ADMIN).status_code == 200
    assert secured.delete(url, headers=ANA).status_code == 204


def test_a_booking_from_before_the_sign_in_belongs_to_nobody(client, room, monkeypatch):
    booking = client.post("/api/bookings", json=slot(room["id"], 9, 10)).json()
    settings = Settings(auth_enabled=True, auth_admins="admin@example.edu")
    monkeypatch.setattr(auth, "get_settings", lambda: settings)
    url = f"/api/bookings/{booking['id']}"
    assert client.delete(url, headers=ANA).status_code == 403
    assert client.delete(url, headers=ADMIN).status_code == 204


def test_only_an_admin_can_change_rooms(secured, room):
    url = f"/api/rooms/{room['id']}"
    assert secured.post("/api/rooms", json=ROOM, headers=ANA).status_code == 403
    assert secured.put(url, json=ROOM, headers=ANA).status_code == 403
    assert secured.delete(url, headers=ANA).status_code == 403
    assert secured.post("/api/rooms", json=ROOM, headers=ADMIN).status_code == 201
