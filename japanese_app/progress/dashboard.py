"""Dane do panelu postępu w przeglądarce - tylko z progress.db i bazy powtórek, bez API.

Wykresy dzienne biorą ostatni snapshot z każdego dnia (czas lokalny); dzień bez pomiaru
zostaje na osi jako pusta kolumna. Recenzje dnia to przyrost licznika `reviews_total`
względem poprzedniego dnia z pomiarem - po przerwie trafia na dzień po niej (z adnotacją).
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

from ..srs import STAGE_GROUPS, GrammarSrs
from .analytics import velocity
from .store import ProgressStore, parse_iso

RANGES = (7, 30, 90)
DEFAULT_RANGE = 30
HISTORY_DAYS = 366  # tyle wstecz liczymy serię dni z recenzjami

# Etapy SRS na wykresie warstwowym - od dołu (Burned) do góry (Apprentice).
# Jedna zieleń, im dalej zapamiętane, tym ciemniej (zgodnie z kafelkami kanji).
SRS_SERIES = (
    ("burned_count", "Burned", "#1d5a39"),
    ("enlightened_count", "Enlightened", "#2d754c"),
    ("master_count", "Master", "#448f62"),
    ("guru_count", "Guru", "#62a87d"),
    ("apprentice_count", "Apprentice", "#86c09c"),
)
REVIEWS_COLOR = "#2d754c"
LEVEL_DONE_COLOR = "#448f62"
LEVEL_CURRENT_COLOR = "#86c09c"

CONFIDENCE_PL = {"high": "wysoka", "medium": "średnia", "low": "niska"}
WEEKDAYS_PL = ("pn", "wt", "śr", "cz", "pt", "sb", "nd")


def build_dashboard(
    store: ProgressStore,
    srs: GrammarSrs,
    range_days: int = DEFAULT_RANGE,
    now: datetime | None = None,
) -> dict:
    now = now or datetime.now(timezone.utc)
    range_days = range_days if range_days in RANGES else DEFAULT_RANGE
    latest = store.latest_snapshot()
    out: dict = {
        "range_days": range_days,
        "ranges": RANGES,
        "latest": latest,
        "grammar": _grammar_stats(srs),
    }
    if not latest:
        return out

    history = store.snapshots_since((now - timedelta(days=HISTORY_DAYS)).isoformat(), limit=10_000)
    daily = _last_per_day(history)
    today = _local_date(now.isoformat())
    in_range = [d for d in daily if d > today - timedelta(days=range_days)]
    days = _calendar(in_range[0], today) if in_range else []
    levels = store.levels_history()
    raw = json.loads(latest.get("raw_json") or "{}")

    out.update(
        taken_at=_local(latest["taken_at"]).strftime("%d.%m %H:%M"),
        level=latest["level"],
        days_on_level=_days_on_level(levels, latest["level"], now),
        prediction=_prediction(raw.get("prediction"), now),
        velocity=velocity(history, window_days=7),
        accuracy=_accuracy(latest),
        srs_chart=_srs_chart(daily, days),
        reviews_chart=_reviews_chart(daily, days),
        levels_chart=_levels_chart(levels, latest["level"], now),
    )
    return out


# --- KPI ---


def _days_on_level(levels: list[dict], level: int, now: datetime) -> int | None:
    for row in levels:
        if row["level"] == level and row["started_at"] and not row["passed_at"]:
            return max(0, (now - parse_iso(row["started_at"])).days)
    return None


def _prediction(pred: dict | None, now: datetime) -> dict | None:
    """Prognoza z chwili pomiaru, przeliczona na "ile jeszcze od teraz"."""
    if not pred or not pred.get("kanji_total"):
        return None
    out = {
        "kanji_needed": pred["kanji_needed"],
        "kanji_passed": pred["kanji_passed"],
        "kanji_total": pred["kanji_total"],
        "confidence": CONFIDENCE_PL.get(pred.get("confidence"), pred.get("confidence")),
        "eta_text": "lada chwila",
        "eta_date": "",
    }
    if pred["kanji_needed"] and pred.get("eta_at"):
        eta = parse_iso(pred["eta_at"])
        left = (eta - now).total_seconds()
        if left <= 3600:
            out["eta_text"] = "lada chwila"
        elif left < 86400:
            out["eta_text"] = f"ok. {round(left / 3600)} h"
        elif left < 3 * 86400:  # ułamek: "1,5 dnia"
            out["eta_text"] = f"ok. {_num(left / 86400)} dnia"
        else:
            out["eta_text"] = f"ok. {round(left / 86400)} dni"
        out["eta_date"] = _local(pred["eta_at"]).strftime("%d.%m")
    return out


def _accuracy(snap: dict) -> dict:
    meaning, reading = snap.get("accuracy_meaning"), snap.get("accuracy_reading")
    values = [a for a in (meaning, reading) if a is not None]
    return {
        "total": _pct(sum(values) / len(values)) if values else None,
        "meaning": _pct(meaning),
        "reading": _pct(reading),
    }


def _grammar_stats(srs: GrammarSrs) -> dict:
    items = srs.all_items()
    correct = sum(i.correct for i in items)
    answered = correct + sum(i.incorrect for i in items)
    return {
        "summary": srs.summary(),
        "groups": [(key, label) for key, label, _ in STAGE_GROUPS],
        "accuracy": _pct(correct / answered) if answered else None,
        "answered": answered,
    }


# --- wykresy ---


def _srs_chart(daily: dict[date, dict], days: list[date]) -> dict:
    return {
        "labels": [_short(d) for d in days],
        "titles": [_long(d) for d in days],
        "series": [
            {"label": label, "color": color,
             "values": [(daily[d].get(key) or 0) if d in daily else None for d in days]}
            for key, label, color in SRS_SERIES
        ],
    }


def _reviews_chart(daily: dict[date, dict], days: list[date]) -> dict:
    """Przyrost recenzji dzień do dnia; None = brak pomiaru (albo pomiaru dnia wcześniej)."""
    all_days = list(daily)
    values: list[int | None] = []
    notes: list[str] = []
    for d in days:
        i = all_days.index(d) if d in daily else -1
        prev = all_days[i - 1] if i > 0 else None
        before = daily[prev].get("reviews_total") if prev else None
        after = daily[d].get("reviews_total") if d in daily else None
        if before is None or after is None:
            values.append(None)
            notes.append("brak pomiaru")
            continue
        values.append(max(0, after - before))
        notes.append("" if (d - prev).days == 1 else f"łącznie od {_short(prev + timedelta(days=1))}")
    while values and values[0] is None:  # oś zaczyna się od pierwszego dnia z wartością
        values.pop(0)
        notes.pop(0)
        days = days[1:]
    return {
        "labels": [_short(d) for d in days],
        "titles": [_long(d) for d in days],
        "values": values,
        "notes": notes,
        "color": REVIEWS_COLOR,
    }


def _levels_chart(levels: list[dict], current: int, now: datetime) -> dict:
    labels, values, current_flags = [], [], []
    for row in levels:
        if row["duration_days"] is not None:
            days = row["duration_days"]
        elif row["level"] == current and row["started_at"]:
            days = (now - parse_iso(row["started_at"])).total_seconds() / 86400
        else:
            continue
        labels.append(str(row["level"]))
        values.append(round(days, 1))
        current_flags.append(row["duration_days"] is None)
    return {
        "labels": labels,
        "titles": [f"Poziom {label}" for label in labels],
        "values": values,
        "current": current_flags,
        "notes": ["w toku - dni do teraz" if c else "" for c in current_flags],
        "colors": [LEVEL_CURRENT_COLOR if c else LEVEL_DONE_COLOR for c in current_flags],
        "color": LEVEL_DONE_COLOR,
        "done_color": LEVEL_DONE_COLOR,
        "current_color": LEVEL_CURRENT_COLOR,
    }


# --- pomocnicze ---


def _last_per_day(snaps: list[dict]) -> dict[date, dict]:
    daily: dict[date, dict] = {}
    for snap in sorted(snaps, key=lambda s: s["taken_at"]):
        daily[_local_date(snap["taken_at"])] = snap
    return daily


def _calendar(first: date, last: date) -> list[date]:
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def _local(iso: str) -> datetime:
    return parse_iso(iso).astimezone()


def _local_date(iso: str) -> date:
    return _local(iso).date()


def _short(d: date) -> str:
    return d.strftime("%d.%m")


def _long(d: date) -> str:
    return f"{WEEKDAYS_PL[d.weekday()]} {d.strftime('%d.%m.%Y')}"


def _pct(value: float | None) -> int | None:
    return None if value is None else round(100 * value)


def _num(value: float) -> str:
    """Liczba z jednym miejscem po przecinku, po polsku (3,5)."""
    return f"{value:.1f}".replace(".", ",")
