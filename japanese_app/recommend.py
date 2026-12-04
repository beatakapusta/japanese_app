"""Łączy postęp kanji z WaniKani z gramatyką JLPT: co jest "na teraz".

- Pokrycie poziomu JLPT = jaki procent jego kanji znasz (Guru+ w WaniKani).
- Poziom "na teraz" = najwyższy poziom z pokryciem >= `COVERAGE_READY`
  (albo N5, gdy żaden). Przykłady jego gramatyki w większości przeczytasz.
- Czytelność punktu gramatyki - dwa tryby do wyboru w UI:
  "sentences" (domyślny): co najmniej READY_SENTENCES zdań przeczytasz w całości,
  "kanji": znasz co najmniej READY_KANJI_RATIO kanji z przykładów.
  "Prawie gotowe" = do progu brakuje 1-2 kanji (`to_learn` - których dokładnie).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .config import JLPT_LEVELS
from .furigana import kanji_in
from .grammar import GrammarPoint, GrammarService
from .kanji import KanjiService
from .wk_progress import WaniKaniProgress

COVERAGE_READY = 0.6
ALMOST_READY_MAX_MISSING = 2

MODE_SENTENCES = "sentences"
MODE_KANJI = "kanji"
READY_SENTENCES = 3
READY_KANJI_RATIO = 0.8
READABILITY_MODES = {
    MODE_SENTENCES: f"co najmniej {READY_SENTENCES} zdania przeczytasz w całości",
    MODE_KANJI: f"znasz co najmniej {round(READY_KANJI_RATIO * 100)}% kanji z przykładów",
}


@dataclass
class LevelCoverage:
    level: str
    known: int
    total: int

    @property
    def ratio(self) -> float:
        return self.known / self.total if self.total else 0.0

    @property
    def pct(self) -> int:
        return round(100 * self.ratio)


@dataclass
class MissingKanji:
    character: str
    wk_level: int | None  # None = spoza WaniKani
    status: str


@dataclass
class PointReadability:
    point: GrammarPoint
    mode: str
    kanji_total: int
    sentences_total: int
    sentences_readable: int
    missing: list[MissingKanji] = field(default_factory=list)  # wszystkie nieznane
    to_learn: list[MissingKanji] = field(default_factory=list)  # brakujące do progu

    @property
    def known(self) -> int:
        return self.kanji_total - len(self.missing)

    @property
    def pct(self) -> int:
        """Procent znanych kanji; przykłady bez kanji są w pełni czytelne."""
        return round(100 * self.known / self.kanji_total) if self.kanji_total else 100

    @property
    def ready(self) -> bool:
        return not self.to_learn


def level_coverage(kanji: KanjiService, wk: WaniKaniProgress) -> list[LevelCoverage]:
    out: list[LevelCoverage] = []
    for level in JLPT_LEVELS:
        summary = wk.summary(kanji.list_for_level(level))
        if summary:
            out.append(LevelCoverage(level, summary["known"], summary["total"]))
    return out


def target_level(coverages: list[LevelCoverage]) -> str:
    """Najwyższy poziom (N5 -> N1) z pokryciem >= COVERAGE_READY, domyślnie N5."""
    target = JLPT_LEVELS[0]
    for cov in coverages:
        if cov.total and cov.ratio >= COVERAGE_READY:
            target = cov.level
    return target


def next_level(level: str) -> str | None:
    idx = JLPT_LEVELS.index(level)
    return JLPT_LEVELS[idx + 1] if idx + 1 < len(JLPT_LEVELS) else None


def point_readability(
    point: GrammarPoint, wk: WaniKaniProgress, mode: str = MODE_SENTENCES
) -> PointReadability:
    sentence_kanji = [kanji_in(ex.jp) for ex in point.examples]
    chars = list(dict.fromkeys(ch for kanji in sentence_kanji for ch in kanji))
    missing: list[MissingKanji] = []
    for ch in chars:
        status = wk.status(ch)
        if status == "known":
            continue
        kp = wk.get(ch)
        missing.append(MissingKanji(ch, kp.level if kp else None, status or "unknown"))
    # Najpierw to, co najszybciej poznasz w WaniKani.
    missing.sort(key=lambda m: (m.wk_level is None, m.wk_level or 0))
    unknown = {m.character for m in missing}
    sentence_unknown = [set(kanji) & unknown for kanji in sentence_kanji]
    readable = sum(1 for u in sentence_unknown if not u)

    if mode == MODE_KANJI:
        needed = max(0, math.ceil(READY_KANJI_RATIO * len(chars)) - (len(chars) - len(missing)))
        to_learn = missing[:needed]
    else:
        needed = min(READY_SENTENCES, len(point.examples)) - readable
        # Zdania najbliższe przeczytania - ich brakujące kanji odblokują punkt.
        closest = sorted((u for u in sentence_unknown if u), key=len)[:max(0, needed)]
        unlock = set().union(*closest) if closest else set()
        to_learn = [m for m in missing if m.character in unlock]

    return PointReadability(
        point=point,
        mode=mode,
        kanji_total=len(chars),
        sentences_total=len(point.examples),
        sentences_readable=readable,
        missing=missing,
        to_learn=to_learn,
    )


def readability_by_id(
    points: list[GrammarPoint], wk: WaniKaniProgress, mode: str = MODE_SENTENCES
) -> dict[str, PointReadability]:
    """Czytelność dla listy punktów (pusty słownik bez danych WaniKani)."""
    if not wk.loaded:
        return {}
    return {p.id: point_readability(p, wk, mode) for p in points}


@dataclass
class Recommendations:
    mode: str
    in_reviews: int  # punkty poziomu "na teraz", które już masz w powtórkach
    coverages: list[LevelCoverage]
    level: str
    next_level: str | None
    ready: list[PointReadability]
    almost_ready: list[PointReadability]
    total_points: int

    @property
    def cumulative(self) -> dict[str, LevelCoverage]:
        """Pokrycie razem z niższymi poziomami (egzamin N3 obejmuje kanji N5 i N4): poziom -> suma."""
        out: dict[str, LevelCoverage] = {}
        known = total = 0
        for cov in self.coverages:
            known, total = known + cov.known, total + cov.total
            out[cov.level] = LevelCoverage(cov.level, known, total)
        return out


def recommend(
    grammar: GrammarService,
    kanji: KanjiService,
    wk: WaniKaniProgress,
    mode: str = MODE_SENTENCES,
    learned: set[tuple[str, str]] | None = None,
) -> Recommendations | None:
    """None, gdy nie ma jeszcze danych z WaniKani.

    `learned` - (poziom, id) punktów już w powtórkach; nie polecamy ich ponownie.
    """
    if not wk.loaded:
        return None
    coverages = level_coverage(kanji, wk)
    level = target_level(coverages)
    learned = learned or set()
    all_points = grammar.by_level(level)
    points = [p for p in all_points if (level, p.id) not in learned]
    # sort stabilny: przy równej czytelności zostaje kolejność nauki z pliku
    scored = [point_readability(p, wk, mode) for p in points]
    ready = [r for r in scored if r.ready]
    almost = sorted(
        (r for r in scored if 0 < len(r.to_learn) <= ALMOST_READY_MAX_MISSING),
        key=lambda r: len(r.to_learn),
    )
    return Recommendations(
        mode=mode,
        in_reviews=len(all_points) - len(points),
        coverages=coverages,
        level=level,
        next_level=next_level(level),
        ready=ready,
        almost_ready=almost,
        total_points=len(all_points),
    )
