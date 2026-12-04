"""Pobiera aktualny stan z WaniKani i tworzy snapshot do zapisu."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from ..translator import WaniKaniClient
from .store import parse_iso


# Stage 1-4 = Apprentice, 5-6 = Guru, 7 = Master, 8 = Enlightened, 9 = Burned.
APPRENTICE_STAGES = {1, 2, 3, 4}
GURU_STAGES = {5, 6}
MASTER_STAGE = 7
ENLIGHTENED_STAGE = 8
BURNED_STAGE = 9
# Tyle dni wstecz zapisujemy w pomiarze recenzje i lekcje dzień po dniu
# (raw["reviews_by_day"], raw["lessons_by_day"]).
REVIEW_DAYS_WINDOW = 14
# Tyle dni do przodu zapisujemy kolejkę recenzji (raw["wk_queue"]) - do planu dnia w "Moim planie".
QUEUE_DAYS_AHEAD = 30


@dataclass
class Snapshot:
    taken_at: str
    level: int
    reviews_available: int = 0
    lessons_available: int = 0
    apprentice_count: int = 0
    guru_count: int = 0
    master_count: int = 0
    enlightened_count: int = 0
    burned_count: int = 0
    level_kanji_total: int = 0
    level_kanji_passed: int = 0
    reviews_total: int = 0
    lessons_total: int = 0
    passed_total: int = 0
    accuracy_meaning: float | None = None
    accuracy_reading: float | None = None
    raw: dict = field(default_factory=dict)

    @property
    def accuracy(self) -> float | None:
        """Łączna skuteczność (średnia znaczeń i czytań, z tych, które są znane)."""
        values = [a for a in (self.accuracy_meaning, self.accuracy_reading) if a is not None]
        return sum(values) / len(values) if values else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "taken_at": self.taken_at,
            "level": self.level,
            "reviews_available": self.reviews_available,
            "lessons_available": self.lessons_available,
            "apprentice_count": self.apprentice_count,
            "guru_count": self.guru_count,
            "master_count": self.master_count,
            "enlightened_count": self.enlightened_count,
            "burned_count": self.burned_count,
            "level_kanji_total": self.level_kanji_total,
            "level_kanji_passed": self.level_kanji_passed,
            "reviews_total": self.reviews_total,
            "lessons_total": self.lessons_total,
            "passed_total": self.passed_total,
            "accuracy_meaning": self.accuracy_meaning,
            "accuracy_reading": self.accuracy_reading,
            "raw": self.raw,
        }


def take_snapshot(wk: WaniKaniClient) -> Snapshot:
    user = wk.get_user()
    summary = wk.get_summary()

    level: int = user.get("level", 1)
    reviews_available = sum(
        len(item.get("subject_ids", [])) for item in summary.get("reviews", [])[:1]
    )
    lessons_available = sum(
        len(item.get("subject_ids", [])) for item in summary.get("lessons", [])
    )

    counts = {"apprentice": 0, "guru": 0, "master": 0, "enlightened": 0, "burned": 0}
    lessons_total = 0
    passed_ids: set[int] = set()
    # Kolejka recenzji: zaległe wg etapu i nadchodzące wg dnia (czas lokalny) i etapu.
    now = datetime.now(timezone.utc)
    queue_until = now + timedelta(days=QUEUE_DAYS_AHEAD)
    overdue: Counter[str] = Counter()
    upcoming: dict[str, Counter[str]] = {}
    # Recenzje i lekcje dzień po dniu (czas lokalny) z ostatnich REVIEW_DAYS_WINDOW dni.
    since = datetime.now().astimezone().date() - timedelta(days=REVIEW_DAYS_WINDOW - 1)
    started_on: Counter[str] = Counter()  # lekcje: dzień rozpoczęcia elementu

    for asg in wk.iter_assignments():
        data = asg.get("data", {})
        if data.get("available_at") and 1 <= (data.get("srs_stage") or 0) < BURNED_STAGE:
            due = parse_iso(data["available_at"])
            if due <= now:
                overdue[str(data["srs_stage"])] += 1
            elif due < queue_until:
                day = due.astimezone().date().isoformat()
                upcoming.setdefault(day, Counter())[str(data["srs_stage"])] += 1
        if data.get("started_at"):
            lessons_total += 1
            started = parse_iso(data["started_at"]).astimezone().date()
            if started >= since:
                started_on[started.isoformat()] += 1
        if data.get("passed_at"):
            passed_ids.add(data.get("subject_id"))
        stage = data.get("srs_stage")
        if stage is None:
            continue
        if stage in APPRENTICE_STAGES:
            counts["apprentice"] += 1
        elif stage in GURU_STAGES:
            counts["guru"] += 1
        elif stage == MASTER_STAGE:
            counts["master"] += 1
        elif stage == ENLIGHTENED_STAGE:
            counts["enlightened"] += 1
        elif stage == BURNED_STAGE:
            counts["burned"] += 1

    # Assignmenty nie mają pola "level" - elementy poziomu bierzemy z subjects
    # (też te jeszcze zablokowane, które nie mają assignmentu).
    level_subjects = [s for s in wk.iter_subjects(levels=[level]) if not s.get("data", {}).get("hidden_at")]
    level_kanji_ids = {s["id"] for s in level_subjects if s.get("object") == "kanji"}

    # Statystyka elementu zmienia się przy każdej jego recenzji - data ostatniej zmiany mówi,
    # którego dnia (czas lokalny) element był ostatnio powtarzany. Dzięki temu dni bez
    # pomiaru (aplikacja wyłączona) też dostają swoje recenzje.
    reviewed_on: Counter[str] = Counter()
    correct_m = total_m = correct_r = total_r = 0
    for stat in wk.iter_review_statistics():
        if stat.get("data_updated_at"):
            day = parse_iso(stat["data_updated_at"]).astimezone().date()
            if day >= since:
                reviewed_on[day.isoformat()] += 1
        d = stat.get("data", {})
        correct_m += d.get("meaning_correct", 0)
        total_m += d.get("meaning_correct", 0) + d.get("meaning_incorrect", 0)
        correct_r += d.get("reading_correct", 0)
        total_r += d.get("reading_correct", 0) + d.get("reading_incorrect", 0)

    accuracy_meaning = (correct_m / total_m) if total_m else None
    accuracy_reading = (correct_r / total_r) if total_r else None

    return Snapshot(
        taken_at=datetime.now(timezone.utc).isoformat(),
        level=level,
        reviews_available=reviews_available,
        lessons_available=lessons_available,
        apprentice_count=counts["apprentice"],
        guru_count=counts["guru"],
        master_count=counts["master"],
        enlightened_count=counts["enlightened"],
        burned_count=counts["burned"],
        level_kanji_total=len(level_kanji_ids),
        level_kanji_passed=len(level_kanji_ids & passed_ids),
        reviews_total=correct_m,
        lessons_total=lessons_total,
        passed_total=len(passed_ids),
        accuracy_meaning=accuracy_meaning,
        accuracy_reading=accuracy_reading,
        raw={
            "summary": {
                "reviews_count": len(summary.get("reviews", [])),
                "lessons_count": len(summary.get("lessons", [])),
                "next_reviews_at": summary.get("next_reviews_at"),
            },
            "user": {
                "username": user.get("username"),
                "started_at": user.get("started_at"),
            },
            "reviews_by_day": {"since": since.isoformat(), "days": dict(reviewed_on)},
            "lessons_by_day": {"since": since.isoformat(), "days": dict(started_on)},
            "wk_queue": {"overdue": dict(overdue),
                         "upcoming": {day: dict(c) for day, c in sorted(upcoming.items())}},
            "level_items_total": len(level_subjects),
        },
    )
