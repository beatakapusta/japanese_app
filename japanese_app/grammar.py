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
polskie tlumaczenia objasnien i zdan powstaja dopiero przy otwarciu punktu. Zdania
cwiczeniowe Bunpro maja tez dane do powtorek: "cloze" (zdanie z luka ＿＿),
"answers" (poprawne odpowiedzi), "prompt" (slowo do odmiany), "tense" (wymagana
forma) i "near_misses" (prawie dobre odpowiedzi -> podpowiedz po angielsku).
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from .config import JLPT_LEVELS
from .furigana import has_japanese
from .romaji import kana_variants, to_hiragana

IMPORTED_SUBDIR = "imported"
_PATTERN_NOISE_RE = re.compile(r"[~〜～\s]")
_VARIANT_SPLIT_RE = re.compile(r"[/・,、\s\[\]［］+]+")  # "Verb[て]" -> Verb, て
_VARIANT_NOISE_RE = re.compile(r"[~〜～]|\(.*?\)|（.*?）")

# Ranking wynikow wyszukiwania: im mniejszy, tym wyzej.
TIER_EXACT, TIER_PATTERN, TIER_MEANING, TIER_EXPLANATION, TIER_EXAMPLES = range(5)
# Krotkie zapytania pasuja do wszystkiego - tniemy szum:
LATIN_MIN_LEN = 3  # "te", "wa" - tylko jako romaji, nie poczatek polskich slow
# "te form", "masu-form", "forma te": slowo "form/forma" + romaji samej formy
_FORM_WORD_RE = re.compile(r"\bform(a|y|ie|e|s)?\b")
# Formy, ktore Bunpro nazywa po angielsku ("る-Verb (Negative)", "Verb[volitional]").
FORM_LABELS = {
    "nai": "negative",
    "ta": "past",
    "jisho": "dictionary",
    "you": "volitional",
    "ou": "volitional",
}
JAPANESE_MIN_LEN_FOR_TEXT = 2  # "は" - tylko we wzorcach, nie w objasnieniach i zdaniach
ROMAJI_MIN_LEN_FOR_EXAMPLES = 3  # "mimo" -> みも nie szuka w zdaniach, "taberu" -> たべる tak


CLOZE_BLANK = "＿＿"


@dataclass
class GrammarExample:
    jp: str
    kana: str = ""
    pl: str = ""
    en: str = ""
    cloze: str = ""
    answers: list[str] = field(default_factory=list)
    prompt: str = ""
    prompt_kana: str = ""
    tense: str = ""
    near_misses: dict[str, str] = field(default_factory=dict)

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
    def pattern_variants(self) -> list[str]:
        """Formy wzorca, najdluzsze pierwsze ("~わりに(は)" -> ["わりに"], "如く・如き" -> 2)."""
        parts = _VARIANT_SPLIT_RE.split(_VARIANT_NOISE_RE.sub("", self.display_pattern))
        return sorted({p for p in parts if p}, key=len, reverse=True)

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

    def search(self, query: str, level: str | None = None) -> list[tuple[int, GrammarPoint]]:
        """Punkty pasujace do zapytania jako (poziom dopasowania, punkt), najlepsze pierwsze.

        Zapytanie japonskie lub romaji ("temo" -> ても) szuka we wzorcach, objasnieniach
        i przykladach; polskie/angielskie - w znaczeniu i objasnieniu, od poczatku
        slowa i bez wzgledu na ogonki ("jesli" znajdzie "jeśli").
        """
        q = query.strip()
        if not q:
            return []
        is_japanese = has_japanese(q)
        form_kana, form_labels = ([], []) if is_japanese else _form_query(q)
        japanese = [_normalize_jp(q)] if is_japanese else kana_variants(q) or form_kana
        latin = "" if is_japanese else _fold(q)
        word_re = re.compile(r"(?<!\w)" + re.escape(latin)) if len(latin) >= LATIN_MIN_LEN else None
        examples_min = JAPANESE_MIN_LEN_FOR_TEXT if is_japanese else ROMAJI_MIN_LEN_FOR_EXAMPLES

        found: list[tuple[int, int, GrammarPoint]] = []
        levels = [level] if level else JLPT_LEVELS
        position = 0
        for lvl in levels:
            for p in self._load_level(lvl):
                position += 1
                tier = _match_tier(p, japanese, form_labels, word_re, examples_min)
                if tier is not None:
                    found.append((tier, position, p))
        found.sort(key=lambda t: (t[0], t[1]))
        return [(tier, p) for tier, _, p in found]

    def stats(self) -> dict[str, int]:
        return {lvl: len(self._load_level(lvl)) for lvl in JLPT_LEVELS}

    def reload(self) -> None:
        """Czysci cache - wymusza ponowne odczytanie JSON-ow z dysku."""
        self._cache.clear()


