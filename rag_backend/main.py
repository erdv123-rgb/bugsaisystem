from contextlib import asynccontextmanager
import asyncio
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from rag_backend.api.routes import get_vector_store_service, router as rag_router
from rag_backend.database.postgres import SessionLocal
from rag_backend.config.settings import get_settings
from rag_backend.services.audit import run_cleanup_daily

logger = logging.getLogger(__name__)

INTERNAL_ERROR_MESSAGE = (
    "Something went wrong on the server. Please try again, "
    "or contact the administrator if the problem continues."
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    problems = settings.startup_problems()
    if problems:
        raise RuntimeError("Refusing to start: " + " ".join(problems))
    if not settings.api_key:
        logger.warning("API_KEY is not set: API-key protection is disabled (development only).")
    if not settings.auth_secret_key:
        logger.warning("AUTH_SECRET_KEY is not set: sessions end on every restart (development only).")
    google_values = (settings.google_client_id, settings.google_client_secret, settings.google_redirect_uri)
    if any(google_values) and not all(google_values):
        logger.warning(
            "Google sign-in is disabled: set GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET and "
            "GOOGLE_REDIRECT_URI together."
        )
    # Audit entries older than AUDIT_RETENTION_DAYS and ended sessions: at start, then daily.
    cleanup = asyncio.create_task(run_cleanup_daily(SessionLocal))
    try:
        yield
    finally:
        cleanup.cancel()


app = FastAPI(title="Construction System API", version="1.0.0", lifespan=lifespan)

# Browsers never call this API directly: the Next.js server proxies every request
# server-to-server, where CORS does not apply. CORS is therefore only enabled when
# CORS_ORIGINS is explicitly set, and then only for the listed origins.
settings = get_settings()
if settings.cors_origin_list:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type", "X-API-Key"],
    )

app.include_router(rag_router)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    """Return validation errors without echoing the submitted values (e.g. passwords)."""
    errors = []
    for error in exc.errors():
        message = str(error.get("msg", "Invalid value."))
        errors.append(
            {
                "loc": [str(part) for part in error.get("loc", ())],
                "msg": message.removeprefix("Value error, "),
                "type": str(error.get("type", "value_error")),
            }
        )
    return JSONResponse(status_code=422, content={"detail": errors})


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Log unexpected errors and return a generic message without internal details."""
    logger.error(
        "Unhandled error on %s %s", request.method, request.url.path,
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    return JSONResponse(status_code=500, content={"detail": INTERNAL_ERROR_MESSAGE})


@app.get("/health")
async def health() -> JSONResponse:
    """Report whether PostgreSQL and Qdrant are reachable (no connection details)."""
    database = "ok"
    try:
        async with SessionLocal() as session:
            await session.execute(text("SELECT 1"))
    except Exception:
        logger.warning("Health check: PostgreSQL is unavailable", exc_info=True)
        database = "unavailable"

    vector_store = "ok"
    try:
        await asyncio.to_thread(get_vector_store_service().ping)
    except Exception:
        logger.warning("Health check: Qdrant is unavailable", exc_info=True)
        vector_store = "unavailable"

    healthy = database == "ok" and vector_store == "ok"
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={
            "status": "healthy" if healthy else "unhealthy",
            "database": database,
            "vector_store": vector_store,
        },
    )
