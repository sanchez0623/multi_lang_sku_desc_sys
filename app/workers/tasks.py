"""Celery tasks for asynchronous translation processing.

Each translation job (one SKU × one language) is a separate task so that:
  - Tasks are distributed across worker processes/machines.
  - Each language translation can be retried independently.
  - Progress is visible per language in Flower.

The worker uses its own database session (separate from the API server).
"""

from __future__ import annotations

import logging

from celery import shared_task

from app.database import SessionLocal
from app.services.translation import TranslationService

logger = logging.getLogger(__name__)


@shared_task(
    bind=True,
    name="app.workers.tasks.translate_sku_language",
    max_retries=3,
    default_retry_delay=30,
    acks_late=True,
)
def translate_sku_language(
    self,
    *,
    sku_id: int,
    name_zh: str,
    description_zh: str,
    category: str | None,
    language: str,
) -> dict:
    """Translate a single SKU into one target language.

    Args:
        sku_id:         Primary key of the SKU row.
        name_zh:        Chinese product name.
        description_zh: Chinese product description.
        category:       Optional product category string.
        language:       BCP-47 language code (e.g. "en", "ja").

    Returns:
        A dict with ``{"sku_id": ..., "language": ..., "status": ...}``.
    """
    logger.info("Starting translation: sku_id=%s lang=%s", sku_id, language)

    db = SessionLocal()
    try:
        service = TranslationService()
        service.translate_and_save(
            db=db,
            sku_id=sku_id,
            name_zh=name_zh,
            description_zh=description_zh,
            category=category,
            language=language,
        )
    except Exception as exc:
        logger.exception("Task error: sku_id=%s lang=%s", sku_id, language)
        try:
            # Celery retry with exponential back-off (only available in Celery context)
            raise self.retry(exc=exc) from exc
        except AttributeError:
            # Called directly (not via Celery) — just propagate the exception
            raise exc
    finally:
        db.close()

    return {"sku_id": sku_id, "language": language, "status": "dispatched"}
