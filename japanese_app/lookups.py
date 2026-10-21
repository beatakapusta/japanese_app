"""Sprawdzone znaki: kanji i słowa, których czytanie albo znaczenie podejrzałaś.

Kliknięcie bloku z furiganą (czytanie słowa) albo pojedynczego kanji zapisuje go tu;
strona główna pokazuje ostatnie jako fiszki - jak "Recent Mistakes" w WaniKani.
Znaczenia uzupełniamy w tle: słowo z Jisho (forma słownikowa: 聞 + き -> 聞く),
kanji z kanjiapi.dev; po polsku przez DeepL, gdy jest klucz.
"""
from __future__ import annotations

import logging
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from .furigana import _to_hiragana, kanji_in

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS lookups (
    text TEXT PRIMARY KEY,
    kind TEXT NOT NULL,          -- "word" (blok z czytaniem) albo "kanji" (pojedynczy znak)
    reading TEXT NOT NULL DEFAULT '',
    lemma TEXT NOT NULL DEFAULT '',          -- forma słownikowa słowa (聞 -> 聞く)
    lemma_reading TEXT NOT NULL DEFAULT '',
    meaning TEXT NOT NULL DEFAULT '',
    count INTEGER NOT NULL DEFAULT 0,
    first_at TEXT NOT NULL,
    last_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lookups_last ON lookups(last_at);
"""
MAX_TEXT = 12


class LookupStore:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def record(self, text: str, kind: str, reading: str = "") -> bool:
        """Zapisuje (albo odświeża) sprawdzony znak. False - to nie kanji / za długie."""
        text = text.strip()
        if kind not in ("word", "kanji") or not text or len(text) > MAX_TEXT or not kanji_in(text):
            return False
        if kind == "kanji" and len(text) != 1:
            return False
        now = datetime.now(timezone.utc).isoformat()
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO lookups (text, kind, reading, count, first_at, last_at)
                VALUES (?, ?, ?, 1, ?, ?)
                ON CONFLICT(text) DO UPDATE SET
                    count = count + 1, last_at = excluded.last_at,
                    reading = CASE WHEN excluded.reading != '' THEN excluded.reading ELSE reading END
                """,
                (text, kind, _to_hiragana(reading.strip()), now, now),
            )
        return True

    def describe(self, text: str, meaning: str, lemma: str = "", lemma_reading: str = "",
                 reading: str = "") -> None:
        with self._conn() as conn:
            conn.execute(
                """UPDATE lookups SET meaning = ?, lemma = ?, lemma_reading = ?,
                   reading = CASE WHEN ? != '' THEN ? ELSE reading END WHERE text = ?""",
                (meaning, lemma, lemma_reading, reading, reading, text),
            )

    def get(self, text: str) -> dict | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM lookups WHERE text = ?", (text,)).fetchone()
        return dict(row) if row else None

    def recent(self, limit: int = 50) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM lookups ORDER BY last_at DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def remove(self, text: str) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM lookups WHERE text = ?", (text,))


class LookupResolver:
    """Uzupełnia znaczenia sprawdzonych znaków (kanjiapi / Jisho, opcjonalnie DeepL)."""

    def __init__(self, store: LookupStore, kanji_service, jisho, deepl=None):
        self.store = store
        self._kanji = kanji_service
        self._jisho = jisho
        self._deepl = deepl
        self._lock = threading.Lock()
        self._busy: set[str] = set()

    def kanji_info(self, ch: str) -> dict:
        """Czytania i znaczenie pojedynczego kanji - do okienka po kliknięciu (i do listy)."""
        details = self._kanji.details(ch) or {}
        on = list(details.get("on_readings", []))
        # zapis KANJIDIC ("おお.きい", "-おお.いに") -> zwykła kana: おおきい, おおいに
        kun = list(dict.fromkeys(k.replace(".", "").replace("-", "") for k in details.get("kun_readings", [])))
        meaning = self._polish_kanji(ch, details.get("meanings") or [])
        reading = " · ".join(x for x in ("、".join(on[:2]), "、".join(kun[:2])) if x)
        if details:
            self.store.describe(ch, meaning, reading=reading)
        return {"text": ch, "on": on[:4], "kun": kun[:4], "meaning": meaning}

    def resolve_async(self, text: str) -> None:
        with self._lock:
            if text in self._busy:
                return
            self._busy.add(text)
        threading.Thread(target=self._resolve, args=(text,), daemon=True, name="lookup").start()

    def _resolve(self, text: str) -> None:
        try:
            item = self.store.get(text)
            if not item or item["meaning"]:
                return
            if item["kind"] == "kanji":
                self.kanji_info(text)
            else:
                self._resolve_word(item)
        except Exception as exc:  # noqa: BLE001 - bez sieci zostaje samo czytanie
            log.info("Nie udało się uzupełnić znaczenia %s: %s", text, exc)
        finally:
            self._busy.discard(text)

    def _resolve_word(self, item: dict) -> None:
        """Blok ze zdania (聞 / き) -> wpis Jisho, którego słowo i czytanie tak się zaczynają."""
        text, reading = item["text"], item["reading"]
        entries = self._jisho.search(text, limit=20)
        best = None
        for entry in entries:
            for jp in entry.get("japanese", []):
                word, kana = jp.get("word") or "", _to_hiragana(jp.get("reading") or "")
                if word.startswith(text) and (not reading or kana.startswith(reading)):
                    best = (entry, word, kana)
                    break
            if best:
                break
        if best is None:
            return
        entry, word, kana = best
        english = "; ".join(entry.get("senses", [{}])[0].get("english_definitions", [])[:4])
        meaning = english
        if self._deepl and english:
            meaning = self._deepl.translate_one(
                english, source_lang="EN",
                context=(f"English dictionary glosses of the Japanese word {word} ({kana}). Translate to "
                         "short Polish glosses: verbs as infinitives, adjectives masculine singular."),
            ).strip()
        self.store.describe(text, meaning, lemma=word, lemma_reading=kana)

    def _polish_kanji(self, ch: str, meanings: list[str]) -> str:
        if not meanings:
            return ""
        if self._deepl:
            from .jisho import polish_kanjiapi_meanings

            try:
                return polish_kanjiapi_meanings(meanings[:4], ch, self._deepl)
            except Exception:  # noqa: BLE001
                pass
        return ", ".join(meanings[:4])
