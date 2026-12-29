import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError

from app.api.v1.router import router as api_v1_router
from app.core.config import get_settings
from app.core.exceptions import CollectIQError
from app.core.logging import configure_logging
from app.core.rate_limit import SlidingWindowRateLimiter
from app.core.redis_client import check_redis_health
from app.database.session import check_database_health

logger = logging.getLogger("collectiq.app")
_sensitive_limiter = SlidingWindowRateLimiter(max_requests=40, window_seconds=60)
_RATE_LIMITED_PATHS = {"/api/v1/auth/login", "/api/v1/auth/register", "/api/v1/public/contact"}


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level)
    logger.info("Starting %s backend (env=%s)", settings.app_name, settings.app_env)
    try:
        yield
    finally:
        from app.database.session import dispose_engine

        dispose_engine()
    logger.info("Shutting down %s backend", settings.app_name)


def create_app() -> FastAPI:
    settings = get_settings()

    app = FastAPI(
        title=f"{settings.app_name} API",
        description=(
            "Predictive receivables intelligence and smart collections platform "
            "for Indian MSMEs. Invoice risk, ledger and cash flow."
        ),
        version="0.1.0",
        docs_url="/docs" if settings.app_env != "production" else None,
        redoc_url="/redoc" if settings.app_env != "production" else None,
        openapi_url="/openapi.json" if settings.app_env != "production" else None,
        lifespan=lifespan,
    )

    def _attach_cors_headers_if_allowed(request: Request, response: Response) -> Response:
        """Ensure allowed origins still receive CORS headers on 429/500/503 responses.

        Starlette invokes ServerErrorMiddleware outside CORSMiddleware, so unhandled 500s
        and early middleware returns otherwise omit Access-Control-Allow-Origin and appear
        in browsers as opaque 'Failed to fetch' errors.
        """
        origin = request.headers.get("origin")
        if origin and origin in settings.cors_origins:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Allow-Credentials"] = "true"
            existing_vary = response.headers.get("Vary", "")
            if "origin" not in existing_vary.lower():
                response.headers["Vary"] = f"{existing_vary}, Origin".strip(", ")
        return response

    @app.middleware("http")
    async def security_and_tracing_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = request_id

        if request.url.path in _RATE_LIMITED_PATHS and settings.app_env != "test":
            client_ip = request.client.host if request.client else "unknown"
            if not _sensitive_limiter.allow(f"{client_ip}:{request.url.path}"):
                limited = JSONResponse(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    content={
                        "error": {
                            "code": "RATE_LIMIT_EXCEEDED",
                            "message": "Too many requests. Please wait a moment and try again.",
                            "details": None,
                            "request_id": request_id,
                        }
                    },
                )
                limited.headers["X-Request-ID"] = request_id
                return _attach_cors_headers_if_allowed(request, limited)

        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if settings.app_env == "production":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response

    # Register CORSMiddleware LAST so Starlette places it OUTSIDE security_and_tracing_middleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Idempotency-Key",
            "X-Request-ID",
            "X-Portal-Token",
        ],
    )

    @app.exception_handler(CollectIQError)
    async def collectiq_error_handler(request: Request, exc: CollectIQError) -> JSONResponse:
        resp = JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                    "request_id": getattr(request.state, "request_id", None),
                }
            },
        )
        return _attach_cors_headers_if_allowed(request, resp)

    @app.exception_handler(HTTPException)
    async def http_error_handler(request: Request, exc: HTTPException) -> JSONResponse:
        resp = JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": f"HTTP_{exc.status_code}",
                    "message": str(exc.detail),
                    "details": None,
                    "request_id": getattr(request.state, "request_id", None),
                }
            },
        )
        return _attach_cors_headers_if_allowed(request, resp)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        resp = JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "VALIDATION_ERROR",
                    "message": "Request validation failed",
                    "details": [{"loc": e["loc"], "type": e["type"]} for e in exc.errors()],
                    "request_id": getattr(request.state, "request_id", None),
                }
            },
        )
        return _attach_cors_headers_if_allowed(request, resp)

    @app.exception_handler(OperationalError)
    async def database_unavailable(request: Request, exc: OperationalError) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        logger.error(
            "Database operational error (request_id=%s): %s",
            request_id,
            type(exc).__name__,
        )
        resp = JSONResponse(
            status_code=503,
            content={
                "error": {
                    "code": "DATABASE_UNAVAILABLE",
                    "message": "Database unavailable. Check PostgreSQL and migrations.",
                    "request_id": request_id,
                }
            },
        )
        return _attach_cors_headers_if_allowed(request, resp)

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        orig = getattr(exc, "orig", None)
        pgcode = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
        if pgcode:
            logger.error(
                "Unhandled error (request_id=%s): %s (sqlstate=%s)",
                request_id,
                exc.__class__.__name__,
                pgcode,
            )
        else:
            logger.error(
                "Unhandled error (request_id=%s): %s",
                request_id,
                exc.__class__.__name__,
            )
        resp = JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": {
                    "code": "INTERNAL_SERVER_ERROR",
                    "message": "An unexpected server error occurred. Please try again shortly.",
                    "details": None,
                    "request_id": request_id,
                }
            },
        )
        return _attach_cors_headers_if_allowed(request, resp)

    @app.get("/live", tags=["system"])
    def liveness_check() -> dict[str, str]:
        """Lightweight liveness probe confirming the API process is responding."""
        return {"status": "alive", "app": settings.app_name}

    @app.get("/health", tags=["system"])
    def health_check() -> JSONResponse:
        """Honest readiness probe reporting live PostgreSQL and Redis status."""
        db_status = check_database_health()
        redis_status = check_redis_health()

        all_healthy = db_status["status"] == "healthy" and redis_status["status"] == "healthy"
        payload: dict[str, Any] = {
            "status": "ok" if all_healthy else "degraded",
            "app": settings.app_name,
            "environment": settings.app_env,
            "timestamp": datetime.now(UTC).isoformat(),
            "dependencies": {
                "database": db_status,
                "redis": redis_status,
            },
        }
        http_status = status.HTTP_200_OK if all_healthy else status.HTTP_503_SERVICE_UNAVAILABLE
        return JSONResponse(status_code=http_status, content=payload)

    app.include_router(api_v1_router, prefix=settings.api_v1_prefix)
    return app


app = create_app()
