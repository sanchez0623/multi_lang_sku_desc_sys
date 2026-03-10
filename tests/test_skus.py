"""Integration tests for the SKU REST API.

All tests run without Redis (CELERY_TASK_ALWAYS_EAGER=True) and without
an OpenAI key (LLM_PROVIDER=mock), so they work in any CI environment
or on a developer laptop.

Test coverage:
  - Health endpoint
  - Submit a single SKU → translations created and completed
  - Idempotent re-submission of the same SKU code
  - Batch submit (up to 100 SKUs)
  - List SKUs with pagination and status filter
  - Retrieve individual SKU with full translations
  - Retranslate endpoint
  - 404 for unknown SKU
"""

from __future__ import annotations

import pytest


SKU_PAYLOAD = {
    "sku_code": "TEST-SKU-001",
    "name_zh": "无线蓝牙耳机",
    "description_zh": (
        "高品质无线蓝牙耳机，支持主动降噪，续航时间长达30小时，"
        "人体工学设计，适合运动和日常使用。"
    ),
    "category": "Electronics",
}


# ── Health ────────────────────────────────────────────────────────────────────

def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["llm_provider"] == "mock"
    assert "en" in data["target_languages"]


# ── Submit single SKU ─────────────────────────────────────────────────────────

def test_create_sku_returns_202(client):
    resp = client.post("/api/v1/skus", json=SKU_PAYLOAD)
    assert resp.status_code == 202, resp.text


def test_create_sku_has_expected_fields(client):
    resp = client.post("/api/v1/skus", json=SKU_PAYLOAD)
    data = resp.json()
    assert data["sku_code"] == SKU_PAYLOAD["sku_code"]
    assert data["name_zh"] == SKU_PAYLOAD["name_zh"]
    assert data["category"] == SKU_PAYLOAD["category"]


def test_create_sku_translations_created(client):
    """POST creates translation placeholder rows. A GET after the POST
    (once background tasks have run) shows all expected languages."""
    client.post("/api/v1/skus", json=SKU_PAYLOAD)
    data = client.get(f"/api/v1/skus/{SKU_PAYLOAD['sku_code']}").json()
    langs = {t["language"] for t in data["translations"]}
    assert {"en", "ja", "de", "fr"}.issubset(langs)


def test_create_sku_translations_completed(client):
    """Background tasks run synchronously in TestClient, so a GET immediately
    after POST should see all translations completed."""
    client.post("/api/v1/skus", json=SKU_PAYLOAD)
    data = client.get(f"/api/v1/skus/{SKU_PAYLOAD['sku_code']}").json()
    for t in data["translations"]:
        assert t["status"] == "completed", f"lang={t['language']} status={t['status']}"


def test_translation_has_required_fields(client):
    client.post("/api/v1/skus", json=SKU_PAYLOAD)
    data = client.get(f"/api/v1/skus/{SKU_PAYLOAD['sku_code']}").json()
    en_translation = next(
        (t for t in data["translations"] if t["language"] == "en"), None
    )
    assert en_translation is not None
    assert en_translation["title"], "title should not be empty"
    assert len(en_translation["bullet_points"]) == 5
    assert en_translation["description"], "description should not be empty"
    assert len(en_translation["search_keywords"]) >= 10


# ── Custom target languages ───────────────────────────────────────────────────

def test_create_sku_custom_languages(client):
    payload = {**SKU_PAYLOAD, "sku_code": "TEST-SKU-CUSTOM", "target_languages": ["en", "de"]}
    resp = client.post("/api/v1/skus", json=payload)
    assert resp.status_code == 202
    langs = {t["language"] for t in resp.json()["translations"]}
    assert langs == {"en", "de"}


# ── Idempotency ───────────────────────────────────────────────────────────────

def test_create_sku_idempotent(client):
    """Submitting the same SKU code twice should return the existing record."""
    resp1 = client.post("/api/v1/skus", json=SKU_PAYLOAD)
    resp2 = client.post("/api/v1/skus", json=SKU_PAYLOAD)
    assert resp1.json()["id"] == resp2.json()["id"]
    # Translation count should not double
    assert len(resp1.json()["translations"]) == len(resp2.json()["translations"])


# ── Batch submit ──────────────────────────────────────────────────────────────

def test_batch_submit(client):
    items = [
        {
            "sku_code": f"BATCH-{i:03d}",
            "name_zh": f"产品{i}",
            "description_zh": f"这是第{i}个测试产品，具有优质材料和出色的工艺制作。",
            "category": "Test",
        }
        for i in range(1, 6)
    ]
    resp = client.post("/api/v1/skus/batch", json={"items": items})
    assert resp.status_code == 202
    data = resp.json()
    assert data["submitted"] == 5
    assert len(data["skus"]) == 5


