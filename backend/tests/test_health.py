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
