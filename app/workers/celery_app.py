"""Celery application factory.

The Celery app is the single source of truth for task routing, result
backend configuration, and serialisation.  Both the API server and the
worker process import from this module.
"""

from __future__ import annotations

from celery import Celery

from app.config import settings

celery_app = Celery(
    "sku_translations",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    # Serialisation
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    # Timezone
    timezone="UTC",
    enable_utc=True,
    # Task routing — all translation tasks go to the dedicated queue
    task_default_queue="translations",
    task_routes={"app.workers.tasks.translate_sku_language": {"queue": "translations"}},
    # Retry / acknowledgement
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    # Testing: run tasks synchronously inside the calling process
    task_always_eager=settings.CELERY_TASK_ALWAYS_EAGER,
    task_eager_propagates=True,
    # Result expiry (1 week)
    result_expires=604800,
)