def test_batch_submit_too_many_items(client):
    items = [
        {
            "sku_code": f"OVERFLOW-{i:04d}",
            "name_zh": "测试",
            "description_zh": "这是一个测试产品描述，用于验证批量提交的限制功能。",
        }
        for i in range(101)  # exceeds max_length=100
    ]
    resp = client.post("/api/v1/skus/batch", json={"items": items})
    assert resp.status_code == 422  # Validation error


# ── List SKUs ─────────────────────────────────────────────────────────────────

def test_list_skus(client):
    # Create a SKU first
    client.post("/api/v1/skus", json=SKU_PAYLOAD)
    resp = client.get("/api/v1/skus")
    assert resp.status_code == 200
    data = resp.json()
    assert "total" in data
    assert "items" in data
    assert data["total"] >= 1


def test_list_skus_pagination(client):
    # Create 3 SKUs
    for i in range(3):
        client.post(
            "/api/v1/skus",
            json={
                "sku_code": f"PAGE-{i}",
                "name_zh": f"产品{i}",
                "description_zh": f"这是第{i}个测试产品，具有优质材料和出色的工艺。",
            },
        )
    resp = client.get("/api/v1/skus?page=1&page_size=2")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["items"]) <= 2


def test_list_skus_status_filter(client):
    client.post("/api/v1/skus", json=SKU_PAYLOAD)
    resp = client.get("/api/v1/skus?status=completed")
    assert resp.status_code == 200
    for item in resp.json()["items"]:
        assert item["status"] == "completed"


# ── Get single SKU ────────────────────────────────────────────────────────────

def test_get_sku(client):
    client.post("/api/v1/skus", json=SKU_PAYLOAD)
    resp = client.get(f"/api/v1/skus/{SKU_PAYLOAD['sku_code']}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["sku_code"] == SKU_PAYLOAD["sku_code"]
    assert len(data["translations"]) >= 4


def test_get_sku_not_found(client):
    resp = client.get("/api/v1/skus/NONEXISTENT-SKU")
    assert resp.status_code == 404


# ── Retranslate ───────────────────────────────────────────────────────────────

def test_retranslate_endpoint(client):
    # Submit SKU first
    client.post("/api/v1/skus", json=SKU_PAYLOAD)
    # Retranslate (should be idempotent when all already completed)
    resp = client.post(
        f"/api/v1/skus/{SKU_PAYLOAD['sku_code']}/retranslate?failed_only=false"
    )
    assert resp.status_code == 202
    assert resp.json()["sku_code"] == SKU_PAYLOAD["sku_code"]


def test_retranslate_not_found(client):
    resp = client.post("/api/v1/skus/NONEXISTENT/retranslate")
    assert resp.status_code == 404


# ── Validation ────────────────────────────────────────────────────────────────

def test_create_sku_validation_missing_fields(client):
    resp = client.post("/api/v1/skus", json={"sku_code": "X"})
    assert resp.status_code == 422


def test_create_sku_validation_short_description(client):
    resp = client.post(
        "/api/v1/skus",
        json={
            "sku_code": "SHORT-DESC",
            "name_zh": "产品",
            "description_zh": "短",  # length=1, below min_length=10
        },
    )
    assert resp.status_code == 422


# ── Translation service unit tests ────────────────────────────────────────────

def test_mock_agent_returns_all_languages():
    from app.services.translation import MockTranslationAgent

    agent = MockTranslationAgent()
    for lang in ["en", "ja", "de", "fr"]:
        result = agent.translate(
            name_zh="无线耳机",
            description_zh="高品质无线蓝牙耳机，支持主动降噪，续航时间长达30小时。",
            category="Electronics",
            language=lang,
        )
        assert result.language == lang
        assert result.title
        assert len(result.bullet_points) == 5
        assert result.description
        assert len(result.search_keywords) >= 10


def test_mock_agent_unknown_language():
    from app.services.translation import MockTranslationAgent

    agent = MockTranslationAgent()
    result = agent.translate(
        name_zh="产品",
        description_zh="这是一个测试产品，具有优质材料和出色工艺。",
        category=None,
        language="zh-tw",  # unknown → falls back to default mock
    )
    assert result.language == "zh-tw"
    assert result.title


def test_get_translation_agent_mock():
    from app.services.translation import MockTranslationAgent, get_translation_agent

    agent = get_translation_agent()
    assert isinstance(agent, MockTranslationAgent)


def test_get_translation_agent_invalid_provider():
    from app.config import settings
    from app.services.translation import get_translation_agent

    original = settings.LLM_PROVIDER
    settings.LLM_PROVIDER = "unknown_provider"
    try:
        with pytest.raises(ValueError, match="Unknown LLM_PROVIDER"):
            get_translation_agent()
    finally:
        settings.LLM_PROVIDER = original
