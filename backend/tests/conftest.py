"""Default offline test database. Explicit PostgreSQL opt-in requires a local test DB."""

import os

from sqlalchemy import create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.pool import StaticPool


def pytest_configure() -> None:
    import app.models  # noqa: F401
    from app.core.config import get_settings
    from app.database import session

    cfg = get_settings()
    cfg.app_env = "test"
    cfg.llm_provider = "none"
    cfg.redis_url = "redis://127.0.0.1:56389/0"
    cfg.celery_broker_url = "memory://"
    cfg.celery_result_backend = "cache+memory://"
    cfg.whatsapp_enabled = cfg.email_enabled = cfg.sms_enabled = False
    cfg.razorpay_key_id = cfg.razorpay_key_secret = cfg.razorpay_webhook_secret = ""
    cfg.razorpay_allowed_organization_id = ""
    if os.getenv("COLLECTIQ_TEST_POSTGRES") == "1":
        url = make_url(cfg.resolved_database_url)
        if url.host != "127.0.0.1" or not (url.database or "").startswith("collectiq_test_"):
            raise RuntimeError("Refusing non-isolated test database")
        return
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )

    @event.listens_for(engine, "connect")
    def enable_fk(conn, _) -> None:
        conn.execute("PRAGMA foreign_keys=ON")

    session._engine = engine
    session.Base.metadata.create_all(engine)
