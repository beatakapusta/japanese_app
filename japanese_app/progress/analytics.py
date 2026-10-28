"""Liczy ETA poziomu, prędkość nauki i metryki postępu."""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Iterable

from ..translator import WaniKaniClient
from .store import parse_iso


# Czas spędzany na każdym etapie SRS (w sekundach) do następnej recenzji.
SRS_INTERVALS = {
    1: 4 * 3600,        # Apprentice 1 -> 2 (4h)
    2: 8 * 3600,        # Apprentice 2 -> 3 (8h)
    3: 23 * 3600,       # Apprentice 3 -> 4 (~1d)
    4: 47 * 3600,       # Apprentice 4 -> Guru (~2d)
    5: 7 * 86400,       # Guru 1 -> 2
    6: 14 * 86400,      # Guru 2 -> Master
    7: 30 * 86400,      # Master -> Enlightened
    8: 120 * 86400,     # Enlightened -> Burned
}
# Poziomy 1-2 WaniKani mają przyspieszone interwały Apprentice.
ACCELERATED_LEVELS = (1, 2)
ACCELERATED_INTERVALS = {**SRS_INTERVALS, 1: 2 * 3600, 2: 4 * 3600, 3: 8 * 3600, 4: 23 * 3600}

GURU_STAGE = 5
LEVEL_PASS_THRESHOLD = 0.9  # 90% kanji w stage Guru+ zalicza poziom


def time_to_guru_seconds(
    srs_stage: int,
    available_at: datetime | None,
    now: datetime,
    accelerated: bool = False,
) -> float:
    """Oczekiwany czas (s) do osiągnięcia Guru zakładając bezbłędne recenzje.

    Na etapie s (1-4) `available_at` to termin najbliższej recenzji, po której
    element przechodzi na s+1 - liczymy więc czekanie + interwały etapów s+1..4.
    Etap 0 = lekcja jeszcze niezrobiona (zakładamy, że zostanie zrobiona od razu).
    """
    if srs_stage >= GURU_STAGE:
        return 0.0
    intervals = ACCELERATED_INTERVALS if accelerated else SRS_INTERVALS
    if srs_stage <= 0:
        return float(sum(intervals[s] for s in range(1, GURU_STAGE)))
    seconds = max(0.0, (available_at - now).total_seconds()) if available_at else 0.0
    return seconds + sum(intervals[s] for s in range(srs_stage + 1, GURU_STAGE))


@dataclass
class LevelPrediction:
    level: int
    kanji_total: int
    kanji_passed: int
    kanji_remaining: int
    threshold_count: int
    eta_seconds: float
    eta_days: float
    eta_at: datetime | None
    blocked_by_locked: int
    confidence: str  # "high" | "medium" | "low"

    @property
    def kanji_needed(self) -> int:
        """Ile kanji brakuje do progu awansu (90% na Guru+)."""
        return max(0, self.threshold_count - self.kanji_passed)

    def human_eta(self) -> str:
        if self.eta_at is None:
            return "brak danych"
        if self.kanji_needed == 0:
            return "próg osiągnięty - awans lada chwila"
        if self.eta_seconds < 3600:
            return "mniej niż 1h"
        if self.eta_days < 1:
            hours = self.eta_seconds / 3600
            return f"{hours:.1f}h"
        return f"{self.eta_days:.1f} dni"


def predict_level_completion(
    wk: WaniKaniClient,
    user_level: int,
    accuracy: float | None = None,
) -> LevelPrediction:
    """Predykcja na bazie aktualnego stanu kanji w obecnym poziomie.

    Kanji poziomu bierzemy z subjects - zablokowane kanji nie mają jeszcze
    assignmentu. Dla nich szacujemy: czas do Guru najwolniejszego składowego
    klucza (wtedy kanji się odblokowuje) + pełna ścieżka Apprentice.
    """
    now = datetime.now(timezone.utc)
    accelerated = user_level in ACCELERATED_LEVELS

    kanji = [
        s
        for s in wk.iter_subjects(types=("kanji",), levels=[user_level])
        if not s.get("data", {}).get("hidden_at")
    ]
    total = len(kanji)
    if total == 0:
        return LevelPrediction(
            level=user_level,
            kanji_total=0,
            kanji_passed=0,
            kanji_remaining=0,
            threshold_count=0,
            eta_seconds=0,
            eta_days=0,
            eta_at=None,
            blocked_by_locked=0,
            confidence="low",
        )

    component_ids = {
        cid for s in kanji for cid in s.get("data", {}).get("component_subject_ids", [])
    }
    subject_ids = sorted({s["id"] for s in kanji} | component_ids)
    assignments = {
        a["data"]["subject_id"]: a["data"]
        for a in wk.iter_assignments(subject_ids=subject_ids)
    }

    full_path = time_to_guru_seconds(0, None, now, accelerated)

    def seconds_left(data: dict) -> float:
        if _is_passed(data):
            return 0.0
        avail_raw = data.get("available_at")
        try:
            avail_dt = parse_iso(avail_raw) if avail_raw else None
        except ValueError:
            avail_dt = None
        return time_to_guru_seconds(data.get("srs_stage") or 0, avail_dt, now, accelerated)

    times: list[float] = []
    locked = 0
    passed = 0

    for subject in kanji:
        data = assignments.get(subject["id"])
        if data and _is_passed(data):
            passed += 1
            times.append(0.0)
            continue

        if data and data.get("unlocked_at"):
            seconds = seconds_left(data)
        else:
            locked += 1
            components = subject.get("data", {}).get("component_subject_ids", [])
            unlock_in = max(
                (seconds_left(assignments[c]) if c in assignments else full_path for c in components),
                default=0.0,
            )
            seconds = unlock_in + full_path

        if accuracy is not None and 0 < accuracy < 1:
            seconds /= accuracy
        times.append(seconds)

    times.sort()
    threshold_count = math.ceil(LEVEL_PASS_THRESHOLD * total)
    eta_seconds = times[threshold_count - 1]

    if locked > total * 0.3:
        confidence = "low"
    elif accuracy is not None and accuracy < 0.8:
        confidence = "medium"
    else:
        confidence = "high"

    return LevelPrediction(
        level=user_level,
        kanji_total=total,
        kanji_passed=passed,
        kanji_remaining=total - passed,
        threshold_count=threshold_count,
        eta_seconds=eta_seconds,
        eta_days=eta_seconds / 86400,
        eta_at=now + timedelta(seconds=eta_seconds),
        blocked_by_locked=locked,
        confidence=confidence,
    )


