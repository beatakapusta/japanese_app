"""Sztuczne odpowiedniki zewnętrznych API (WaniKani, DeepL) do testów."""
from __future__ import annotations

import re
import threading
import time


def fake_polish(text: str) -> str:
    """'PL:' + tekst; w cudzysłowie - jak DeepL: 船: "ship" -> 船: „PL:ship”."""
    if '"' in text:
        return re.sub(r'"([^"]*)"', r"„PL:\1”", text)
    return "PL:" + text


class FakeDeepL:
    """Tłumaczy na 'PL:' + tekst (fake_polish) i zapisuje każde zapytanie (z kontekstem)."""

    def __init__(self, delay: float = 0.0, used: int = 0, limit: int = 500_000):
        self.delay = delay
        self.used = used
        self.limit = limit
        self.calls: list[tuple[list[str], str]] = []
        self.glossaries: list = []  # glosariusz przekazany w każdym zapytaniu (albo None)
        self.flushed = False
        self.translated: set[str] = set()  # "cache": cached_only przepuszcza tylko te teksty
        self._lock = threading.Lock()

    def usage(self) -> dict:
        return {"character_count": self.used, "character_limit": self.limit}

    def translate_many(self, texts, cached_only=False, **kwargs) -> list[str]:
        if cached_only:
            if not set(texts) <= self.translated:
                from japanese_app.translator.cache import NotCached

                raise NotCached("FakeDeepL: brak w cache")
            return [fake_polish(t) for t in texts]
        if self.delay:
            time.sleep(self.delay)
        with self._lock:
            self.calls.append((list(texts), kwargs.get("context") or ""))
            self.glossaries.append(kwargs.get("glossary"))
            self.translated.update(texts)
        return [fake_polish(t) for t in texts]

    def translate_one(self, text, **kwargs) -> str:
        return self.translate_many([text], **kwargs)[0]

    def flush(self) -> None:
        self.flushed = True


class FakeWaniKani:
    """Konto WaniKani w pamięci: subjects, assignmenty, study_materials, statystyki."""

    def __init__(self, subjects=(), assignments=(), materials=(), review_stats=(), user_level=1,
                 level_progressions=()):
        self.subjects = list(subjects)
        self.level_progressions = list(level_progressions)  # słowniki "data" (level, started_at, ...)
        self.assignments = list(assignments)  # słowniki "data" assignmentu (z subject_id)
        self.materials = list(materials)
        self.review_stats = list(review_stats)
        self.user_level = user_level
        self.writes: list[tuple[int, dict]] = []
        self.material_requests: list[list[int] | None] = []

    def get_user(self) -> dict:
        return {"level": self.user_level, "username": "test"}

    def get_summary(self) -> dict:
        return {"reviews": [{"subject_ids": [1, 2, 3]}], "lessons": [{"subject_ids": [9]}]}

    def iter_subjects(self, types=None, levels=None, ids=None):
        yield from self.subjects

    def iter_assignments(self, subject_types=None, levels=None, subject_ids=None, **_):
        for data in self.assignments:
            if subject_ids is None or data["subject_id"] in subject_ids:
                yield {"data": data}

    def iter_level_progressions(self):
        for data in self.level_progressions:
            yield {"data": data}

    def iter_review_statistics(self):
        for stat in self.review_stats:  # "data_updated_at" w API jest obok "data"
            yield {"data": stat, "data_updated_at": stat.get("data_updated_at")}

    def iter_study_materials(self, subject_ids=None):
        self.material_requests.append(subject_ids)
        for m in self.materials:
            if subject_ids is None or m["data"]["subject_id"] in subject_ids:
                yield m

    def upsert_study_material(self, subject_id, existing=None, **kwargs):
        self.writes.append((subject_id, kwargs))
        return {}, ("updated" if existing else "created")


def kanji_subject(subject_id: int, characters: str, level: int = 1, **data) -> dict:
    """Subject kanji w formacie API WaniKani (do translatora)."""
    return {
        "id": subject_id,
        "object": "kanji",
        "data": {
            "characters": characters,
            "level": level,
            "meanings": [{"meaning": f"meaning-{subject_id}"}],
            "meaning_mnemonic": f"<kanji>Mnemonic</kanji> {subject_id}",
            "reading_mnemonic": f"<reading>よみ</reading> {subject_id}",
            **data,
        },
    }
