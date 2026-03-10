"""Pytest fixtures shared across all test modules.

The test suite:
  - Uses a per-test in-memory SQLite database for full isolation.
  - Patches the app.database engine/session so all code (API + service)
    uses the same in-memory store.
  - Sets USE_CELERY=False so translations run via FastAPI BackgroundTasks
    (no Redis required). Patches the task's SessionLocal so it also uses
    the test database.
  - Uses LLM_PROVIDER=mock so no real OpenAI API key is needed.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings

# ── Override settings BEFORE importing app modules ────────────────────────────
settings.LLM_PROVIDER = "mock"
settings.TARGET_LANGUAGES = "en,ja,de,fr"
settings.USE_CELERY = False   # Use FastAPI BackgroundTasks (no Redis)

import app.database as db_module              # noqa: E402
from app.database import Base, get_db        # noqa: E402
from app.main import create_app              # noqa: E402


@pytest.fixture
def client():
    """FastAPI TestClient that:

    * Patches app.database to use a fresh in-memory SQLite DB.
      StaticPool ensures every session reuses the same single connection
      so all code sees the same in-memory database.
    * Patches the background task's SessionLocal to use the test database.
    * USE_CELERY=False so translations run via FastAPI BackgroundTasks
      (synchronously within the TestClient request cycle — no Redis needed).
    """
    # StaticPool keeps one connection alive so the in-memory DB persists
    # across all sessions created during the test.
    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=eng)
    TestSession = sessionmaker(bind=eng, autocommit=False, autoflush=False)

    # Patch the module-level singletons so init_db() and SessionLocal
    # both use the same test engine
    original_engine = db_module.engine
    original_session = db_module.SessionLocal
    db_module.engine = eng
    db_module.SessionLocal = TestSession

    app = create_app()

    def override_get_db():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    # Also patch the background task's module-level SessionLocal import
    with patch("app.workers.tasks.SessionLocal", TestSession):
        with TestClient(app) as c:
            yield c

    # Teardown: restore module state
    Base.metadata.drop_all(bind=eng)
    eng.dispose()
    db_module.engine = original_engine
    db_module.SessionLocal = original_session
