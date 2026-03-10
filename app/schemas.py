"""Pydantic schemas for request / response validation."""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


# ── Translation ───────────────────────────────────────────────────────────────

class TranslationBase(BaseModel):
    language: str
    title: Optional[str] = None
    bullet_points: List[str] = Field(default_factory=list)
    description: Optional[str] = None
    search_keywords: List[str] = Field(default_factory=list)
    status: str
    error_message: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class TranslationRead(TranslationBase):
    id: int
    sku_id: int


# ── SKU ───────────────────────────────────────────────────────────────────────

class SKUCreate(BaseModel):
    sku_code: str = Field(..., min_length=1, max_length=128, examples=["SKU-001"])
    name_zh: str = Field(..., min_length=1, max_length=512, examples=["无线蓝牙耳机"])
    description_zh: str = Field(
        ...,
        min_length=10,
        examples=["高品质无线蓝牙耳机，支持主动降噪，续航时间长达30小时，适合运动和日常使用。"],
    )
    category: Optional[str] = Field(None, max_length=256, examples=["Electronics"])
    # Override which languages to translate into (defaults to settings)
    target_languages: Optional[List[str]] = Field(
        None,
        examples=[["en", "ja", "de", "fr"]],
    )


class SKURead(BaseModel):
    id: int
    sku_code: str
    name_zh: str
    description_zh: str
    category: Optional[str]
    status: str
    created_at: datetime
    updated_at: datetime
    translations: List[TranslationRead] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class SKUList(BaseModel):
    total: int
    items: List[SKURead]


# ── Batch Submit ──────────────────────────────────────────────────────────────

class SKUBatchCreate(BaseModel):
    items: List[SKUCreate] = Field(..., min_length=1, max_length=100)


class SKUBatchResult(BaseModel):
    submitted: int
    skus: List[SKURead]


# ── Task status (Celery) ──────────────────────────────────────────────────────

class TaskStatus(BaseModel):
    task_id: str
    status: str
    result: Optional[dict] = None