def _normalize_jp(text: str) -> str:
    """Bez ~ i spacji, katakana -> hiragana (ても = テモ)."""
    text = _PATTERN_NOISE_RE.sub("", text)
    return "".join(chr(ord(c) - 0x60) if "\u30a1" <= c <= "\u30f6" else c for c in text)


def _fold(text: str) -> str:
    """Male litery bez polskich znakow, lacznik jak spacja: "Te-forma" -> "te forma"."""
    text = unicodedata.normalize("NFD", text.lower().replace("ł", "l").replace("-", " "))
    return "".join(c for c in text if not unicodedata.combining(c))


def _form_query(query: str) -> tuple[list[str], list[str]]:
    """Zapytanie o forme: "te form", "masu-form", "forma te", "past form".

    Zwraca (kana formy, angielskie nazwy z Bunpro), np. "nai form" -> (["ない"], ["negative"]).
    """
    folded = _fold(query).strip()
    core = _FORM_WORD_RE.sub(" ", folded).strip()
    if not core or core == folded:
        return [], []
    label = FORM_LABELS.get(core, core)
    labels = [label] if label in FORM_LABELS.values() or to_hiragana(label) is None else []
    return kana_variants(core), labels


def _match_tier(
    p: GrammarPoint, japanese: list[str], form_labels: list[str], word_re, examples_min: int
) -> int | None:
    if form_labels:
        folded = _fold(p.display_pattern)
        if any(re.search(r"[(\[［]" + re.escape(label), folded) for label in form_labels):
            return TIER_EXACT
    if japanese:
        variants = {_normalize_jp(v) for v in p.pattern_variants} | {_normalize_jp(p.display_pattern)}
        pattern = _normalize_jp(p.display_pattern)
        if any(q in variants for q in japanese):
            return TIER_EXACT
        if any(q in pattern for q in japanese):
            return TIER_PATTERN
    if word_re and word_re.search(_fold(f"{p.short_meaning} {p.meaning} {p.title}")):
        return TIER_MEANING
    if word_re and word_re.search(_fold(f"{p.structure} {p.explanation} {p.explanation_en}")):
        return TIER_EXPLANATION
    text_queries = [q for q in japanese if len(q) >= JAPANESE_MIN_LEN_FOR_TEXT]
    if any(q in _normalize_jp(f"{p.structure} {p.explanation} {p.explanation_en}") for q in text_queries):
        return TIER_EXPLANATION
    example_queries = [q for q in japanese if len(q) >= examples_min]
    if any(q in _normalize_jp(ex.jp) or q in _normalize_jp(ex.kana)
           for ex in p.examples for q in example_queries):
        return TIER_EXAMPLES
    return None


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
                cloze=ex.get("cloze", ""),
                answers=list(ex.get("answers", [])),
                prompt=ex.get("prompt", ""),
                prompt_kana=ex.get("prompt_kana", ""),
                tense=ex.get("tense", ""),
                near_misses=dict(ex.get("near_misses", {})),
            )
            for ex in entry.get("examples", [])
        ],
        bunpro_url=entry.get("bunpro_url", ""),
        lesson=entry.get("lesson", ""),
        source=entry.get("source", ""),
        pattern=entry.get("pattern", ""),
        explanation_en=entry.get("explanation_en", ""),
    )
