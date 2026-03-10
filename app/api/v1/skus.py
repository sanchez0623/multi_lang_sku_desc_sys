"""SKU REST endpoints.

POST   /api/v1/skus            – submit one SKU for translation
POST   /api/v1/skus/batch      – submit up to 100 SKUs at once
GET    /api/v1/skus             – list all SKUs (paginated)
GET    /api/v1/skus/{sku_code} – get one SKU with all translations
POST   /api/v1/skus/{sku_code}/retranslate  – retry failed/all translations
GET    /api/v1/tasks/{task_id} – query Celery task status
"""

from __future__ import annotations

import logging
from typing import List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import SKU, Translation
from app.schemas import (
    SKUBatchCreate,
    SKUBatchResult,
    SKUCreate,
    SKUList,
    SKURead,
    TaskStatus,
    TranslationRead,
)
from app.services.translation import TranslationService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/skus", tags=["SKUs"])


# ── Helpers ───────────────────────────────────────────────────────────────────

def _dispatch_translations(
    *,
    sku: SKU,
    languages: List[str],
    db: Session,
    background_tasks: Optional[BackgroundTasks] = None,
) -> None:
    """Create Translation placeholder rows and dispatch translation jobs.

    When ``settings.USE_CELERY=True``: dispatches Celery tasks (requires Redis).
    Otherwise: uses FastAPI BackgroundTasks — works with zero extra services.
    """
    for language in languages:
        # Upsert placeholder so the status is immediately visible
        existing = (
            db.query(Translation)
            .filter_by(sku_id=sku.id, language=language)
            .first()
        )
        if existing is None:
            db.add(Translation(sku_id=sku.id, language=language, status="pending"))
    db.commit()

    if settings.USE_CELERY:
        from app.workers.tasks import translate_sku_language  # lazy import
        for language in languages:
            kwargs = dict(
                sku_id=sku.id,
                name_zh=sku.name_zh,
                description_zh=sku.description_zh,
                category=sku.category,
                language=language,
            )
            translate_sku_language.apply_async(kwargs=kwargs)
    else:
        # BackgroundTasks path: run translations after the HTTP response is sent.
        # Each language gets its own background job so they run sequentially
        # within the same worker process (no Redis required).
        from app.workers.tasks import translate_sku_language  # lazy import
        for language in languages:
            kwargs = dict(
                sku_id=sku.id,
                name_zh=sku.name_zh,
                description_zh=sku.description_zh,
                category=sku.category,
                language=language,
            )
            if background_tasks is not None:
                # Run inside FastAPI's background task runner (after response)
                background_tasks.add_task(translate_sku_language, **kwargs)
            else:
                # Synchronous fallback (e.g. called from retranslate with no BG task)
                translate_sku_language(**kwargs)

    sku.status = "processing"
    db.commit()


def _sku_read(sku: SKU) -> SKURead:
    """Convert ORM SKU (with loaded translations) to Pydantic schema."""
    translations = []
    for t in sku.translations:
        translations.append(
            TranslationRead(
                id=t.id,
                sku_id=t.sku_id,
                language=t.language,
                title=t.title,
                bullet_points=t.bullet_points,
                description=t.description,
                search_keywords=t.search_keywords,
                status=t.status,
                error_message=t.error_message,
                created_at=t.created_at,
                updated_at=t.updated_at,
            )
        )
    return SKURead(
        id=sku.id,
        sku_code=sku.sku_code,
        name_zh=sku.name_zh,
        description_zh=sku.description_zh,
        category=sku.category,
        status=sku.status,
        created_at=sku.created_at,
        updated_at=sku.updated_at,
        translations=translations,
    )


# ── POST /api/v1/skus ─────────────────────────────────────────────────────────

