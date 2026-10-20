"""Wczytuje zlokalizowane definicje gramatyki z plikow JSON per JLPT level.

Format pliku data/grammar/{level}.json:
{
  "level": "N5",
  "points": [
    {
      "id": "n5-001",
      "title": "は (topic marker)",
      "structure": "Noun + は",
      "meaning": "Particle marking the topic of the sentence.",
      "explanation": "Long explanation...",
      "examples": [
        {"jp": "私は学生です。", "kana": "わたしはがくせいです。", "en": "I am a student."}
      ],
      "bunpro_url": "https://bunpro.jp/grammar_points/-wa"
    }
  ]
}
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .config import JLPT_LEVELS


@dataclass
class GrammarExample:
    jp: str
    kana: str = ""
    pl: str = ""

    @property
    def translation(self) -> str:
        return self.pl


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

    @property
    def search_blob(self) -> str:
        parts = [self.title, self.structure, self.meaning, self.explanation]
        for e in self.examples:
            parts.extend([e.jp, e.kana, e.pl])
        return " ".join(parts).lower()


class GrammarService:
    def __init__(self, grammar_dir: Path):
        self._dir = grammar_dir
        self._cache: dict[str, list[GrammarPoint]] = {}

    def _load_level(self, level: str) -> list[GrammarPoint]:
        if level in self._cache:
            return self._cache[level]
        path = self._dir / f"{level.lower()}.json"
        if not path.exists():
            self._cache[level] = []
            return []
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            self._cache[level] = []
            return []
        points: list[GrammarPoint] = []
        for entry in raw.get("points", []):
            examples = [_build_example(ex) for ex in entry.get("examples", [])]
            points.append(
                GrammarPoint(
                    id=entry["id"],
                    level=level,
                    title=entry["title"],
                    structure=entry.get("structure", ""),
                    meaning=entry.get("meaning", ""),
                    explanation=entry.get("explanation", ""),
                    examples=examples,
                    bunpro_url=entry.get("bunpro_url", ""),
                    lesson=entry.get("lesson", ""),
                    source=entry.get("source", ""),
                )
            )
        self._cache[level] = points
        return points

    def by_level(self, level: str) -> list[GrammarPoint]:
        return self._load_level(level)

    def get(self, level: str, point_id: str) -> GrammarPoint | None:
        for p in self._load_level(level):
            if p.id == point_id:
                return p
        return None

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


def _build_example(entry: dict) -> GrammarExample:
    """Tworzy GrammarExample, akceptujac zarowno nowe pole `pl` jak i stare `en`."""
    return GrammarExample(
        jp=entry.get("jp", ""),
        kana=entry.get("kana", ""),
        pl=entry.get("pl") or entry.get("en") or "",
    )
