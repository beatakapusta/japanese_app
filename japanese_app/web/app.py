"""Flask app factory dla japanese_app."""
from __future__ import annotations

import os
import secrets

from flask import Flask

from ..config import CACHE_DIR, GRAMMAR_DIR, JLPT_LEVELS, KANJI_DIR, load_config
from ..grammar import GrammarService
from ..grammar_runner import GrammarRunner
from ..jisho import JishoClient
from ..kanji import KanjiService
from ..translator.deepl_client import build_deepl
from ..translator_runner import TranslatorRunner
from .routes import register_routes


def create_app() -> Flask:
    cfg = load_config()

    # Jeden klient DeepL (i jeden plik cache) dla calej aplikacji.
    deepl = build_deepl(cfg, CACHE_DIR / "deepl_cache.json")

    app = Flask(__name__, template_folder="templates", static_folder="static")
    # Podpisuje ciasteczko sesji (komunikaty flash). Bez FLASK_SECRET_KEY w .env
    # losujemy nowy przy kazdym starcie - wtedy restart tylko gubi komunikaty.
    app.secret_key = os.getenv("FLASK_SECRET_KEY", "").strip() or secrets.token_hex(32)
    app.config["CFG"] = cfg
    app.config["DEEPL"] = deepl
    app.config["GRAMMAR"] = GrammarService(GRAMMAR_DIR)
    app.config["KANJI"] = KanjiService(KANJI_DIR, CACHE_DIR)
    app.config["JISHO"] = JishoClient(CACHE_DIR)
    app.config["TRANSLATOR"] = TranslatorRunner(cfg, CACHE_DIR / "translator", deepl)
    app.config["GRAMMAR_RUNNER"] = GrammarRunner(
        GRAMMAR_DIR,
        deepl,
        grammar_service=app.config["GRAMMAR"],
    )
    app.config["JLPT_LEVELS"] = JLPT_LEVELS

    @app.context_processor
    def inject_globals():
        return {
            "JLPT_LEVELS": JLPT_LEVELS,
            "translator_enabled": cfg.translator_enabled,
        }

    register_routes(app)
    return app
