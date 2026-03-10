"""Translation service — LLM-powered multi-language listing generator.

Architecture
────────────
  TranslationAgent          (abstract interface)
    ├── MockTranslationAgent   (built-in, zero dependencies, always works locally)
    └── OpenAITranslationAgent (calls the real OpenAI API)

  TranslationService        (orchestrates agent calls, handles retries, persists results)

The agent returns a ``ListingResult`` dataclass that captures every field
the e-commerce listing needs: title, 5 bullet points, description, and
search keywords.  All fields are already in the target language and
culturally adapted for the target market.
"""

from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional

from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.config import settings

logger = logging.getLogger(__name__)

# ── Market metadata ────────────────────────────────────────────────────────────

LANGUAGE_META: dict[str, dict[str, str]] = {
    "en": {"name": "English", "market": "English-speaking markets (Amazon US/UK/CA/AU)"},
    "ja": {"name": "Japanese", "market": "Japan (Amazon Japan / Rakuten)"},
    "de": {"name": "German", "market": "Germany / DACH region (Amazon DE)"},
    "fr": {"name": "French", "market": "France / French-speaking Europe (Amazon FR)"},
    "es": {"name": "Spanish", "market": "Spain / Latin America (Amazon ES/MX)"},
    "it": {"name": "Italian", "market": "Italy (Amazon IT)"},
    "ko": {"name": "Korean", "market": "South Korea (Coupang / Naver Shopping)"},
    "pt": {"name": "Portuguese", "market": "Brazil / Portugal (Mercado Libre / Amazon BR)"},
}


# ── Result dataclass ───────────────────────────────────────────────────────────

@dataclass
class ListingResult:
    language: str
    title: str
    bullet_points: list[str] = field(default_factory=list)
    description: str = ""
    search_keywords: list[str] = field(default_factory=list)


# ── LLM Prompt template ────────────────────────────────────────────────────────

SYSTEM_PROMPT = """\
You are an expert e-commerce copywriter and translator specializing in \
product listings for international markets. You understand the cultural \
nuances, shopping behaviors, and search habits of customers in the \
target market.\
"""

USER_PROMPT_TEMPLATE = """\
Translate and optimize the following Chinese product description for the \
{market} market on major e-commerce platforms.

Chinese Product Information:
  Name        : {name_zh}
  Category    : {category}
  Description : {description_zh}

Requirements:
1. Translate all content accurately into {language_name}.
2. Optimize the title for e-commerce search (60–80 characters).
3. Write 5 bullet points that highlight key BENEFITS (not just features).
4. Write an engaging full description (150–300 words) that addresses \
   customer pain points.
5. Generate 12 SEO search keywords including both short-tail and long-tail \
   terms relevant to {market}.
6. Use culturally appropriate language and tone for the target market.

Respond ONLY with a valid JSON object — no markdown, no extra text:
{{
  "title": "...",
  "bullet_points": ["...", "...", "...", "...", "..."],
  "description": "...",
  "search_keywords": ["...", ...]
}}\
"""


# ── Abstract agent interface ───────────────────────────────────────────────────

class TranslationAgent(ABC):
    """Base class for all translation agents."""

    @abstractmethod
    def translate(
        self,
        *,
        name_zh: str,
        description_zh: str,
        category: Optional[str],
        language: str,
    ) -> ListingResult:
        ...


# ── Mock agent (for local testing) ────────────────────────────────────────────

