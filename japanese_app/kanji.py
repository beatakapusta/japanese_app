"""Listy kanji per JLPT + szczegółowe info z kanjiapi.dev.

- Listy kanji per poziom: pobierane z kanjiapi.dev (np. /v1/kanji/jlpt-5),
  cache na dysku w data/kanji/{level}.json. Plik można edytować ręcznie.
- Szczegóły kanji (znaczenia, czytania, kreski): kanjiapi.dev (bez klucza).
"""
from __future__ import annotations

import json
from pathlib import Path

import requests

from .throttle import Throttle
from .translator.cache import JsonCache, NotCached, hash_key

KANJI_API_BASE = "https://kanjiapi.dev/v1/kanji"
JLPT_TO_KANJIAPI = {"N5": 5, "N4": 4, "N3": 3, "N2": 2, "N1": 1}


class KanjiService:
    def __init__(self, kanji_dir: Path, cache_dir: Path, timeout: float = 15.0):
        self._kanji_dir = kanji_dir
        self._session = requests.Session()
        self._session.headers["User-Agent"] = "japanese_app/0.1"
        self._cache = JsonCache(cache_dir / "kanjiapi.json")
        self._timeout = timeout
        self._throttle = Throttle(0.2)

    def list_for_level(self, level: str) -> list[str]:
        """Zwraca listę kanji dla danego poziomu JLPT.

        Pierwsze uruchomienie pobiera z kanjiapi.dev i zapisuje na dysku.
        Kolejne korzystają z lokalnego pliku.
        """
        upper = level.upper()
        path = self._kanji_dir / f"{upper.lower()}.json"
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                data = None
            if data is not None:
                if isinstance(data, dict):
                    return data.get("kanji", [])
                return list(data)

        api_level = JLPT_TO_KANJIAPI.get(upper)
        if api_level is None:
            return []
        try:
            self._throttle.wait()
            resp = self._session.get(
                f"{KANJI_API_BASE}/jlpt-{api_level}", timeout=self._timeout
            )
            if resp.status_code != 200:
                return []
            kanji_chars: list[str] = resp.json()
        except requests.RequestException:
            return []

        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {"level": upper, "source": "kanjiapi.dev", "kanji": kanji_chars},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return kanji_chars


    def jlpt_level(self, character: str) -> str | None:
        """Poziom nowego JLPT (listy Wallera, jak w data/kanji/) albo None."""
        for level in JLPT_TO_KANJIAPI:
            if character in self.list_for_level(level):
                return level
        return None

    def details(self, character: str, cached_only: bool = False) -> dict | None:
        """Pobiera szczegóły o danym kanji z kanjiapi.dev (z cache; cached_only - bez sieci)."""
        if not character:
            return None
        key = hash_key("kanji", character)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        if cached_only:
            raise NotCached(f"kanjiapi: {character}")

        self._throttle.wait()
        try:
            resp = self._session.get(
                f"{KANJI_API_BASE}/{character}", timeout=self._timeout
            )
        except requests.RequestException:
            return None
        if resp.status_code == 404:
            self._cache.set(key, None)
            self._cache.flush_if_due()
            return None
        if resp.status_code != 200:
            return None
        data = resp.json()
        self._cache.set(key, data)
        self._cache.flush_if_due()  # cały plik - najwyżej co kilka sekund; reszta przy wyjściu
        return data
