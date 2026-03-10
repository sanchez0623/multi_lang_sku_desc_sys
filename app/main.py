"""FastAPI application entry point.

Running locally (no Docker / no Redis):
    uvicorn app.main:app --reload

Running with Docker Compose:
    docker-compose up
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.skus import router as skus_router, task_router
from app.config import settings
from app.database import init_db

logging.basicConfig(
    level=logging.DEBUG if settings.DEBUG else logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s – %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Initialising database…")
    init_db()
    logger.info(
        "Service started | provider=%s | languages=%s",
        settings.LLM_PROVIDER,
        settings.target_languages_list,
    )
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description=(
            "Asynchronous multi-language SKU description generation service.\n\n"
            "Submit a Chinese product description, get back fully optimised "
            "e-commerce listings in English, Japanese, German, French and more."
        ),
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )

    # CORS (permissive for local dev; tighten for production)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Register routers
    app.include_router(skus_router)
    app.include_router(task_router)

    @app.get("/health", tags=["Health"])
    def health():
        return {
            "status": "ok",
            "version": settings.APP_VERSION,
            "llm_provider": settings.LLM_PROVIDER,
            "target_languages": settings.target_languages_list,
        }

    return app


app = create_app()
