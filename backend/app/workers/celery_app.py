from uuid import UUID

from celery import Celery
from sqlalchemy.exc import OperationalError

from app.core.config import get_settings
from app.database.session import get_session_factory
from app.services.collection_review import review_task

settings = get_settings()

celery_app = Celery(
    "collectiq",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone=settings.default_timezone,
    enable_utc=True,
    task_track_started=True,
)


@celery_app.task(
    name="collectiq.review_collection",
    autoretry_for=(OperationalError,),
    retry_backoff=True,
    retry_jitter=True,
    max_retries=3,
    acks_late=True,
)
def review_collection(organization_id: str, task_id: str, approval_id: str) -> str:
    with get_session_factory()() as db:
        return review_task(db, UUID(organization_id), UUID(task_id), UUID(approval_id))
