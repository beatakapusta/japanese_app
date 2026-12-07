"""Mój cel JLPT: poziom, termin egzaminu i plan dojścia do niego.

- Cel i termin zapisujemy w data/cache/plan_goal.json (`GoalStore`).
- JLPT jest w pierwszą niedzielę lipca i grudnia (`exam_dates`).
"""
from __future__ import annotations

import heapq
import json
import logging
import math
import os
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path

from .config import JLPT_LEVELS
from .progress.plan import recommended_lessons
from .recommend import readability_by_id
from .srs import DONE_STAGE, INTERVALS

log = logging.getLogger(__name__)

EXAM_MONTHS = (7, 12)
CONFIDENCE_LEVELS = (80, 90)  # pod który próg liczy się plan: kanji (lekcje WaniKani) i część gramatyki
DEFAULT_CONFIDENCE = 80


@dataclass
class Goal:
    target: str
    exam_date: date | None = None
    done: list[str] = field(default_factory=list)  # zaliczone poziomy, w kolejności N5 -> N1
    confidence: int = DEFAULT_CONFIDENCE


class GoalStore:
    def __init__(self, path: Path):
        self._path = path

    def load(self) -> Goal | None:
        """None bez pliku albo z nieznanym celem; złe pola (data, poziomy) pomijamy."""
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            log.warning("Nie da się odczytać %s: %s", self._path, exc)
            return None
        if not isinstance(raw, dict) or raw.get("target") not in JLPT_LEVELS:
            return None
        try:
            exam = date.fromisoformat(raw.get("exam_date") or "")
        except (TypeError, ValueError):
            exam = None
        done = raw.get("done") if isinstance(raw.get("done"), list) else []
        confidence = raw.get("confidence") if raw.get("confidence") in CONFIDENCE_LEVELS else DEFAULT_CONFIDENCE
        return Goal(raw["target"], exam, [lv for lv in JLPT_LEVELS if lv in done], confidence)

    def save(self, goal: Goal) -> None:
        data = {
            "target": goal.target,
            "exam_date": goal.exam_date.isoformat() if goal.exam_date else None,
            "done": [lv for lv in JLPT_LEVELS if lv in goal.done],
            "confidence": goal.confidence,
        }
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self._path)


# --- terminy egzaminu ---

def first_sunday(year: int, month: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(6 - first.weekday()) % 7)


def exam_dates(today: date, n: int = 4) -> list[date]:
    """`n` najbliższych terminów JLPT (dzisiaj lub później), rosnąco."""
    out: list[date] = []
    year = today.year
    while len(out) < n:
        out.extend(d for m in EXAM_MONTHS if (d := first_sunday(year, m)) >= today)
        year += 1
    return out[:n]


def is_exam_day(d: date) -> bool:
    return d.month in EXAM_MONTHS and d == first_sunday(d.year, d.month)


def format_date_pl(d: date) -> str:
    return f"{d.day}.{d.month:02d}.{d.year}"


WEEKDAYS_PL = ("poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota", "niedziela")
WEEKDAYS_PL_SHORT = ("pn", "wt", "śr", "czw", "pt", "sob", "nd")


def weekday_pl(d: date, short: bool = False) -> str:
    return (WEEKDAYS_PL_SHORT if short else WEEKDAYS_PL)[d.weekday()]


# --- kanji celu w WaniKani ---

MILESTONES = (80, 90, 100)
MIN_DAYS_PER_LEVEL = 7  # najszybsze tempo WaniKani od poziomu 3 (ok. 6 dni 20 h)
CALM_DAYS_PER_LEVEL = 14  # od tylu dni na poziom - "spokojnie"
REAL_DAYS_PER_LEVEL = 10  # od tylu - "realnie", niżej (do 7) - "na granicy"


@dataclass
class Milestone:
    pct: int
    wk_level: int  # po przejściu tego poziomu znasz `pct`% kanji celu
    levels_left: int  # 0 = już osiągnięte
    days_per_level: float | None  # potrzebne tempo do egzaminu (None: osiągnięte albo bez daty)
    eta: date | None  # kiedy dojdziesz przy obecnym tempie (None: osiągnięte albo bez tempa)
    verdict: str | None = None  # czy zdążysz: spokojnie / realnie / na granicy / trzeba przyspieszyć / nie da się

    @property
    def reached(self) -> bool:
        return self.levels_left == 0

    @property
    def possible(self) -> bool:
        return self.days_per_level is None or self.days_per_level >= MIN_DAYS_PER_LEVEL


