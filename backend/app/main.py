import asyncio
import logging
import random
import time

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse, Response
from opentelemetry import trace
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from prometheus_fastapi_instrumentator import Instrumentator
from sqlalchemy import text
from sqlalchemy.exc import InterfaceError, OperationalError, SQLAlchemyError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db, set_tracer_provider
from .logging_config import configure_logging
from .routes import bookings, rooms
from .schema_version import is_migrated
from .tracing import setup_tracing

settings = get_settings()
configure_logging(settings.log_level)
logger = logging.getLogger("campusslot")

# Probe and metrics requests would drown out real traffic in the logs.
QUIET_PATHS = {"/health", "/ready", "/metrics"}


def create_app() -> FastAPI:
    app = FastAPI(
        title="CampusSlot API",
        version=settings.app_version,
        description="Room and laboratory slot booking for a university campus. "
        "Overlapping bookings for the same room are rejected with 409 Conflict.",
    )

    faults_allowed = settings.app_env != "production"
    if settings.fault_error_rate or settings.fault_latency_ms:
        if faults_allowed:
            logger.warning(
                "fault injection is ON: %.0f percent errors, %d ms extra latency",
                settings.fault_error_rate * 100,
                settings.fault_latency_ms,
            )
        else:
            logger.error("FAULT_* settings are ignored because APP_ENV is production")

    @app.middleware("http")
    async def inject_faults(request: Request, call_next):
        # The probes are never touched. That is the point: the pod stays Ready while it is bad,
        # so only the request metrics can tell, which is what a canary analysis reads.
        if faults_allowed and request.url.path not in QUIET_PATHS:
            if settings.fault_latency_ms:
                await asyncio.sleep(settings.fault_latency_ms / 1000)
            # A drill needs a random share of failures, not an unpredictable secret.
            if settings.fault_error_rate and random.random() < settings.fault_error_rate:  # nosec B311
                return JSONResponse(status_code=500, content={"detail": "injected fault"})
        return await call_next(request)

    @app.middleware("http")
    async def log_requests(request: Request, call_next):
        started = time.perf_counter()

        def log_line(level: int, status: int) -> None:
            if request.url.path in QUIET_PATHS:
                return
            logger.log(
                level,
                "request",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status": status,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                },
            )

        try:
            response = await call_next(request)
        except Exception:
            # The server turns it into a 500 further out, where there is no request line any more.
            log_line(logging.ERROR, 500)
            raise
        log_line(logging.INFO, response.status_code)
        # The trace of this request, so that a user, a log line or a support ticket can quote it.
        span_context = trace.get_current_span().get_span_context()
        if span_context.is_valid:
            response.headers["X-Trace-Id"] = format(span_context.trace_id, "032x")
        return response

    # A database that cannot be reached is a known failure, not a bug. A handled 503 tells clients
    # to retry, and the availability SLI counts it like every other 5xx.
    @app.exception_handler(OperationalError)
    @app.exception_handler(InterfaceError)
    @app.exception_handler(PoolTimeoutError)
    async def database_unavailable(request: Request, exc: Exception) -> JSONResponse:
        logger.error("database unavailable: %s", exc.__class__.__name__)
        return JSONResponse(
            status_code=503,
            content={"detail": "database unavailable, retry shortly"},
            headers={"Retry-After": "5"},
        )

    app.include_router(rooms.router)
    app.include_router(bookings.router)

    @app.get("/", tags=["meta"], summary="Service banner")
    def root() -> dict:
        return {
            "service": "campusslot-api",
            "docs": "/docs",
            "health": "/health",
            "ready": "/ready",
        }

    @app.get("/health", tags=["meta"], summary="Liveness: the process is up")
    async def health() -> dict:
        # async, so that it never waits for a worker thread. A hanging database can hold all of
        # them, and a liveness probe that waits with them would restart healthy pods.
        return {"status": "ok"}

    @app.get("/ready", tags=["meta"], summary="Readiness: the database is reachable and migrated")
    def ready(db: Session = Depends(get_db)):
        try:
            db.execute(text("SELECT 1"))
            migrated = is_migrated(db)
        except SQLAlchemyError as exc:
            logger.warning("readiness check failed: %s", exc.__class__.__name__)
            return JSONResponse(
                status_code=503,
                content={"status": "unavailable", "detail": "database unreachable"},
            )
        if not migrated:
            # Traffic must not arrive before the migration Job has finished.
            return JSONResponse(
                status_code=503,
                content={"status": "unavailable", "detail": "database schema is not migrated yet"},
            )
        return {"status": "ready"}

    @app.get("/api/info", tags=["meta"], summary="Running build information")
    def info() -> dict:
        return {
            "name": "CampusSlot",
            "version": settings.app_version,
            "git_sha": settings.git_sha,
            "environment": settings.app_env,
            "day_open_hour": settings.day_open_hour,
            "day_close_hour": settings.day_close_hour,
        }

    # Tracing is off unless an OTLP endpoint is configured. The engine is created later, on the
    # first request, so the provider is handed to the database module.
    provider = setup_tracing(app, settings)
    if provider is not None:
        set_tracer_provider(provider)

    # Probes and the metrics endpoint are excluded so request-rate panels show real user traffic.
    Instrumentator(excluded_handlers=["/metrics", "/health", "/ready"]).instrument(app)

    # async for the same reason as /health: the metrics matter most while the database hangs.
    @app.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})

    return app


app = create_app()