@router.post(
    "",
    response_model=SKURead,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Submit a SKU for multi-language translation",
)
def create_sku(
    payload: SKUCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """Accept a Chinese product description and dispatch async translation jobs.

    - If the SKU code already exists the existing record is returned as-is.
    - Target languages default to ``TARGET_LANGUAGES`` env variable.
    """
    # Idempotency: return existing SKU if already present
    existing = db.query(SKU).filter_by(sku_code=payload.sku_code).first()
    if existing:
        return _sku_read(existing)

    sku = SKU(
        sku_code=payload.sku_code,
        name_zh=payload.name_zh,
        description_zh=payload.description_zh,
        category=payload.category,
        status="pending",
    )
    db.add(sku)
    db.commit()
    db.refresh(sku)

    languages = payload.target_languages or settings.target_languages_list
    _dispatch_translations(sku=sku, languages=languages, db=db, background_tasks=background_tasks)

    db.refresh(sku)
    return _sku_read(sku)


# ── POST /api/v1/skus/batch ───────────────────────────────────────────────────

@router.post(
    "/batch",
    response_model=SKUBatchResult,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Submit multiple SKUs for translation (max 100 per request)",
)
def create_skus_batch(
    payload: SKUBatchCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    results: List[SKURead] = []
    for item in payload.items:
        existing = db.query(SKU).filter_by(sku_code=item.sku_code).first()
        if existing:
            results.append(_sku_read(existing))
            continue

        sku = SKU(
            sku_code=item.sku_code,
            name_zh=item.name_zh,
            description_zh=item.description_zh,
            category=item.category,
            status="pending",
        )
        db.add(sku)
        db.commit()
        db.refresh(sku)

        languages = item.target_languages or settings.target_languages_list
        _dispatch_translations(sku=sku, languages=languages, db=db, background_tasks=background_tasks)

        db.refresh(sku)
        results.append(_sku_read(sku))

    return SKUBatchResult(submitted=len(results), skus=results)


# ── GET /api/v1/skus ─────────────────────────────────────────────────────────

@router.get(
    "",
    response_model=SKUList,
    summary="List all SKUs with pagination",
)
def list_skus(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status_filter: Optional[str] = Query(None, alias="status"),
    db: Session = Depends(get_db),
):
    query = db.query(SKU)
    if status_filter:
        query = query.filter(SKU.status == status_filter)
    total = query.count()
    skus = query.offset((page - 1) * page_size).limit(page_size).all()
    return SKUList(total=total, items=[_sku_read(s) for s in skus])


# ── GET /api/v1/skus/{sku_code} ───────────────────────────────────────────────

@router.get(
    "/{sku_code}",
    response_model=SKURead,
    summary="Get a SKU with all its translations",
)
def get_sku(sku_code: str, db: Session = Depends(get_db)):
    sku = db.query(SKU).filter_by(sku_code=sku_code).first()
    if sku is None:
        raise HTTPException(status_code=404, detail=f"SKU '{sku_code}' not found")
    return _sku_read(sku)


# ── POST /api/v1/skus/{sku_code}/retranslate ──────────────────────────────────

@router.post(
    "/{sku_code}/retranslate",
    response_model=SKURead,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Retry failed (or all) translations for a SKU",
)
def retranslate_sku(
    sku_code: str,
    background_tasks: BackgroundTasks,
    failed_only: bool = Query(True, description="Retry only failed translations"),
    languages: Optional[List[str]] = Query(None, description="Specific languages to retry"),
    db: Session = Depends(get_db),
):
    sku = db.query(SKU).filter_by(sku_code=sku_code).first()
    if sku is None:
        raise HTTPException(status_code=404, detail=f"SKU '{sku_code}' not found")

    if languages:
        target_langs = languages
    elif failed_only:
        target_langs = [t.language for t in sku.translations if t.status == "failed"]
    else:
        target_langs = [t.language for t in sku.translations]

    if not target_langs:
        return _sku_read(sku)

    # Reset statuses to pending for retried translations
    for t in sku.translations:
        if t.language in target_langs:
            t.status = "pending"
            t.error_message = None
    db.commit()

    _dispatch_translations(sku=sku, languages=target_langs, db=db, background_tasks=background_tasks)

    db.refresh(sku)
    return _sku_read(sku)


# ── Task status router (separate prefix) ──────────────────────────────────────

task_router = APIRouter(prefix="/api/v1/tasks", tags=["Tasks"])


@task_router.get(
    "/{task_id}",
    response_model=TaskStatus,
    summary="Query Celery task status",
)
def get_task_status(task_id: str):
    from app.workers.celery_app import celery_app

    result = celery_app.AsyncResult(task_id)
    return TaskStatus(
        task_id=task_id,
        status=result.state,
        result=result.result if result.ready() else None,
    )
