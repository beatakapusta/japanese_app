"""Flask app factory dla japanese_app."""
from __future__ import annotations

import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit

from flask import Flask, abort, request
from markupsafe import Markup, escape

from ..config import DATA_DIR, JLPT_LEVELS, load_config
from ..exam import ExamStore
from ..grammar import GrammarService, polish_detail, polish_grammar_terms, polish_structure
from ..grammar_runner import GrammarRunner
from ..jobs import STATUS_LABELS as JOB_STATUS_LABELS
from ..jisho import JishoClient
from ..kanji import KanjiService
from ..furigana import is_kanji
from ..goal import GoalStore, format_date_pl, until_text, weekday_pl
from ..jlptsuccess import JlptSuccess
from ..lookups import LookupResolver, LookupStore
from ..official_jlpt import OfficialWorkbooks
from ..openjlpt import OpenJlpt
from ..progress import ProgressStore
from ..progress.collector import SnapshotCollector
from ..translator.deepl_client import build_deepl
from ..translator_runner import TranslatorRunner
from ..wk_progress import SRS_TIERS, WaniKaniProgress
from ..recommend import READABILITY_MODES
from ..srs import GrammarSrs
from .explanation import explanation_html, structure_html
from .routes import readability_mode, register_routes

SECURITY_HEADERS = {
    # 'self' w ramkach: arkusze JLPT osadzają własne PDF-y.
    "Content-Security-Policy": "frame-ancestors 'self'; form-action 'self'; base-uri 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}


def create_app(data_dir: Path = DATA_DIR) -> Flask:
    """`data_dir` - folder z grammar/, kanji/ i cache/ (testy podają kopię tymczasową)."""
    cfg = load_config()
    grammar_dir, kanji_dir, cache_dir = data_dir / "grammar", data_dir / "kanji", data_dir / "cache"
    for d in (grammar_dir, kanji_dir, cache_dir):
        d.mkdir(parents=True, exist_ok=True)

    # Jeden klient DeepL (i jeden plik cache) dla całej aplikacji.
    deepl = build_deepl(cfg, cache_dir / "deepl_cache.json")

    app = Flask(__name__, template_folder="templates", static_folder="static")
    # Podpisuje ciasteczko sesji (komunikaty flash). Bez FLASK_SECRET_KEY w .env
    # losujemy nowy przy każdym starcie - wtedy restart tylko gubi komunikaty.
    app.secret_key = os.getenv("FLASK_SECRET_KEY", "").strip() or secrets.token_hex(32)
    # Inny Host to obca domena wskazująca na nasz adres (DNS rebinding) - Flask odpowiada 400.
    app.config["TRUSTED_HOSTS"] = ["127.0.0.1", "localhost", cfg.flask_host]
    app.config["CFG"] = cfg
    app.config["DEEPL"] = deepl
    app.config["GRAMMAR"] = GrammarService(grammar_dir)
    app.config["KANJI"] = KanjiService(kanji_dir, cache_dir)
    app.config["JISHO"] = JishoClient(cache_dir)
    app.config["TRANSLATOR"] = TranslatorRunner(cfg, cache_dir / "translator", deepl)
    app.config["GRAMMAR_RUNNER"] = GrammarRunner(
        grammar_dir,
        deepl,
        grammar_service=app.config["GRAMMAR"],
    )
    app.config["WK_PROGRESS"] = WaniKaniProgress(
        cfg.wanikani_token, cache_dir / "wk_progress.json"
    )
    app.config["SRS"] = GrammarSrs(cache_dir / "grammar_srs.db")
    # Ta sama baza co bot na Discordzie - snapshoty z obu źródeł trafiają w jedno miejsce.
    app.config["SNAPSHOTS"] = SnapshotCollector(
        cfg.wanikani_token, ProgressStore(cache_dir / "progress.db")
    )
    # Testy JLPT: słownictwo OpenJLPT pobierane przy pierwszym użyciu + zapis testów i wyników.
    app.config["OPENJLPT"] = OpenJlpt(cache_dir)
    app.config["JLPTSUCCESS"] = JlptSuccess(cache_dir)
    app.config["OFFICIAL"] = OfficialWorkbooks(cache_dir)
    # Sprawdzone znaki (kliknięte kanji / czytania) - fiszki na stronie głównej.
    app.config["LOOKUPS"] = LookupResolver(
        LookupStore(cache_dir / "lookups.db"), app.config["KANJI"], app.config["JISHO"], deepl
    )
    app.config["EXAMS"] = ExamStore(cache_dir / "exams.db")
    # Mój cel JLPT (poziom, termin egzaminu, zaliczone poziomy) - zakładka "Mój plan".
    app.config["GOAL"] = GoalStore(cache_dir / "plan_goal.json")
    app.config["JLPT_LEVELS"] = JLPT_LEVELS

    @app.before_request
    def reject_foreign_post():
        # Nie ma logowania, więc formularz z obcej strony działałby jak nasz (CSRF).
        if request.method not in ("GET", "HEAD", "OPTIONS") and is_foreign_request():
            abort(403)

    @app.before_request
    def refresh_wanikani_progress():
        # Tani test daty; samo pobieranie idzie w tle i nie blokuje strony.
        app.config["WK_PROGRESS"].refresh_if_stale()

    @app.after_request
    def add_security_headers(response):
        response.headers.update(SECURITY_HEADERS)
        return response

    @app.context_processor
    def inject_globals():
        return {
            "JLPT_LEVELS": JLPT_LEVELS,
            "translator_enabled": cfg.translator_enabled,
            "wk_progress": app.config["WK_PROGRESS"],
            "SRS_TIERS": SRS_TIERS,
            "JOB_STATUS_LABELS": JOB_STATUS_LABELS,
            "readability_mode": readability_mode(),
            "reviews_due": len(app.config["SRS"].due()),
            "READABILITY_MODES": READABILITY_MODES,
        }

    app.jinja_env.globals["KANJI_BATCH"] = 240  # kafelki w partii (makro kanji_grid); dzieli się przez 6, 10, 12 i 16 kolumn
    app.add_template_filter(plural_pl, "plural")
    app.add_template_filter(format_date_pl, "pl_date")
    app.add_template_filter(until_text, "until")
    app.add_template_filter(weekday_pl, "weekday")
    app.add_template_filter(number_pl, "pl_num")
    app.add_template_filter(days_pl, "days")
    app.add_template_filter(polish_grammar_terms, "pl_terms")
    app.add_template_filter(polish_structure, "pl_structure")
    app.add_template_filter(polish_detail, "pl_detail")
    app.add_template_filter(kanji_lookup, "kanji_lookup")
    app.add_template_filter(explanation_html, "explanation_html")
    app.add_template_filter(structure_html, "structure_html")

    register_routes(app)
    return app


def is_foreign_request() -> bool:
    """Czy przeglądarka wysłała żądanie z innej strony. Bez tych nagłówków (curl) - nie."""
    origin = request.headers.get("Origin")
    if origin is not None and urlsplit(origin).netloc != request.host:
        return True
    return request.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none")


def kanji_lookup(text: str) -> Markup:
    """Każde kanji w tekście jako klikalny znak (okienko z czytaniem i znaczeniem, static/js/readings.js)."""
    return Markup("").join(
        Markup('<span class="kanji-lookup" role="button" tabindex="0">{}</span>').format(ch)
        if is_kanji(ch) else escape(ch)
        for ch in text or ""
    )


def number_pl(value: float, digits: int = 1) -> str:
    """Liczba po polsku, z przecinkiem i bez zbędnego ",0": 34,3 · 12 · 500 000 (twarda spacja)."""
    text = f"{value:,.{digits}f}".replace(",", " ").replace(".", ",")
    return text.rstrip("0").rstrip(",") if "," in text else text


def days_pl(value: float) -> str:
    """Dni po polsku: "12 dni", "1 dzień", ułamek "6,6 dnia" (od 10 dni w górę bez ułamka)."""
    value = round(value) if value >= 10 else round(value, 1)
    if value != int(value):
        return f"{number_pl(value)} dnia"
    return "1 dzień" if value == 1 else f"{int(value)} dni"


def plural_pl(n: int, one: str, few: str, many: str) -> str:
    """Polska odmiana po liczebniku: 1 punkt, 2 punkty, 5 punktów (22 punkty, 12 punktów)."""
    if n == 1:
        return f"{n} {one}"
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return f"{n} {few}"
    return f"{n} {many}"