@dataclass
class KanjiGoal:
    level: str
    total: int
    known: int
    not_in_wk: int
    milestones: list[Milestone]

    @property
    def pct(self) -> int:
        return round(100 * self.known / self.total) if self.total else 0


def kanji_up_to(kanji_service, level: str) -> list[str]:
    """Kanji potrzebne na egzamin `level`: listy JLPT mają tylko nowe kanji poziomu,
    a egzamin obejmuje też niższe (N3 = N5 + N4 + N3, ok. 600 znaków)."""
    chars: dict[str, None] = {}
    for lv in JLPT_LEVELS[: JLPT_LEVELS.index(level) + 1]:
        chars.update(dict.fromkeys(kanji_service.list_for_level(lv)))
    return list(chars)


def kanji_goal(
    level: str,
    chars: list[str],
    wk,
    user_level: int,
    days_left: int | None,
    pace: float | None,
    today: date,
) -> KanjiGoal:
    """Na którym poziomie WaniKani znasz 80/90/100% kanji celu i jak szybko trzeba iść.

    Kanji spoza WaniKani nie wchodzą do progów (nie da się ich tam poznać).
    """
    progress = [kp for ch in chars if (kp := wk.get(ch))]
    wk_levels = sorted(kp.level for kp in progress)
    milestones: list[Milestone] = []
    for pct in MILESTONES if wk_levels else ():
        need = -(-pct * len(wk_levels) // 100)  # ceil bez float
        wk_level = wk_levels[need - 1]
        left = max(0, wk_level - user_level + 1)
        per_level = days_left / left if left and days_left and days_left > 0 else None
        eta = today + timedelta(days=round(left * pace)) if left and pace else None
        verdict = pace_verdict(per_level, pace) if pct != 100 else None
        milestones.append(Milestone(pct, wk_level, left, per_level, eta, verdict))
    return KanjiGoal(
        level=level,
        total=len(chars),
        known=sum(1 for kp in progress if kp.known),
        not_in_wk=len(chars) - len(progress),
        milestones=milestones,
    )


def pace_verdict(days_per_level: float | None, pace: float | None) -> str | None:
    """Czy zdążysz z progiem przed egzaminem (None: osiągnięty albo bez daty egzaminu).

    Z Twoim tempem (dni na poziom) - porównanie z potrzebnym; bez niego - z tempem WaniKani:
    najszybciej ok. 7 dni na poziom, 10-14 dni to dobre, regularne tempo.
    """
    if days_per_level is None:
        return None
    if days_per_level < MIN_DAYS_PER_LEVEL:
        return "nie da się"
    if pace is not None:
        if pace > days_per_level:
            return "trzeba przyspieszyć"
        return "spokojnie" if pace <= 0.8 * days_per_level else "realnie"
    if days_per_level >= CALM_DAYS_PER_LEVEL:
        return "spokojnie"
    return "realnie" if days_per_level >= REAL_DAYS_PER_LEVEL else "na granicy"


# --- Twoje tempo w WaniKani ---

PACE_LAST_N = 3
PACE_WINDOW_DAYS = 180
PACE_MAX_LEVEL_DAYS = 60  # dłużej = przerwa w nauce, nie tempo


def recent_pace(levels: list[dict], today: date) -> float | None:
    """Średnia dni na poziom z ostatnich ukończonych poziomów, bez przerw; None bez danych.

    `levels` jak `ProgressStore.levels_history()`.
    """
    since = today - timedelta(days=PACE_WINDOW_DAYS)
    recent = [
        row["duration_days"]
        for row in sorted(levels, key=lambda r: r["level"], reverse=True)
        if row.get("passed_at") and row.get("duration_days") is not None
        and row["duration_days"] <= PACE_MAX_LEVEL_DAYS
        and date.fromisoformat(row["passed_at"][:10]) >= since
    ][:PACE_LAST_N]
    return sum(recent) / len(recent) if recent else None


# --- Twoje tempo recenzji WaniKani ---

MIN_STUDY_DAY_REVIEWS = 10  # mniej = zajrzenie do WaniKani, nie dzień nauki


def review_capacity(daily: list[int | None]) -> float | None:
    """Ile recenzji dziennie robisz: średnia z dni nauki (co najmniej 10 recenzji); None bez takich dni."""
    study_days = [n for n in daily if n and n >= MIN_STUDY_DAY_REVIEWS]
    return sum(study_days) / len(study_days) if study_days else None


# --- WaniKani dzień po dniu ---

# Ile godzin element czeka na etapie (1-4 Apprentice, 5-6 Guru, 7 Master, 8 Enlightened).
WK_INTERVAL_HOURS = {1: 4, 2: 8, 3: 23, 4: 47, 5: 167, 6: 335, 7: 719, 8: 2879}
WK_BURNED_STAGE = 9
WK_REVIEW_START_H = 12  # zaległe i lekcje robisz (w przybliżeniu) w południe
WK_SIM_DAYS = 60  # dalej nie liczymy - "zaległe nie znikną"
WK_TARGET_DAYS = 14  # gdy przy średniej się nie da: ile dziennie, by zejść z zaległych w 2 tygodnie
WK_MAX_LESSONS = 20
WK_DEFAULT_LESSONS = 10  # bez celu z datą
WK_ITEMS_PER_LEVEL = 150  # gdy pomiar nie zna liczby elementów poziomu


@dataclass
class WkDay:
    day: date
    reviews: int  # recenzje na ten dzień (najwyżej Twoja średnia; dziś - razem z już zrobionymi)
    left: int  # zaległe na koniec dnia - przechodzą na jutro
    lessons: int  # nowe lekcje tego dnia (dziś - razem z już zrobionymi)
    reviews_done: int = 0  # zrobione dziś do pomiaru (tylko pierwszy dzień)
    lessons_done: int = 0

    @property
    def complete(self) -> bool:
        """Plan dnia zrobiony: recenzje i lekcje (wg ostatniego pomiaru)."""
        return self.reviews_done >= self.reviews and self.lessons_done >= self.lessons


@dataclass
class WkPlan:
    capacity: int  # Twoja średnia recenzji dziennie
    backlog: int  # zaległe teraz
    days: list[WkDay]
    clear_day: date | None  # pierwszy dzień, który kończysz bez zaległych (None: nie w 60 dni)
    lessons_after: int  # lekcje dziennie, gdy nie ma zaległych
    needed: int | None  # ile recenzji dziennie, by zejść z zaległych w 2 tygodnie (gdy średnia nie wystarcza)


def _simulate_wk(queue: dict, capacity: int, lessons_after: int, today: date,
                 days: int, done_reviews: int = 0, done_lessons: int = 0) -> tuple[list[WkDay], int]:
    """Recenzje dzień po dniu przy dobrych odpowiedziach; najstarsze pierwsze, najwyżej `capacity` dziennie.

    Czas w godzinach od północy `today`. Lekcje tylko w dni, które zaczynasz bez zaległych.
    `done_*` - zrobione dziś przed pomiarem: wliczają się w dzisiejszą średnią i lekcje.
    Zwraca też zaległe na start.
    """
    heap: list[tuple[float, int, int]] = [(0.0, int(stage), n) for stage, n in queue.get("overdue", {}).items() if n]
    for day_iso, stages in queue.get("upcoming", {}).items():
        # Dni z pomiaru, które już minęły, to dziś zaległe.
        due = max(0.0, (date.fromisoformat(day_iso) - today).days * 24.0 + WK_REVIEW_START_H)
        heap.extend((due, int(stage), n) for stage, n in stages.items() if n)
    heapq.heapify(heap)
    out: list[WkDay] = []
    carried = backlog = sum(n for due, _, n in heap if due <= 0)
    for d in range(days):
        start, end = d * 24.0, (d + 1) * 24.0
        did_reviews, did_lessons = (done_reviews, done_lessons) if d == 0 else (0, 0)
        lessons = lessons_after if carried == 0 else 0
        if lessons > did_lessons:
            heapq.heappush(heap, (start + WK_REVIEW_START_H + WK_INTERVAL_HOURS[1], 1, lessons - did_lessons))
        limit = max(0, capacity - did_reviews)
        done = 0
        while heap and heap[0][0] < end and done < limit:
            due, stage, n = heapq.heappop(heap)
            at = max(due, start + WK_REVIEW_START_H)
            if at >= end:  # wypada dziś wieczorem po końcu dnia - zostaje na jutro
                heapq.heappush(heap, (due, stage, n))
                break
            take = min(n, limit - done)
            done += take
            if take < n:
                heapq.heappush(heap, (due, stage, n - take))
            if stage + 1 < WK_BURNED_STAGE:
                heapq.heappush(heap, (at + WK_INTERVAL_HOURS[stage + 1], stage + 1, take))
        carried = sum(n for due, _, n in heap if due < end)
        out.append(WkDay(today + timedelta(days=d), did_reviews + done, carried, lessons, did_reviews, did_lessons))
    return out, backlog


def wk_plan(queue: dict, capacity: int, lessons_after: int, today: date,
            horizon: int = WK_SIM_DAYS, done_reviews: int = 0, done_lessons: int = 0) -> WkPlan:
    """Plan WaniKani w Twoim tempie: kiedy znikną zaległe i co robić każdego dnia."""
    days, backlog = _simulate_wk(queue, capacity, lessons_after, today, horizon, done_reviews, done_lessons)
    clear = next((d.day for d in days if d.left == 0), None)
    needed = None
    if clear is None:
        for candidate in range(capacity + 10, 2001, 10):
            trial, _ = _simulate_wk(queue, candidate, 0, today, WK_TARGET_DAYS + 1, done_reviews)
            if any(d.left == 0 for d in trial):
                needed = candidate
                break
    return WkPlan(
        capacity=capacity,
        backlog=backlog,
        days=days,
        clear_day=clear,
        lessons_after=lessons_after,
        needed=needed,
    )


# --- gramatyka do egzaminu ---

MAX_POINTS_PER_WEEK = 25


def grammar_queue(grammar, target: str, learned: set[tuple[str, str]]) -> list:
    """Punkty do nauki: od N5 do celu, bez punktów w powtórkach.

    Zaliczone poziomy też: zaliczony = masz certyfikat, nie znaczy, że znasz całą gramatykę.
    Kolejność jak na liście gramatyki (lekcje Bunpro).
    """
    return [p for level in scope_levels(target) for p in grammar.by_level(level)
            if (level, p.id) not in learned]


def scope_levels(target: str) -> list[str]:
    """Poziomy, których gramatyka jest w planie: od N5 do celu (także zaliczone)."""
    return list(JLPT_LEVELS[: JLPT_LEVELS.index(target) + 1])


@dataclass
class DayPlan:
    day: date
    new: list  # punkty do nauczenia tego dnia
    added: list = field(default_factory=list)  # tylko dziś: punkty z planu już dodane do powtórek
    reviews: int = 0  # ok. ile powtórek gramatyki (prognoza przy dobrych odpowiedziach)
    exam: bool = False  # dzień egzaminu


@dataclass
class GrammarSchedule:
    total: int  # punkty do egzaminu (pod wybrany próg), razem z dodanymi dziś
    rate: float  # nowe punkty dziennie, średnio
    days: list[DayPlan]
    later: list[tuple[str, int]]  # (poziom, liczba punktów) po dniach z `days`, do egzaminu
    beyond: list[tuple[str, int]] = field(default_factory=list)  # poza progiem - po egzaminie

    @property
    def per_day(self) -> int:
        """Najwięcej nowych punktów jednego dnia."""
        return max(1, math.ceil(self.rate)) if self.total else 0

    @property
    def per_week(self) -> int:
        return int(max(self.rate, 1 if self.total else 0) * 7 + 0.5)

    @property
    def too_many(self) -> bool:
        return self.per_week > MAX_POINTS_PER_WEEK


PLAN_HORIZON_DAYS = 7


def _day_share(day: date) -> float:
    """Liczba z [0, 1) stała dla dnia, kolejne dni rozłożone równo (ciąg złotego podziału) -
    decyduje, którego dnia ułamek normy (np. 1,4 dziennie) daje punkt więcej."""
    return (day.toordinal() * 0.6180339887498949) % 1


def _count_by_level(points: list) -> list[tuple[str, int]]:
    counts: dict[str, int] = {}
    for p in points:
        counts[p.level] = counts.get(p.level, 0) + 1
    return list(counts.items())


def grammar_schedule(queue: list, added_today: list, days_left: int, today: date,
                     exam_date: date, horizon: int = PLAN_HORIZON_DAYS,
                     goal_count: int | None = None) -> GrammarSchedule:
    """Plan nowej gramatyki dzień po dniu (`days_left` > 0), najdalej `horizon` dni i do egzaminu.

    Do egzaminu `goal_count` punktów ze stanu z początku dnia (kolejka + dodane dziś; None = wszystkie),
    reszta kolejki to "po egzaminie". Każdego dnia norma = zostało / dni do egzaminu; ułamek
    (np. 1,4) daje raz 1, raz 2 punkty, średnio tyle, ile trzeba - ale co najmniej 1. Punkty dodane
    dziś do powtórek zostają w "dziś" i lista nie dolewa kolejnych.
    """
    start = len(queue) + len(added_today)
    total = start if goal_count is None else max(0, min(start, goal_count))
    need_queue = max(0, total - len(added_today))  # ile z kolejki do egzaminu
    days: list[DayPlan] = []
    pos = 0
    remaining = total
    for offset in range(horizon):
        day = today + timedelta(days=offset)
        if day >= exam_date:
            if day == exam_date:
                days.append(DayPlan(day, [], exam=True))
            break
        rate = remaining / (exam_date - day).days
        # co najmniej 1 dziennie, dopóki coś zostało (codzienny nawyk; przy małej normie skończysz wcześniej)
        norm = min(remaining, max(1, math.floor(rate) + (1 if rate % 1 > _day_share(day) else 0)))
        take = max(0, norm - len(added_today)) if offset == 0 else norm
        take = min(take, need_queue - pos)
        days.append(DayPlan(day, queue[pos:pos + take], list(added_today) if offset == 0 else []))
        pos += take
        remaining -= max(norm, len(added_today)) if offset == 0 else take
        remaining = max(0, remaining)
    return GrammarSchedule(
        total=total,
        rate=total / days_left,
        days=days,
        later=_count_by_level(queue[pos:need_queue]),
        beyond=_count_by_level(queue[need_queue:]),
    )


NEW_POINTS_HOUR = 12  # o której (w przybliżeniu) dodasz zaplanowane punkty w kolejnych dniach


def review_forecast(items: list, now: datetime, new_by_day: dict[date, int],
                    horizon: int = PLAN_HORIZON_DAYS) -> dict[date, int]:
    """Ile powtórek gramatyki wypadnie każdego dnia, jeśli odpowiadasz dobrze i od razu.

    Zaległe liczą się teraz; nowe punkty dziś - teraz, w kolejnych dniach - w południe.
    Dni w strefie czasowej `now`.
    """
    tz = now.tzinfo
    end = datetime.combine(now.date() + timedelta(days=horizon), time(0), tzinfo=tz)
    starts = [(it.stage, max(it.next_review_at, now)) for it in items if it.stage < DONE_STAGE]
    for day, count in new_by_day.items():
        at = now if day == now.date() else datetime.combine(day, time(NEW_POINTS_HOUR), tzinfo=tz)
        starts.extend([(0, at)] * count)
    out: dict[date, int] = {}
    for stage, at in starts:
        while at < end:
            day = at.astimezone(tz).date()
            out[day] = out.get(day, 0) + 1
            stage += 1
            if stage >= DONE_STAGE:
                break
            at += INTERVALS[stage]
    return out


def wk_today(snapshot: dict | None, now: datetime | None = None) -> dict | None:
    """WaniKani na dziś z ostatniego pomiaru: recenzje, lekcje i ile nowych lekcji warto zrobić.

    `taken_at`: godzina pomiaru, a gdy był przed dzisiejszym dniem (`now`) - też data.
    """
    if not snapshot:
        return None
    lessons = int(snapshot.get("lessons_available") or 0)
    taken = datetime.fromisoformat(snapshot["taken_at"]).astimezone()
    stamp = taken.strftime("%H:%M")
    if now and taken.date() != now.astimezone().date():
        stamp = f"{taken.day}.{taken.month:02d} {stamp}"
    return {
        "reviews": int(snapshot.get("reviews_available") or 0),
        "lessons": lessons,
        "recommended": recommended_lessons(int(snapshot.get("apprentice_count") or 0), lessons),
        "taken_at": stamp,
    }


def until_text(days: int) -> str:
    """"za 2 dni", od 60 dni w miesiącach: "za ok. 7 mies."."""
    if days <= 0:
        return "dziś"
    if days >= 60:
        return f"za ok. {round(days / 30.4)} mies."
    return "za 1 dzień" if days == 1 else f"za {days} dni"


# --- cały plan ---

@dataclass
class GoalPlan:
    goal: Goal
    today: date
    days_left: int | None  # None bez daty; ujemne po egzaminie
    exam_passed: bool
    user_level: int | None
    pace: float | None  # dni na poziom WaniKani (None bez danych)
    kanji: KanjiGoal | None  # None bez danych z WaniKani
    grammar: GrammarSchedule | None  # None bez daty, w dniu egzaminu i po nim
    readability: dict = field(default_factory=dict)  # id punktu -> PointReadability
    wk_today: dict | None = None  # WaniKani na dziś z ostatniego pomiaru
    due_now: int = 0  # powtórki gramatyki czekające teraz
    wk: WkPlan | None = None  # WaniKani dzień po dniu (None bez kolejki w pomiarze albo bez tempa)
    wk_capacity: int | None = None  # Twoja średnia recenzji WK w dni nauki (None bez historii)
    wk_reviews_done: int = 0  # recenzje WK zrobione dziś (do ostatniego pomiaru)
    wk_lessons_done: int = 0
    next_review_at: datetime | None = None  # najbliższa powtórka gramatyki, która jeszcze nie czeka (lokalnie)

    @property
    def wk_by_day(self) -> dict[date, WkDay]:
        return {d.day: d for d in self.wk.days} if self.wk else {}

    @property
    def wk_reviews_today(self) -> int | None:
        """Ile recenzji WaniKani na dziś (razem z już zrobionymi): z rozpisania, a bez kolejki
        w pomiarze - zrobione + czekające, najwyżej Twoja średnia (bez historii - wszystkie)."""
        if self.wk:
            return self.wk.days[0].reviews
        if not self.wk_today:
            return None
        done, waiting = self.wk_reviews_done, self.wk_today["reviews"]
        return done + (min(waiting, max(0, self.wk_capacity - done)) if self.wk_capacity else waiting)

    @property
    def new_grammar_done(self) -> bool:
        """Nowe punkty z planu na dziś są już w powtórkach (albo dziś nie ma nowych)."""
        return bool(self.grammar and self.grammar.days) and not self.grammar.days[0].new

    @property
    def grammar_reviews_done(self) -> bool:
        """Żadna powtórka gramatyki teraz nie czeka."""
        return self.due_now == 0

    @property
    def next_review_today(self) -> str | None:
        """Godzina kolejnej powtórki gramatyki, jeśli wypada jeszcze dziś ("22:00")."""
        if self.next_review_at and self.next_review_at.date() == self.today:
            return self.next_review_at.strftime("%H:%M")
        return None

    @property
    def day_done(self) -> bool:
        """Na dziś wszystko: nowa gramatyka, powtórki gramatyki i WaniKani (bez pomiaru - bez WaniKani)."""
        return self.new_grammar_done and self.grammar_reviews_done and self.wk_complete is not False

    @property
    def wk_complete(self) -> bool | None:
        """WaniKani na dziś zrobione (wg ostatniego pomiaru); None bez pomiaru."""
        if self.wk:
            return self.wk.days[0].complete
        if not self.wk_today:
            return None
        return self.wk_reviews_done >= self.wk_reviews_today

    @property
    def weeks_left(self) -> int | None:
        """Tygodnie do egzaminu (rozpoczęty tydzień też się liczy)."""
        return -(-self.days_left // 7) if self.days_left and self.days_left > 0 else None


def build_goal_plan(goal: Goal, grammar, kanji_service, wk, srs, levels_history: list[dict],
                    now: datetime, mode: str, snapshot: dict | None = None,
                    daily_reviews: list[int | None] = ()) -> GoalPlan:
    """Cały plan celu. `now` - teraz w lokalnej strefie (granice dni), `srs` - GrammarSrs,
    `snapshot` - ostatni pomiar WaniKani, `daily_reviews` - recenzje z ostatnich dni (tempo)."""
    today = now.date()
    days_left = (goal.exam_date - today).days if goal.exam_date else None
    user_level = wk.public_state().get("user_level") if wk.loaded else None
    pace = recent_pace(levels_history, today)
    kanji = None
    if user_level:
        kanji = kanji_goal(goal.target, kanji_up_to(kanji_service, goal.target), wk,
                           user_level, days_left, pace, today)
    items = srs.all_items()
    schedule = None
    if days_left and days_left > 0:
        queue = grammar_queue(grammar, goal.target, srs.learned_ids())
        added_ids = srs.added_since(datetime.combine(today, time(0), tzinfo=now.tzinfo))
        added = [pt for level in scope_levels(goal.target) for pt in grammar.by_level(level)
                 if (level, pt.id) in added_ids]
        # Niższe poziomy w całości, z poziomu celu 80 albo 90% (pierwsze w kolejności lekcji).
        # Poziom celu jest na końcu kolejki, więc reszta "po egzaminie" to jego ostatnie punkty.
        target_total = len(grammar.by_level(goal.target))
        target_queue = sum(1 for pt in queue if pt.level == goal.target)
        target_added = sum(1 for pt in added if pt.level == goal.target)
        learned_before = target_total - target_queue - target_added  # w powtórkach sprzed dzisiaj
        target_need = max(math.ceil(goal.confidence * target_total / 100) - learned_before, target_added)
        goal_count = len(queue) - target_queue + len(added) - target_added + target_need
        schedule = grammar_schedule(queue, added, days_left, today, goal.exam_date, goal_count=goal_count)
        forecast = review_forecast(items, now, {d.day: len(d.new) for d in schedule.days})
        for d in schedule.days:
            d.reviews = 0 if d.exam else forecast.get(d.day, 0)
    points = [pt for d in schedule.days for pt in d.added + d.new] if schedule else []
    raw = json.loads((snapshot or {}).get("raw_json") or "{}")
    capacity = review_capacity(list(daily_reviews))
    # Zrobione dziś - z pomiaru (pomiar z wczoraj nie ma dzisiejszego dnia, więc 0).
    reviews_done = int((raw.get("reviews_by_day") or {}).get("days", {}).get(today.isoformat(), 0))
    lessons_done = int((raw.get("lessons_by_day") or {}).get("days", {}).get(today.isoformat(), 0))
    upcoming = [it.next_review_at for it in items if not it.done and not it.is_due(now)]
    wk_days = None
    if raw.get("wk_queue") and capacity:
        wk_days = wk_plan(raw["wk_queue"], round(capacity), _lessons_after(kanji, raw, goal.confidence), today,
                          done_reviews=reviews_done, done_lessons=lessons_done)
    return GoalPlan(
        goal=goal,
        today=today,
        days_left=days_left,
        exam_passed=days_left is not None and days_left < 0,
        user_level=user_level,
        pace=pace,
        kanji=kanji,
        grammar=schedule,
        readability=readability_by_id(points, wk, mode) if points else {},
        wk_today=wk_today(snapshot, now),
        due_now=sum(1 for it in items if it.is_due(now)),
        wk=wk_days,
        wk_capacity=round(capacity) if capacity else None,
        wk_reviews_done=reviews_done,
        wk_lessons_done=lessons_done,
        next_review_at=min(upcoming).astimezone(now.tzinfo) if upcoming else None,
    )


def _lessons_after(kanji: KanjiGoal | None, raw: dict, confidence: int = DEFAULT_CONFIDENCE) -> int:
    """Lekcje dziennie bez zaległych: elementy poziomu / dni na poziom do wybranego progu
    (80 albo 90%; osiągnięty - następny), najwyżej 20."""
    milestone = next((m for m in kanji.milestones
                      if m.pct >= confidence and not m.reached and m.pct != 100), None) if kanji else None
    if not milestone or not milestone.days_per_level:
        return WK_DEFAULT_LESSONS
    items = raw.get("level_items_total") or WK_ITEMS_PER_LEVEL
    return min(WK_MAX_LESSONS, math.ceil(items / milestone.days_per_level))