def _is_passed(data: dict) -> bool:
    return bool(data.get("passed_at")) or (data.get("srs_stage") or 0) >= GURU_STAGE


@dataclass
class VelocityStats:
    days: int
    avg_lessons_done_per_day: float
    avg_apprentice_to_guru_per_day: float
    avg_reviews_done_per_day: float
    accuracy_meaning: float | None
    accuracy_reading: float | None
    streak_days: int
    on_track: bool


def velocity(snapshots: Iterable[dict], window_days: int = 7) -> VelocityStats:
    """Oblicza prędkość nauki z różnic liczników narastających w snapshotach.

    Tempo liczymy z ostatnich `window_days` dni, streak - z całej podanej historii.
    Snapshoty sprzed dodania liczników (reviews_total = NULL) są pomijane.
    """
    all_snaps = sorted(snapshots, key=lambda s: s["taken_at"])
    latest = all_snaps[-1] if all_snaps else {}
    accuracy_meaning = latest.get("accuracy_meaning")
    accuracy_reading = latest.get("accuracy_reading")

    snaps = [s for s in all_snaps if s.get("reviews_total") is not None]
    streak = _calc_streak(snaps)

    window_start = parse_iso(snaps[-1]["taken_at"]) - timedelta(days=window_days) if snaps else None
    recent = [s for s in snaps if parse_iso(s["taken_at"]) >= window_start] if snaps else []

    if len(recent) < 2:
        return VelocityStats(
            days=0,
            avg_lessons_done_per_day=0,
            avg_apprentice_to_guru_per_day=0,
            avg_reviews_done_per_day=0,
            accuracy_meaning=accuracy_meaning,
            accuracy_reading=accuracy_reading,
            streak_days=streak,
            on_track=False,
        )

    first, last = recent[0], recent[-1]
    span_days = max(
        1.0, (parse_iso(last["taken_at"]) - parse_iso(first["taken_at"])).total_seconds() / 86400
    )

    def per_day(key: str) -> float:
        return round(max(0, (last.get(key) or 0) - (first.get(key) or 0)) / span_days, 2)

    reviews_per_day = per_day("reviews_total")
    guru_per_day = per_day("passed_total")

    return VelocityStats(
        days=int(span_days),
        avg_lessons_done_per_day=per_day("lessons_total"),
        avg_apprentice_to_guru_per_day=guru_per_day,
        avg_reviews_done_per_day=reviews_per_day,
        accuracy_meaning=accuracy_meaning,
        accuracy_reading=accuracy_reading,
        streak_days=streak,
        on_track=guru_per_day >= 1.0 or reviews_per_day >= 30,
    )


def _local_date(iso: str) -> date:
    return parse_iso(iso).astimezone().date()


def _calc_streak(snaps: list[dict]) -> int:
    """Liczba kolejnych dni z co najmniej jedna zrobiona recenzja.

    Dzień jest aktywny, gdy reviews_total wzrósł między snapshotami (przypisujemy
    to do dnia późniejszego snapshotu, w czasie lokalnym) albo gdy pomiar zapisał recenzje
    tego dnia (raw["reviews_by_day"] - działa też dla dni bez pomiaru). Brak recenzji
    dzisiaj jeszcze nie przerywa serii - liczymy wtedy od wczoraj.
    """
    active: set[date] = set()
    for prev, curr in zip(snaps, snaps[1:]):
        if (curr.get("reviews_total") or 0) > (prev.get("reviews_total") or 0):
            active.add(_local_date(curr["taken_at"]))
    for snap in snaps:
        by_day = (json.loads(snap.get("raw_json") or "{}").get("reviews_by_day") or {}).get("days") or {}
        active.update(date.fromisoformat(day) for day, count in by_day.items() if count)

    day = datetime.now().astimezone().date()
    if day not in active:
        day -= timedelta(days=1)
    streak = 0
    while day in active:
        streak += 1
        day -= timedelta(days=1)
    return streak
