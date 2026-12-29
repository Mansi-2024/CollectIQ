from unittest.mock import patch

import httpx
import pytest

from app.main import app


@pytest.mark.asyncio
async def test_liveness_and_security_headers() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/live")
    assert response.status_code == 200
    assert response.json()["status"] == "alive"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"


@pytest.mark.asyncio
async def test_api_v1_meta() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/meta")
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "CollectIQ"
    assert body["api_version"] == "v1"
    assert body["timezone"] == "Asia/Kolkata"
    assert "x-request-id" in response.headers


@pytest.mark.asyncio
async def test_health_reports_degraded_when_dependencies_down() -> None:
    transport = httpx.ASGITransport(app=app)
    with (
        patch(
            "app.main.check_database_health",
            return_value={"status": "unhealthy", "error": "OperationalError"},
        ),
        patch(
            "app.main.check_redis_health",
            return_value={"status": "unhealthy", "error": "ConnectionError"},
        ),
    ):
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/health")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["dependencies"]["database"]["status"] == "unhealthy"
    assert body["dependencies"]["redis"]["status"] == "unhealthy"


@pytest.mark.asyncio
async def test_health_reports_ok_when_dependencies_healthy() -> None:
    transport = httpx.ASGITransport(app=app)
    with (
        patch(
            "app.main.check_database_health",
            return_value={"status": "healthy", "version": "PostgreSQL 17"},
        ),
        patch("app.main.check_redis_health", return_value={"status": "healthy"}),
    ):
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["dependencies"]["database"]["status"] == "healthy"
    assert body["dependencies"]["redis"]["status"] == "healthy"


def test_database_url_driver_normalization() -> None:
    from app.core.config import Settings

    s1 = Settings(database_url="postgres://u:p@host:5432/db")
    assert s1.resolved_database_url == "postgresql+psycopg://u:p@host:5432/db"
    s2 = Settings(database_url="postgresql://u:p@host:5432/db")
    assert s2.resolved_database_url == "postgresql+psycopg://u:p@host:5432/db"
    s3 = Settings(database_url="postgresql+psycopg://u:p@host:5432/db")
    assert s3.resolved_database_url == "postgresql+psycopg://u:p@host:5432/db"


@pytest.mark.asyncio
async def test_cors_headers_present_on_500_503_and_429_for_allowed_origin_only() -> None:
    from app.core.config import get_settings
    from app.main import _sensitive_limiter

    cfg = get_settings()
    orig_origins = cfg.allowed_origins
    orig_env = cfg.app_env
    allowed = "https://collect-iq-six.vercel.app"
    evil = "https://evil.example.com"
    try:
        cfg.allowed_origins = f"{allowed},http://127.0.0.1:5173"
        from app.main import create_app

        test_app = create_app()

        @test_app.get("/_boom500")
        def _boom500() -> None:
            raise RuntimeError("boom")

        @test_app.get("/_boom503")
        def _boom503() -> None:
            from sqlalchemy.exc import OperationalError

            raise OperationalError("SELECT 1", {}, Exception("db down"))

        transport = httpx.ASGITransport(app=test_app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r_ok = await client.get("/_boom500", headers={"Origin": allowed})
            assert r_ok.status_code == 500
            assert r_ok.headers.get("access-control-allow-origin") == allowed
            assert r_ok.headers.get("access-control-allow-credentials") == "true"

            r_503 = await client.get("/_boom503", headers={"Origin": allowed})
            assert r_503.status_code == 503
            assert r_503.headers.get("access-control-allow-origin") == allowed

            r_evil = await client.get("/_boom500", headers={"Origin": evil})
            assert r_evil.status_code == 500
            assert "access-control-allow-origin" not in r_evil.headers

            # Force 429 inside security_and_tracing_middleware
            cfg.app_env = "production"
            with patch.object(_sensitive_limiter, "allow", return_value=False):
                r_429 = await client.post(
                    "/api/v1/auth/register",
                    json={},
                    headers={"Origin": allowed},
                )
            assert r_429.status_code == 429
            assert r_429.headers.get("access-control-allow-origin") == allowed
    finally:
        cfg.allowed_origins = orig_origins
        cfg.app_env = orig_env

