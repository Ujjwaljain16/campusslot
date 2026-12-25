import inspect
import socket
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import db
from app.config import Settings
from app.db import get_db
from app.main import app


def test_health_reports_ok(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_reports_ready_when_database_is_reachable(client):
    response = client.get("/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


def test_ready_returns_503_when_database_is_unavailable(client):
    class BrokenSession:
        def execute(self, *args, **kwargs):
            raise OperationalError("SELECT 1", {}, Exception("connection refused"))

        def close(self):
            pass

    def broken_db():
        yield BrokenSession()

    app.dependency_overrides[get_db] = broken_db
    response = client.get("/ready")
    assert response.status_code == 503
    assert response.json()["status"] == "unavailable"


def test_ready_returns_503_until_the_schema_has_been_migrated(client):
    """A reachable but empty database is not ready: the migration Job has not run yet."""
    engine = create_engine("sqlite://", poolclass=StaticPool)
    empty_database = sessionmaker(bind=engine)()

    def empty_db():
        yield empty_database

    app.dependency_overrides[get_db] = empty_db
    response = client.get("/ready")
    assert response.status_code == 503
    assert "not migrated" in response.json()["detail"]


def _set_revision(db_session, revision):
    db_session.execute(text("UPDATE alembic_version SET version_num = :r"), {"r": revision})
    db_session.commit()


def test_ready_returns_503_while_an_older_schema_is_in_place(client, db_session):
    """During an upgrade the tables are there, but the newest migration has not run yet."""
    _set_revision(db_session, "0001")
    response = client.get("/ready")
    assert response.status_code == 503
    assert "not migrated" in response.json()["detail"]


def test_ready_accepts_a_schema_from_a_newer_build(client, db_session):
    """Otherwise a migration would take the old pods out of service, and a rollback would never
    become ready."""
    _set_revision(db_session, "9999")
    assert client.get("/ready").status_code == 200


@pytest.fixture()
def hanging_database(monkeypatch):
    """A server that accepts connections and never answers, like a database host that is stuck."""
    server = socket.create_server(("127.0.0.1", 0))
    url = f"postgresql+psycopg://u:p@127.0.0.1:{server.getsockname()[1]}/x"
    monkeypatch.setattr(db, "get_settings", lambda: Settings(database_url=url))
    monkeypatch.setattr(db, "_engine", None)
    monkeypatch.setattr(db, "_session_factory", None)
    yield
    server.close()


def test_a_hanging_database_is_given_up_after_seconds(hanging_database):
    began = time.monotonic()
    response = TestClient(app).get("/api/rooms")
    assert response.status_code == 503
    assert time.monotonic() - began < 10


def test_probes_and_metrics_do_not_wait_for_a_worker_thread():
    """Requests that wait for a hanging database can hold every worker thread."""
    endpoints = {r.path: r.endpoint for r in app.routes if hasattr(r, "endpoint")}
    assert inspect.iscoroutinefunction(endpoints["/health"])
    assert inspect.iscoroutinefunction(endpoints["/metrics"])


def test_liveness_stays_ok_even_when_database_is_down(client):
    """Liveness must not depend on the database, otherwise Kubernetes would restart healthy pods."""

    def broken_db():
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))
        yield  # pragma: no cover

    app.dependency_overrides[get_db] = broken_db
    assert client.get("/health").status_code == 200


def test_info_exposes_build_metadata(client):
    body = client.get("/api/info").json()
    assert body["name"] == "CampusSlot"
    assert {"version", "git_sha", "environment"} <= body.keys()
    assert body["day_open_hour"] < body["day_close_hour"]


def test_metrics_endpoint_serves_prometheus_text(client):
    response = client.get("/metrics")
    assert response.status_code == 200
    assert "text/plain" in response.headers["content-type"]
    assert "# HELP" in response.text


def test_database_outage_is_a_handled_503_and_is_counted_in_the_metrics(client):
    """An unreachable database must not escape as a bare 500: clients get Retry-After, and the
    availability SLI (which reads the request metrics) sees the failure."""

    def broken_db():
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))
        yield  # pragma: no cover

    app.dependency_overrides[get_db] = broken_db
    response = client.get("/api/rooms")
    assert response.status_code == 503
    assert response.headers["Retry-After"] == "5"

    metrics = client.get("/metrics").text
    counted = [
        line
        for line in metrics.splitlines()
        if line.startswith("http_requests_total") and 'status="5xx"' in line
    ]
    assert any('handler="/api/rooms"' in line for line in counted)
