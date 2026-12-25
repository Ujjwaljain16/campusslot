from collections.abc import Iterator

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings


class Base(DeclarativeBase):
    pass


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None
_tracer_provider = None


def set_tracer_provider(provider) -> None:
    """Tracing is set up before the engine exists (it is created on the first request), so the
    provider is remembered here and the engine is instrumented when it is created."""
    global _tracer_provider
    _tracer_provider = provider


def get_engine() -> Engine:
    """Create the engine lazily so tests and Alembic can configure the environment first."""
    global _engine, _session_factory
    if _engine is None:
        url = get_settings().database_url
        options: dict = {"pool_pre_ping": True}
        if url.startswith("sqlite"):
            options["connect_args"] = {"check_same_thread": False}
        else:
            # Without limits, a database that hangs instead of refusing holds every worker thread.
            options["pool_timeout"] = 5
            # At most 7 per pod, so 10 pods stay under the 100 connections PostgreSQL allows.
            options["pool_size"] = 5
            options["max_overflow"] = 2
            options["connect_args"] = {
                "connect_timeout": 3,
                "tcp_user_timeout": 5000,
                "options": "-c statement_timeout=5000",
            }
        _engine = create_engine(url, **options)
        if _tracer_provider is not None:
            from .tracing import instrument_engine

            instrument_engine(_engine, _tracer_provider)
        _session_factory = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)
    return _engine


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one database session per request."""
    get_engine()
    assert _session_factory is not None
    session = _session_factory()
    try:
        yield session
    finally:
        session.close()
