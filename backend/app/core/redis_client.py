from typing import Any

import redis

from app.core.config import get_settings


def check_redis_health() -> dict[str, Any]:
    """Run an honest live PING against Redis."""
    settings = get_settings()
    try:
        client = redis.Redis.from_url(
            settings.redis_url,
            socket_connect_timeout=2,
            socket_timeout=2,
            decode_responses=True,
        )
        try:
            pong = client.ping()
            if pong is True:
                return {"status": "healthy"}
            return {"status": "unhealthy", "error": "UnexpectedPingResponse"}
        finally:
            client.close()
    except Exception as exc:
        return {"status": "unhealthy", "error": exc.__class__.__name__}