_MOCK_SAMPLES: dict[str, dict] = {
    "en": {
        "title": "[Mock EN] Wireless Bluetooth Headphones with Active Noise Cancellation",
        "bullet_points": [
            "🎧 Up to 30 hours of playtime – stay immersed all day without interruption",
            "🔇 Advanced Active Noise Cancellation – block out distractions in any environment",
            "🎵 Hi-Fi Sound Quality – experience rich bass and crystal-clear highs",
            "🏃 Ergonomic Comfort – lightweight design perfect for sports and commuting",
            "📱 Universal Compatibility – seamlessly pairs with iOS, Android, and all Bluetooth devices",
        ],
        "description": (
            "Introducing our premium Wireless Bluetooth Headphones, engineered for audiophiles "
            "and everyday listeners alike. Featuring cutting-edge Active Noise Cancellation "
            "technology, these headphones deliver an uninterrupted listening experience whether "
            "you're commuting, working from home, or hitting the gym.\n\n"
            "With an industry-leading 30-hour battery life, you can enjoy your favorite music, "
            "podcasts, and calls without constantly reaching for a charger. The Hi-Fi audio "
            "drivers produce deep, punchy bass and sparkling highs that bring every note to life.\n\n"
            "Designed with premium materials and an ergonomic fit, these headphones are built for "
            "long listening sessions without discomfort. One-touch controls and a built-in "
            "microphone make hands-free calls effortless. Compatible with all Bluetooth 5.0 devices."
        ),
        "search_keywords": [
            "wireless bluetooth headphones",
            "active noise cancelling headphones",
            "over ear headphones",
            "30 hour battery headphones",
            "bluetooth headphones for working out",
            "hi-fi wireless headphones",
            "noise cancelling earphones",
            "long battery life headphones",
            "comfortable over-ear headphones",
            "best bluetooth headphones 2024",
            "workout headphones bluetooth",
            "premium wireless audio",
        ],
    },
    "ja": {
        "title": "【モック JA】ワイヤレスBluetoothヘッドフォン アクティブノイズキャンセリング 30時間再生",
        "bullet_points": [
            "🎧 最大30時間の連続再生 — 一日中音楽を楽しめる長寿命バッテリー",
            "🔇 アクティブノイズキャンセリング — 周囲の騒音を効果的にカット",
            "🎵 ハイファイサウンド — 深みのある低音と透明感ある高音を実現",
            "🏃 人間工学的デザイン — スポーツや通勤に最適な軽量設計",
            "📱 広い互換性 — iOS・Android・あらゆるBluetooth機器に対応",
        ],
        "description": (
            "最先端のアクティブノイズキャンセリング技術を搭載したプレミアムワイヤレスBluetoothヘッドフォンです。"
            "通勤・テレワーク・スポーツなど、あらゆるシーンで快適な音楽体験をお届けします。\n\n"
            "業界最高水準の30時間バッテリーにより、充電を気にせず一日中お使いいただけます。"
            "ハイファイオーディオドライバーが深みのある低音と鮮明な高音を再現し、"
            "お気に入りの楽曲をライブ会場にいるような臨場感で楽しめます。\n\n"
            "プレミアム素材と人間工学的設計により、長時間着用しても疲れにくい快適なフィット感を実現。"
            "Bluetooth 5.0対応で、スマートフォンやPCとシームレスに接続できます。"
        ),
        "search_keywords": [
            "ワイヤレスヘッドフォン",
            "ノイズキャンセリングヘッドフォン",
            "Bluetooth ヘッドフォン",
            "高音質ヘッドフォン",
            "長時間バッテリー イヤホン",
            "スポーツ ワイヤレス ヘッドフォン",
            "テレワーク ヘッドセット",
            "おすすめ ヘッドフォン",
            "ハイファイ ワイヤレス",
            "ノイキャン ヘッドフォン",
            "完全ワイヤレス 高音質",
            "Bluetooth 5.0 ヘッドフォン",
        ],
    },
    "de": {
        "title": "[Mock DE] Kabellose Bluetooth-Kopfhörer mit aktivem Noise-Cancelling – 30h Akku",
        "bullet_points": [
            "🎧 30 Stunden Akkulaufzeit – Musik den ganzen Tag ohne Unterbrechung genießen",
            "🔇 Aktives Noise-Cancelling – effektive Geräuschunterdrückung für konzentriertes Hören",
            "🎵 HiFi-Klangqualität – sattes Basserlebnis und kristallklare Höhen",
            "🏃 Ergonomisches Design – leicht und komfortabel für Sport und Alltag",
            "📱 Universelle Kompatibilität – verbindet sich nahtlos mit iOS, Android und allen Bluetooth-Geräten",
        ],
        "description": (
            "Erleben Sie erstklassigen Klang mit unseren kabellosen Bluetooth-Kopfhörern – "
            "ausgestattet mit modernster aktiver Geräuschunterdrückungstechnologie. "
            "Ob im Büro, beim Sport oder auf Reisen: Diese Kopfhörer bieten in jeder Situation "
            "ein ungestörtes Klangerlebnis.\n\n"
            "Die außergewöhnliche Akkulaufzeit von bis zu 30 Stunden macht tägliches Aufladen "
            "überflüssig. HiFi-Audiotreiber sorgen für tiefen, kraftvollen Bass und "
            "glasklare Höhen – Musik in Studioqualität für unterwegs.\n\n"
            "Das hochwertige, ergonomisch geformte Design garantiert höchsten Tragekomfort "
            "auch bei langen Sessions. Bluetooth 5.0 gewährleistet eine stabile Verbindung "
            "mit allen gängigen Geräten."
        ),
        "search_keywords": [
            "kabellose Kopfhörer Bluetooth",
            "Noise-Cancelling Kopfhörer",
            "Over-Ear Bluetooth Kopfhörer",
            "HiFi Kopfhörer kabellos",
            "lange Akkulaufzeit Kopfhörer",
            "Sport Kopfhörer Bluetooth",
            "Homeoffice Headset",
            "beste Kopfhörer 2024",
            "aktive Geräuschunterdrückung Kopfhörer",
            "Premium Bluetooth Headphones",
            "Kopfhörer mit Mikrofon",
            "Bluetooth 5.0 Kopfhörer",
        ],
    },
    "fr": {
        "title": "[Mock FR] Casque Bluetooth sans fil avec réduction active du bruit – 30h autonomie",
        "bullet_points": [
            "🎧 Jusqu'à 30 heures d'autonomie — profitez de la musique toute la journée",
            "🔇 Réduction Active du Bruit — isolement sonore optimal dans tous les environnements",
            "🎵 Son Hi-Fi — basses profondes et aigus cristallins pour une expérience immersive",
            "🏃 Design ergonomique — léger et confortable pour le sport et les déplacements",
            "📱 Compatibilité universelle — connexion fluide avec iOS, Android et tous les appareils Bluetooth",
        ],
        "description": (
            "Découvrez une expérience audio sans compromis avec notre casque Bluetooth sans fil "
            "à réduction active du bruit. Que vous soyez en déplacement, au bureau ou à la salle "
            "de sport, profitez d'un son cristallin sans aucune distraction extérieure.\n\n"
            "Avec une autonomie exceptionnelle de 30 heures, rechargez moins souvent et "
            "écoutez plus longtemps. Les drivers Hi-Fi reproduisent fidèlement chaque note, "
            "des basses profondes aux aigus éclatants.\n\n"
            "Conçu pour un confort maximal lors de longues sessions d'écoute, ce casque "
            "allie légèreté et robustesse. La technologie Bluetooth 5.0 assure une "
            "connexion stable et sans latence avec tous vos appareils."
        ),
        "search_keywords": [
            "casque bluetooth sans fil",
            "casque réduction bruit active",
            "casque audio hi-fi",
            "casque longue autonomie",
            "écouteurs sans fil sport",
            "casque téléphone bluetooth",
            "meilleur casque 2024",
            "casque nomade confortable",
            "casque télétravail",
            "casque bluetooth 5.0",
            "casque over-ear sans fil",
            "casque antibruit premium",
        ],
    },
}

