"""Shared test configuration.

Tests never touch the real database: every test gets a fresh in-memory SQLite database,
injected through FastAPI's dependency override. The PostgreSQL integration tests
(marker "postgres") use a separate, throw-away database supplied by POSTGRES_TEST_URL.
"""

import os

# Must be set before the application module is imported so it never reads a real DATABASE_URL.
os.environ["DATABASE_URL"] = "sqlite://"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.db import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.schema_version import known_revisions  # noqa: E402


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        connection.execute(
            text("INSERT INTO alembic_version VALUES (:head)"), {"head": known_revisions()[0]}
        )
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def client(db_session):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def room(client):
    response = client.post(
        "/api/rooms",
        json={"name": "Lab A", "building": "Block 1", "capacity": 30, "kind": "lab"},
    )
    assert response.status_code == 201, response.text
    return response.json()
