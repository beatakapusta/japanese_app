"""Konfiguracja całej aplikacji - wczytuje .env i wystawia stałe ścieżek."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
GRAMMAR_DIR = DATA_DIR / "grammar"
KANJI_DIR = DATA_DIR / "kanji"
CACHE_DIR = DATA_DIR / "cache"

JLPT_LEVELS = ("N5", "N4", "N3", "N2", "N1")


@dataclass(frozen=True)
class Config:
    wanikani_token: str
    deepl_key: str
    target_lang: str
    deepl_formality: str  # 'less' / 'more' / 'prefer_less' / 'prefer_more' / ''
    flask_host: str
    flask_port: int
    flask_debug: bool
    assistant_name: str
    assistant_title: str
    assistant_emoji: str
    # Forma 1. osoby w tłumaczeniach zdań przykładowych: 'female' / 'male'
    speaker_gender: str = "female"
    # Dzień miesiąca, w którym DeepL odnawia limit (API go nie podaje) - None: nie wiadomo
    deepl_reset_day: int | None = None

    @property
    def deepl_is_free(self) -> bool:
        return self.deepl_key.endswith(":fx")

    @property
    def deepl_base_url(self) -> str:
        return (
            "https://api-free.deepl.com/v2"
            if self.deepl_is_free
            else "https://api.deepl.com/v2"
        )

    @property
    def translator_enabled(self) -> bool:
        return bool(self.wanikani_token and self.deepl_key)


def load_config() -> Config:
    load_dotenv(PROJECT_ROOT / ".env")

    wanikani = os.getenv("WANIKANI_API_TOKEN", "").strip()
    deepl = os.getenv("DEEPL_API_KEY", "").strip()
    lang = os.getenv("TARGET_LANG", "PL").strip().upper()
    host = os.getenv("FLASK_HOST", "127.0.0.1").strip()
    port_raw = os.getenv("FLASK_PORT", "5000").strip()
    try:
        port = int(port_raw)
    except ValueError:
        port = 5000
    debug = os.getenv("FLASK_DEBUG", "0").strip().lower() in ("1", "true", "yes")
    formality = os.getenv("DEEPL_FORMALITY", "").strip().lower()
    if formality not in ("less", "more", "prefer_less", "prefer_more", ""):
        formality = ""

    assistant_name = os.getenv("ASSISTANT_NAME", "Sensei").strip() or "Sensei"
    assistant_title = os.getenv("ASSISTANT_TITLE", "Twój asystent nauki japońskiego").strip()
    assistant_emoji = os.getenv("ASSISTANT_EMOJI", "🦊").strip() or "🦊"
    speaker_gender = os.getenv("TRANSLATION_SPEAKER_GENDER", "female").strip().lower()
    if speaker_gender not in ("female", "male"):
        speaker_gender = "female"

    try:
        reset_day: int | None = int(os.getenv("DEEPL_RESET_DAY", "").strip())
    except ValueError:
        reset_day = None
    if reset_day is not None and not 1 <= reset_day <= 31:
        reset_day = None

    for d in (DATA_DIR, GRAMMAR_DIR, KANJI_DIR, CACHE_DIR):
        d.mkdir(parents=True, exist_ok=True)

    return Config(
        wanikani_token=wanikani,
        deepl_key=deepl,
        target_lang=lang,
        deepl_formality=formality,
        flask_host=host,
        flask_port=port,
        flask_debug=debug,
        assistant_name=assistant_name,
        assistant_title=assistant_title,
        assistant_emoji=assistant_emoji,
        speaker_gender=speaker_gender,
        deepl_reset_day=reset_day,
    )
