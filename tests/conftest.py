"""Wspólne fixtury: kopia danych w folderze tymczasowym, aplikacja bez kluczy API i bez sieci.

Testy nigdy nie łączą się z WaniKani, DeepL, Bunpro, Jisho ani kanjiapi.dev -
każda próba zapytania HTTP kończy test błędem.
"""
from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest
import requests

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """Bez kluczy i ustawień z .env i bez internetu.

    Puste zmienne nie są nadpisywane przez load_dotenv - Twój DEEPL_RESET_DAY zmieniał komunikaty
    o limicie DeepL ("odnowi się 14.12" zamiast wskazówki), a test strony gramatyki na tym padał.
    """
    for key in ("WANIKANI_API_TOKEN", "DEEPL_API_KEY", "DISCORD_BOT_TOKEN", "DEEPL_RESET_DAY"):
        monkeypatch.setenv(key, "")

    def no_network(self, method, url, *args, **kwargs):
        raise RuntimeError(f"test próbował połączyć się z siecią: {method} {url}")

    monkeypatch.setattr(requests.Session, "request", no_network)


@pytest.fixture
def data_dir(tmp_path) -> Path:
    """Własna gramatyka i listy kanji z repo - bez importu z Bunpro i bez cache."""
    data = tmp_path / "data"
    (data / "grammar").mkdir(parents=True)
    for path in (PROJECT_ROOT / "data" / "grammar").glob("n*.json"):
        shutil.copy(path, data / "grammar" / path.name)
    shutil.copytree(PROJECT_ROOT / "data" / "kanji", data / "kanji")
    return data


@pytest.fixture
def app(data_dir, monkeypatch):
    from japanese_app.jisho import JishoClient
    from japanese_app.kanji import KanjiService
    from japanese_app.web import create_app

    monkeypatch.setattr(
        KanjiService,
        "details",
        lambda self, ch, cached_only=False: {"kanji": ch, "meanings": ["test"], "on_readings": ["テ"],
                          "kun_readings": [], "stroke_count": 4},
    )
    monkeypatch.setattr(JishoClient, "search", lambda self, keyword, limit=None, cached_only=False: [])
    application = create_app(data_dir)
    application.config["TESTING"] = True
    return application


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def set_progress(app):
    """Wczytuje do aplikacji sztuczny postęp WaniKani: {znak: status}."""
    from japanese_app.wk_progress import KanjiProgress

    stages = {"known": 5, "apprentice": 2, "lesson": 0, "locked": None}

    def _set(statuses: dict[str, str], user_level: int = 7):
        progress = app.config["WK_PROGRESS"]
        progress._kanji = {
            ch: KanjiProgress(ch, 1, status, stages[status]) for ch, status in statuses.items()
        }
        progress._user_level = user_level
        progress._updated_at = datetime.now(timezone.utc)
        return progress

    return _set