_DEFAULT_MOCK: dict = {
    "title": "[Mock] Product listing for {language}",
    "bullet_points": [
        "Feature 1 – excellent quality",
        "Feature 2 – durable and reliable",
        "Feature 3 – easy to use",
        "Feature 4 – great value",
        "Feature 5 – customer favorite",
    ],
    "description": (
        "This is a mock product description generated for testing purposes. "
        "In production this would be a fully translated and optimized listing "
        "for the {language} market, crafted by an LLM agent."
    ),
    "search_keywords": [
        f"mock keyword {i}" for i in range(1, 13)
    ],
}


class MockTranslationAgent(TranslationAgent):
    """Returns hard-coded sample listings so tests never hit an external API."""

    def translate(
        self,
        *,
        name_zh: str,
        description_zh: str,
        category: Optional[str],
        language: str,
    ) -> ListingResult:
        sample = _MOCK_SAMPLES.get(language, _DEFAULT_MOCK)
        return ListingResult(
            language=language,
            title=sample["title"].format(language=language),
            bullet_points=list(sample["bullet_points"]),
            description=sample["description"].format(language=language),
            search_keywords=list(sample["search_keywords"]),
        )


# ── OpenAI agent ───────────────────────────────────────────────────────────────

class OpenAITranslationAgent(TranslationAgent):
    """Calls the OpenAI chat completion API to generate optimised listings."""

    def __init__(self) -> None:
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise RuntimeError("openai package is required for OpenAITranslationAgent") from exc

        if not settings.OPENAI_API_KEY:
            raise ValueError("OPENAI_API_KEY is not configured")

        self._client = OpenAI(api_key=settings.OPENAI_API_KEY)

    @retry(
        retry=retry_if_exception_type(Exception),
        stop=stop_after_attempt(settings.LLM_MAX_RETRIES),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    def translate(
        self,
        *,
        name_zh: str,
        description_zh: str,
        category: Optional[str],
        language: str,
    ) -> ListingResult:
        meta = LANGUAGE_META.get(language, {"name": language, "market": language})
        user_prompt = USER_PROMPT_TEMPLATE.format(
            name_zh=name_zh,
            description_zh=description_zh,
            category=category or "General",
            language_name=meta["name"],
            market=meta["market"],
        )

        response = self._client.chat.completions.create(
            model=settings.OPENAI_MODEL,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.7,
            response_format={"type": "json_object"},
        )

        raw = response.choices[0].message.content or "{}"
        data = json.loads(raw)

        return ListingResult(
            language=language,
            title=data.get("title", ""),
            bullet_points=data.get("bullet_points", []),
            description=data.get("description", ""),
            search_keywords=data.get("search_keywords", []),
        )


# ── Agent factory ──────────────────────────────────────────────────────────────

def get_translation_agent() -> TranslationAgent:
    provider = settings.LLM_PROVIDER.lower()
    if provider == "openai":
        return OpenAITranslationAgent()
    if provider == "mock":
        return MockTranslationAgent()
    raise ValueError(f"Unknown LLM_PROVIDER: {provider!r}. Use 'mock' or 'openai'.")


# ── Translation service ────────────────────────────────────────────────────────

class TranslationService:
    """Runs the translation agent and persists the result to the database."""

    def __init__(self, agent: Optional[TranslationAgent] = None) -> None:
        self._agent = agent or get_translation_agent()

    def translate_and_save(
        self,
        *,
        db,  # SQLAlchemy Session
        sku_id: int,
        name_zh: str,
        description_zh: str,
        category: Optional[str],
        language: str,
    ) -> None:
        """Translate one (sku, language) pair and persist the result.

        Updates the Translation row in-place.  The caller owns the session
        lifecycle (commit / rollback).
        """
        from app.models import Translation  # avoid circular imports at module level

        translation = (
            db.query(Translation)
            .filter_by(sku_id=sku_id, language=language)
            .first()
        )
        if translation is None:
            translation = Translation(sku_id=sku_id, language=language)
            db.add(translation)

        translation.status = "processing"
        db.commit()

        try:
            result = self._agent.translate(
                name_zh=name_zh,
                description_zh=description_zh,
                category=category,
                language=language,
            )
            translation.title = result.title
            translation.bullet_points = result.bullet_points
            translation.description = result.description
            translation.search_keywords = result.search_keywords
            translation.status = "completed"
            translation.error_message = None
            logger.info("Translation completed: sku_id=%s lang=%s", sku_id, language)
        except Exception as exc:
            translation.status = "failed"
            translation.error_message = str(exc)
            logger.exception("Translation failed: sku_id=%s lang=%s", sku_id, language)
        finally:
            db.commit()
            self._refresh_sku_status(db, sku_id)

    @staticmethod
    def _refresh_sku_status(db, sku_id: int) -> None:
        """Recompute and persist the aggregate SKU status from its translations."""
        from app.models import SKU, Translation

        translations = db.query(Translation).filter_by(sku_id=sku_id).all()
        if not translations:
            return

        statuses = {t.status for t in translations}
        if statuses == {"completed"}:
            new_status = "completed"
        elif "failed" in statuses and "processing" not in statuses and "pending" not in statuses:
            new_status = "failed"
        elif "processing" in statuses or "pending" in statuses:
            new_status = "processing"
        else:
            new_status = "processing"

        sku = db.get(SKU, sku_id)
        if sku:
            sku.status = new_status
            db.commit()
