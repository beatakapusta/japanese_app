"""Generuje plan nauki - dzienny i tygodniowy - na bazie biezacego stanu i celow."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from .analytics import LevelPrediction, VelocityStats


# Maks. zalecane lekcje dziennie zaleznie od liczby Apprentice (heurystyka):
# duza liczba Apprentice = duzo recenzji = lepiej nie dokladac.
def recommended_lessons(apprentice_count: int, lessons_available: int) -> int:
    if lessons_available <= 0:
        return 0
    if apprentice_count >= 150:
        return min(0, lessons_available)
    if apprentice_count >= 100:
        return min(5, lessons_available)
    if apprentice_count >= 60:
        return min(10, lessons_available)
    if apprentice_count >= 30:
        return min(15, lessons_available)
    return min(20, lessons_available)


@dataclass
class DailyPlan:
    date: str
    reviews_to_clear: int
    recommended_lessons: int
    apprentice_count: int
    eta_text: str
    estimated_time_min: int
    motivational_note: str
    actions: list[str] = field(default_factory=list)


@dataclass
class WeeklyPlan:
    start_date: str
    daily_review_target: int
    daily_lesson_target: int
    eta_text: str
    weekly_kanji_to_guru: float
    notes: list[str] = field(default_factory=list)


def build_daily_plan(
    snapshot: dict,
    prediction: LevelPrediction,
    velocity_stats: VelocityStats | None,
    motivational_note: str,
) -> DailyPlan:
    apprentice = int(snapshot.get("apprentice_count", 0))
    reviews = int(snapshot.get("reviews_available", 0))
    lessons = int(snapshot.get("lessons_available", 0))

    rec_lessons = recommended_lessons(apprentice, lessons)
    minutes = round(reviews * 0.25 + rec_lessons * 0.75)

    actions: list[str] = []
    if reviews > 0:
        actions.append(f"Wykonaj {reviews} recenzji (najlepiej dziś cały stack)")
    if rec_lessons > 0:
        actions.append(f"Zrób {rec_lessons} nowych lekcji (z {lessons} dostępnych)")
    if rec_lessons == 0 and lessons > 0:
        actions.append(
            f"Wstrzymaj nowe lekcje - masz {apprentice} Apprentice, najpierw oczyść kolejkę"
        )
    if prediction.kanji_needed > 0:
        actions.append(
            f"Skup się na kanji poziomu {prediction.level} - "
            f"do awansu brakuje {prediction.kanji_needed} kanji na Guru+ "
            f"(próg: {prediction.threshold_count} z {prediction.kanji_total})"
        )
    if velocity_stats and not velocity_stats.on_track:
        actions.append(
            "Zwiększ tempo: postaraj się o min. 1 kanji do Guru dziennie"
        )

    return DailyPlan(
        date=datetime.now(timezone.utc).date().isoformat(),
        reviews_to_clear=reviews,
        recommended_lessons=rec_lessons,
        apprentice_count=apprentice,
        eta_text=prediction.human_eta(),
        estimated_time_min=int(minutes),
        motivational_note=motivational_note,
        actions=actions,
    )


def build_weekly_plan(
    snapshot: dict,
    prediction: LevelPrediction,
    velocity_stats: VelocityStats | None,
) -> WeeklyPlan:
    apprentice = int(snapshot.get("apprentice_count", 0))
    daily_review_target = max(20, int(velocity_stats.avg_reviews_done_per_day) if velocity_stats else 30)
    daily_lesson_target = recommended_lessons(apprentice, 999) // 2 or 5
    weekly_kanji_to_guru = max(7.0, prediction.kanji_remaining / max(1.0, prediction.eta_days))

    notes: list[str] = []
    if prediction.confidence == "low":
        notes.append(
            "Predykcja niepewna - dużo kanji jest jeszcze zablokowanych radykałami. "
            "Skupiaj się na radykałach do Guru."
        )
    if velocity_stats and velocity_stats.accuracy_reading is not None:
        if velocity_stats.accuracy_reading < 0.85:
            notes.append(
                f"Skuteczność czytań {velocity_stats.accuracy_reading * 100:.0f}% - "
                "wróć do mnemoników czytań, dodaj synonimy."
            )
    if prediction.eta_days > 14:
        notes.append(
            "Poziom potrwa ponad 2 tygodnie - rozważ robienie wszystkich recenzji 2x dziennie."
        )

    return WeeklyPlan(
        start_date=datetime.now(timezone.utc).date().isoformat(),
        daily_review_target=daily_review_target,
        daily_lesson_target=daily_lesson_target,
        eta_text=prediction.human_eta(),
        weekly_kanji_to_guru=round(weekly_kanji_to_guru, 1),
        notes=notes,
    )
