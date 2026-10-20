"""Wczytuje definicje gramatyki z plikow JSON per poziom JLPT.

Dwa zrodla:
- data/grammar/{level}.json - wlasny, kuratorowany zestaw (trafia do gita),
- data/grammar/imported/{level}.json - punkty zaimportowane z Bunpro (git je
  pomija - tresci Bunpro sa tylko do uzytku wlasnego).

Gdy zaimportowany punkt ma ten sam wzorzec co wlasny (np. "は"), wlasny opis
wygrywa, a zdania przykladowe z importu sa do niego dokladane.

Format punktu:
{
  "id": "n5-001",
  "title": "は (partykuła tematu)",
  "structure": "Rzeczownik + は",
  "meaning": "Partykuła oznaczająca temat zdania.",
  "explanation": "Dłuższe wyjaśnienie...",
  "examples": [
    {"jp": "私は学生です。", "kana": "わたしはがくせいです。", "pl": "Jestem studentką."}
  ],
  "bunpro_url": "https://bunpro.jp/grammar_points/..."
}
Import z Bunpro dodaje "pattern", "meaning_en", "explanation_en" i "en" w przykladach -
polskie tlumaczenia objasnien i zdan powstaja dopiero przy otwarciu punktu.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .config import JLPT_LEVELS

IMPORTED_SUBDIR = "imported"
_PATTERN_NOISE_RE = re.compile(r"[~〜～\s]")


@dataclass
class GrammarExample:
    jp: str
    kana: str = ""
    pl: str = ""
    en: str = ""

    @property
    def translation(self) -> str:
        return self.pl or self.en


@dataclass
class GrammarPoint:
    id: str
    level: str
    title: str
    structure: str = ""
    meaning: str = ""
    explanation: str = ""
    examples: list[GrammarExample] = field(default_factory=list)
    bunpro_url: str = ""
    lesson: str = ""
    source: str = ""
    pattern: str = ""
    explanation_en: str = ""

    @property
    def search_blob(self) -> str:
        parts = [self.title, self.structure, self.meaning, self.explanation or self.explanation_en]
        for e in self.examples:
            parts.extend([e.jp, e.kana, e.translation])
        return " ".join(parts).lower()

    @property
    def display_pattern(self) -> str:
        """Sam wzorzec, np. "~ても" - do list i nawigacji."""
        return self.pattern or self.title.split(" (")[0]

    @property
    def short_meaning(self) -> str:
        """Krotki opis: dla wlasnych punktow to, co w nawiasie tytulu."""
        if not self.pattern and " (" in self.title and self.title.endswith(")"):
            return self.title.split(" (", 1)[1][:-1]
        return self.meaning

    @property
    def pattern_key(self) -> str:
        """Wzorzec do wykrywania duplikatow miedzy wlasnym zestawem a importem."""
        raw = self.pattern or self.title.split(" (")[0]
        return _PATTERN_NOISE_RE.sub("", raw)


class GrammarService:
    def __init__(self, grammar_dir: Path):
        self._dir = grammar_dir
        self._cache: dict[str, list[GrammarPoint]] = {}

    def _read(self, path: Path, level: str) -> list[GrammarPoint]:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        return [_build_point(entry, level) for entry in raw.get("points", [])]

    def _load_level(self, level: str) -> list[GrammarPoint]:
        if level in self._cache:
            return self._cache[level]
        own = self._read(self._dir / f"{level.lower()}.json", level)
        imported = self._read(self._dir / IMPORTED_SUBDIR / f"{level.lower()}.json", level)

        by_pattern = {p.pattern_key: p for p in own}
        own_ids = {p.id for p in own}
        points = list(own)
        for p in imported:
            twin = by_pattern.get(p.pattern_key)
            if twin is not None:
                known = {e.jp for e in twin.examples}
                twin.examples.extend(e for e in p.examples if e.jp not in known)
                twin.bunpro_url = twin.bunpro_url or p.bunpro_url
            elif p.id not in own_ids:
                points.append(p)
        self._cache[level] = points
        return points

    def by_level(self, level: str) -> list[GrammarPoint]:
        return self._load_level(level)

    def get(self, level: str, point_id: str) -> GrammarPoint | None:
        for p in self._load_level(level):
            if p.id == point_id:
                return p
        return None

    def neighbors(
        self, level: str, point_id: str
    ) -> tuple[GrammarPoint | None, GrammarPoint | None, int, int]:
        """(poprzedni, nastepny, numer punktu od 1, liczba punktow) w kolejnosci listy."""
        points = self._load_level(level)
        idx = next(i for i, p in enumerate(points) if p.id == point_id)
        prev = points[idx - 1] if idx > 0 else None
        nxt = points[idx + 1] if idx + 1 < len(points) else None
        return prev, nxt, idx + 1, len(points)

    def grouped(self, level: str) -> list[tuple[str, list[tuple[int, GrammarPoint]]]]:
        """Punkty pogrupowane wg lekcji (kolejnosc zachowana), z numerem na liscie."""
        groups: list[tuple[str, list[tuple[int, GrammarPoint]]]] = []
        for number, p in enumerate(self._load_level(level), 1):
            label = p.lesson or "Twoje punkty"
            if not groups or groups[-1][0] != label:
                groups.append((label, []))
            groups[-1][1].append((number, p))
        return groups

    def search(self, query: str, level: str | None = None) -> list[GrammarPoint]:
        q = query.strip().lower()
        if not q:
            return []
        levels = [level] if level else JLPT_LEVELS
        out: list[GrammarPoint] = []
        for lvl in levels:
            for p in self._load_level(lvl):
                if q in p.search_blob:
                    out.append(p)
        return out

    def stats(self) -> dict[str, int]:
        return {lvl: len(self._load_level(lvl)) for lvl in JLPT_LEVELS}

    def reload(self) -> None:
        """Czysci cache - wymusza ponowne odczytanie JSON-ow z dysku."""
        self._cache.clear()


def _build_point(entry: dict, level: str) -> GrammarPoint:
    return GrammarPoint(
        id=entry["id"],
        level=level,
        title=entry["title"],
        structure=entry.get("structure", ""),
        meaning=entry.get("meaning", ""),
        explanation=entry.get("explanation", ""),
        examples=[
            GrammarExample(
                jp=ex.get("jp", ""),
                kana=ex.get("kana", ""),
                pl=ex.get("pl", ""),
                en=ex.get("en", ""),
            )
            for ex in entry.get("examples", [])
        ],
        bunpro_url=entry.get("bunpro_url", ""),
        lesson=entry.get("lesson", ""),
        source=entry.get("source", ""),
        pattern=entry.get("pattern", ""),
        explanation_en=entry.get("explanation_en", ""),
    )
