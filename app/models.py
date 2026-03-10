"""SQLAlchemy ORM models.

Two tables:
  - skus          : one row per SKU, stores the original Chinese description.
  - translations  : one row per (sku, language), stores the generated listing.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class SKU(Base):
    __tablename__ = "skus"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    sku_code: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    name_zh: Mapped[str] = mapped_column(String(512), nullable=False)
    description_zh: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(256), nullable=True)
    # overall status: pending | processing | completed | failed
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    translations: Mapped[list[Translation]] = relationship(
        "Translation", back_populates="sku", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<SKU sku_code={self.sku_code!r} status={self.status!r}>"


class Translation(Base):
    __tablename__ = "translations"
    __table_args__ = (UniqueConstraint("sku_id", "language", name="uq_sku_language"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    sku_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("skus.id", ondelete="CASCADE"), nullable=False, index=True
    )
    language: Mapped[str] = mapped_column(String(8), nullable=False)  # e.g. "en"

    # Generated listing fields
    title: Mapped[str | None] = mapped_column(String(512))
    _bullet_points: Mapped[str | None] = mapped_column("bullet_points", Text)
    description: Mapped[str | None] = mapped_column(Text)
    _search_keywords: Mapped[str | None] = mapped_column("search_keywords", Text)

    # pending | processing | completed | failed
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    sku: Mapped[SKU] = relationship("SKU", back_populates="translations")

    # ── JSON helpers ──────────────────────────────────────────────────────────

    @property
    def bullet_points(self) -> list[str]:
        if self._bullet_points:
            return json.loads(self._bullet_points)
        return []

    @bullet_points.setter
    def bullet_points(self, value: list[str]) -> None:
        self._bullet_points = json.dumps(value, ensure_ascii=False)

    @property
    def search_keywords(self) -> list[str]:
        if self._search_keywords:
            return json.loads(self._search_keywords)
        return []

    @search_keywords.setter
    def search_keywords(self, value: list[str]) -> None:
        self._search_keywords = json.dumps(value, ensure_ascii=False)

    def __repr__(self) -> str:
        return f"<Translation sku_id={self.sku_id} lang={self.language!r} status={self.status!r}>"
