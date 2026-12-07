"""Mój cel JLPT: terminy egzaminu, zapis celu, progi kanji, tempo i harmonogram gramatyki."""
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from japanese_app.goal import (
    Goal,
    GoalStore,
    build_goal_plan,
    exam_dates,
    format_date_pl,
    grammar_queue,
    grammar_schedule,
    is_exam_day,
    kanji_goal,
    recent_pace,
    review_capacity,
    review_forecast,
    until_text,
    weekday_pl,
    wk_plan,
    wk_today,
)
from japanese_app.grammar import GrammarExample, GrammarPoint
from japanese_app.recommend import MODE_SENTENCES
from japanese_app.srs import DONE_STAGE, SrsItem
from japanese_app.wk_progress import KanjiProgress

TODAY = date(2026, 12, 4)


# --- terminy i zapis celu ---

def test_exam_dates_from_today():
    assert exam_dates(date(2026, 12, 4)) == [
        date(2026, 12, 6), date(2027, 7, 4), date(2027, 12, 5), date(2028, 7, 2)
    ]
    assert exam_dates(date(2026, 12, 6), n=1) == [date(2026, 12, 6)]  # dzień egzaminu się liczy
    assert exam_dates(date(2026, 12, 7), n=1) == [date(2027, 7, 4)]


def test_is_exam_day():
    assert is_exam_day(date(2027, 7, 4))
    assert not is_exam_day(date(2027, 7, 11))  # druga niedziela
    assert not is_exam_day(date(2027, 6, 6))  # pierwsza niedziela, ale czerwca


def test_format_date_pl():
    assert format_date_pl(date(2027, 7, 4)) == "4.07.2027"


def test_store_roundtrip(tmp_path):
    store = GoalStore(tmp_path / "plan_goal.json")
    assert store.load() is None
    store.save(Goal("N3", date(2027, 7, 4), ["N5"]))
    assert store.load() == Goal("N3", date(2027, 7, 4), ["N5"])
    assert not list(tmp_path.glob("*.tmp"))  # zapis przez plik tymczasowy, bez śmieci


def test_store_tolerates_broken_file(tmp_path):
    path = tmp_path / "plan_goal.json"
    path.write_text("{zepsute", encoding="utf-8")
    assert GoalStore(path).load() is None
    path.write_text('{"target": "N9"}', encoding="utf-8")
    assert GoalStore(path).load() is None  # nieznany cel = brak celu
    path.write_text('{"target": "N3", "exam_date": "jutro", "done": ["N4", "X", "N5"]}', encoding="utf-8")
    assert GoalStore(path).load() == Goal("N3", None, ["N5", "N4"])  # złe pola pominięte, kolejność N5->N1
    path.write_text('["N3"]', encoding="utf-8")
    assert GoalStore(path).load() is None


# --- progi kanji i tempo ---

class FakeWk:
    """Postęp WaniKani: {znak: poziom WK}; znasz znaki z `known`."""

    loaded = True

    def __init__(self, levels: dict[str, int], known: str = "", user_level: int = 1):
        self._levels = levels
        self._known = set(known)
        self._user_level = user_level

    def get(self, ch):
        if ch not in self._levels:
            return None
        status = "known" if ch in self._known else "locked"
        return KanjiProgress(ch, self._levels[ch], status, 5 if status == "known" else None)

    def status(self, ch):
        kp = self.get(ch)
        return kp.status if kp else "not_in_wk"

    def public_state(self):
        return {"user_level": self._user_level}


CHARS = list("一二三四五六七八九十")
WK = FakeWk({ch: i + 1 for i, ch in enumerate(CHARS)}, known="一二")  # poziomy 1..10


def test_milestones_levels_and_needed_pace():
    g = kanji_goal("N3", CHARS, WK, user_level=3, days_left=70, pace=None, today=TODAY)
    assert (g.total, g.known, g.not_in_wk) == (10, 2, 0)
    assert g.pct == 20
    assert [(m.pct, m.wk_level, m.levels_left) for m in g.milestones] == [(80, 8, 6), (90, 9, 7), (100, 10, 8)]
    assert g.milestones[0].days_per_level == pytest.approx(70 / 6) and g.milestones[0].possible
    assert g.milestones[0].eta is None  # bez tempa nie zgadujemy daty
    tight = kanji_goal("N3", CHARS, WK, user_level=3, days_left=40, pace=None, today=TODAY)
    assert not tight.milestones[2].possible  # 40 dni / 8 poziomów = 5 dni na poziom


def test_milestone_already_reached():
    g = kanji_goal("N3", CHARS, WK, user_level=9, days_left=70, pace=10.0, today=TODAY)
    m80 = g.milestones[0]
    assert m80.reached and m80.days_per_level is None and m80.eta is None and m80.possible
    assert g.milestones[2].levels_left == 2
    assert g.milestones[2].eta == TODAY + timedelta(days=20)  # 2 poziomy x 10 dni


def test_milestones_without_exam_date():
    g = kanji_goal("N3", CHARS, WK, user_level=3, days_left=None, pace=None, today=TODAY)
    assert g.milestones[0].days_per_level is None and g.milestones[0].possible


def test_kanji_outside_wanikani_are_skipped():
    wk = FakeWk({"一": 1})
    g = kanji_goal("N1", ["一", "鬱"], wk, user_level=1, days_left=None, pace=None, today=TODAY)
    assert (g.total, g.not_in_wk) == (2, 1) and g.milestones[-1].wk_level == 1
    assert kanji_goal("N1", ["鬱"], wk, 1, None, None, TODAY).milestones == []


def lvl(level, passed=None, days=None):
    return {"level": level, "started_at": None, "passed_at": f"{passed}T12:00:00Z" if passed else None,
            "duration_days": days}


def test_recent_pace_skips_breaks_and_old_levels():
    levels = [lvl(5, passed="2026-06-01", days=10),  # ponad 180 dni temu - pominięty
              lvl(6, passed="2026-10-01", days=12),
              lvl(7, passed="2026-11-15", days=1170),  # przerwa - pominięty
              lvl(8)]
    assert recent_pace(levels, TODAY) == 12
    assert recent_pace(levels[2:], TODAY) is None
    assert recent_pace([], TODAY) is None


def test_recent_pace_averages_last_three():
    levels = [lvl(n, passed=f"2026-{n:02d}-28", days=d) for n, d in ((7, 30), (8, 6), (9, 9), (10, 12))]
    assert recent_pace(levels, TODAY) == pytest.approx(9)


# --- gramatyka i cały plan ---

def gp(level: str, n: int, jp: str = "") -> GrammarPoint:
    return GrammarPoint(id=f"{level}-{n}", level=level, title=f"{level} {n}",
                        examples=[GrammarExample(jp=jp)] if jp else [])


class FakeGrammar:
    def __init__(self, counts: dict[str, int]):
        self._points = {lv: [gp(lv, i) for i in range(n)] for lv, n in counts.items()}

    def by_level(self, level):
        return self._points.get(level, [])


class FakeKanji:
    def list_for_level(self, level):
        return CHARS


def test_queue_keeps_passed_levels_and_skips_reviews():
    """Zaliczony poziom (certyfikat) nie znaczy, że znasz gramatykę - zostaje w planie."""
    grammar = FakeGrammar({"N5": 3, "N4": 2, "N3": 2, "N2": 5})
    q = grammar_queue(grammar, "N3", {("N4", "N4-0")})
    assert [p.id for p in q] == ["N5-0", "N5-1", "N5-2", "N4-1", "N3-0", "N3-1"]


LOCAL = timezone(timedelta(hours=1))
NOW = datetime(2026, 12, 4, 10, 0, tzinfo=LOCAL)  # piątek 10:00


def test_schedule_days_and_per_day():
    queue = [gp("N4", i) for i in range(30)]
    s = grammar_schedule(queue, [], days_left=15, today=TODAY, exam_date=TODAY + timedelta(days=15))
    assert (s.total, s.per_day, s.per_week, s.too_many) == (30, 2, 14, False)
    assert [d.day for d in s.days] == [TODAY + timedelta(days=i) for i in range(7)]
    assert [p.id for p in s.days[0].new] == ["N4-0", "N4-1"] and [p.id for p in s.days[1].new] == ["N4-2", "N4-3"]
    assert s.later == [("N4", 16)]  # 30 - 7 dni x 2
    assert grammar_schedule(queue, [], 7, TODAY, TODAY + timedelta(days=7)).too_many  # 5 dziennie


def test_points_added_today_stay_in_today():
    queue = [gp("N4", i) for i in range(2, 30)]
    added = [gp("N4", 0)]
    s = grammar_schedule(queue, added, days_left=15, today=TODAY, exam_date=TODAY + timedelta(days=15))
    assert s.total == 29 and s.per_day == 2  # ceil(29 / 15)
    assert s.days[0].added == added and [p.id for p in s.days[0].new] == ["N4-2"]
    assert [p.id for p in s.days[1].new] == ["N4-3", "N4-4"]


def test_more_added_than_daily_norm():
    queue = [gp("N4", i) for i in range(5, 20)]
    added = [gp("N4", i) for i in range(5)]
    s = grammar_schedule(queue, added, days_left=10, today=TODAY, exam_date=TODAY + timedelta(days=10))
    assert s.days[0].new == [] and [p.id for p in s.days[1].new] == ["N4-5", "N4-6"]


def test_days_stop_at_exam():
    exam = TODAY + timedelta(days=2)
    s = grammar_schedule([gp("N3", i) for i in range(10)], [], days_left=2, today=TODAY, exam_date=exam)
    assert [(d.day, d.exam) for d in s.days] == [(TODAY, False), (TODAY + timedelta(days=1), False), (exam, True)]
    assert s.days[-1].new == [] and s.per_day == 5


def test_schedule_groups_later_by_level():
    queue = [gp("N5", i) for i in range(2)] + [gp("N4", i) for i in range(10)] + [gp("N3", i) for i in range(4)]
    s = grammar_schedule(queue, [], days_left=16, today=TODAY, exam_date=TODAY + timedelta(days=16))
    assert s.per_day == 1 and s.later == [("N4", 5), ("N3", 4)]


def test_empty_queue():
    s = grammar_schedule([], [], days_left=30, today=TODAY, exam_date=TODAY + timedelta(days=30))
    assert (s.total, s.per_day, s.later) == (0, 0, []) and all(d.new == [] for d in s.days)
    assert not s.too_many


def item(stage, due):
    return SrsItem("N5", f"p{stage}-{due.isoformat()}", stage, due)


def test_review_forecast_simulates_correct_answers():
    overdue = item(0, NOW - timedelta(days=20))  # zaległe -> dziś
    f = review_forecast([overdue], NOW, {})
    # teraz (etap 0), +4 h = 14:00 (etap 1), +8 h = 22:00 (etap 2), +1 dzień = sob 22:00 (etap 3),
    # +2 dni = pn 22:00 (etap 4), +1 tydzień = poza horyzontem
    assert f == {TODAY: 3, TODAY + timedelta(days=1): 1, TODAY + timedelta(days=3): 1}


def test_review_forecast_counts_planned_new_points():
    f = review_forecast([], NOW, {TODAY: 1, TODAY + timedelta(days=1): 2})
    # dziś teraz: 10:00, 14:00, 22:00; jutro w południe: 12:00, 16:00 i 00:00 (już niedziela)
    assert f[TODAY] == 3 and f[TODAY + timedelta(days=1)] == 1 + 2 * 2
    assert f[TODAY + timedelta(days=2)] >= 2


def test_review_forecast_ignores_done_items():
    assert review_forecast([item(DONE_STAGE, NOW)], NOW, {}) == {}


def test_wk_today():
    snap = {"reviews_available": 436, "lessons_available": 20, "apprentice_count": 126,
            "taken_at": "2026-12-04T20:01:01+00:00"}
    today = wk_today(snap)
    assert (today["reviews"], today["lessons"], today["recommended"]) == (436, 20, 5)
    assert today["taken_at"] == datetime(2026, 12, 4, 20, 1, tzinfo=timezone.utc).astimezone().strftime("%H:%M")
    assert wk_today(None) is None
    taken = datetime(2026, 12, 4, 20, 1, tzinfo=timezone.utc).astimezone()
    later = wk_today(snap, now=taken + timedelta(days=2))
    assert later["taken_at"] == f"{taken.day}.{taken.month:02d} {taken:%H:%M}"  # starszy pomiar - z datą


def test_until_text():
    assert [until_text(n) for n in (0, 1, 2, 5, 59, 212)] == [
        "dziś", "za 1 dzień", "za 2 dni", "za 5 dni", "za 59 dni", "za ok. 7 mies."]


def test_weekday_pl():
    assert weekday_pl(TODAY) == "piątek" and weekday_pl(TODAY, short=True) == "pt"
    assert weekday_pl(TODAY + timedelta(days=2)) == "niedziela" and weekday_pl(TODAY + timedelta(days=1), True) == "sob"


class FakeSrs:
    """Powtórki: `items` (SrsItem) i punkty dodane dziś."""

    def __init__(self, items=(), added_today=()):
        self.items = list(items)
        self.added = set(added_today)

    def learned_ids(self):
        return {(it.level, it.point_id) for it in self.items} | self.added

    def all_items(self):
        return self.items

    def added_since(self, since):
        return self.added


def plan(goal, now, wk=WK, levels=(), srs=None, snapshot=None):
    grammar = FakeGrammar({"N5": 4, "N4": 4, "N3": 4})
    return build_goal_plan(goal, grammar, FakeKanji(), wk, srs or FakeSrs(), list(levels), now,
                           MODE_SENTENCES, snapshot)


def at(day: date, hour: int = 10) -> datetime:
    return datetime.combine(day, datetime.min.time().replace(hour=hour), tzinfo=LOCAL)


def test_plan_with_date_and_progress():
    wk = FakeWk({ch: i + 1 for i, ch in enumerate(CHARS)}, known="一二", user_level=3)
    snap = {"reviews_available": 7, "lessons_available": 3, "apprentice_count": 10, "taken_at": "2026-12-04T08:00:00+00:00"}
    p = plan(Goal("N3", date(2027, 7, 4), ["N5"]), NOW, wk=wk, snapshot=snap)
    assert (p.today, p.days_left, p.exam_passed, p.user_level, p.pace) == (TODAY, 212, False, 3, None)
    assert p.kanji.milestones[0].wk_level == 8 and p.kanji.level == "N3"
    assert p.grammar.total == 12 and p.grammar.rate == pytest.approx(12 / 212)  # N5 i N4 mimo zaliczonego N5
    assert set(p.readability) == {pt.id for d in p.grammar.days for pt in d.new + d.added}
    near = plan(Goal("N5", date(2026, 12, 6), []), NOW)  # 4 punkty na 2 dni - dziś 2
    assert len(near.grammar.days[0].new) == 2
    assert near.grammar.days[0].reviews == 6  # 2 nowe punkty dziś: 10:00, 14:00, 22:00
    assert p.wk_today["reviews"] == 7 and p.due_now == 0


def test_plan_counts_only_in_scope_points_added_today():
    srs = FakeSrs(items=[SrsItem("N4", "N4-0", 0, NOW - timedelta(hours=1)),
                         SrsItem("N5", "N5-0", 0, NOW - timedelta(hours=1))],
                  added_today={("N4", "N4-0"), ("N5", "N5-0")})
    p = plan(Goal("N3", date(2027, 7, 4), ["N5"]), NOW, srs=srs)
    assert [pt.id for pt in p.grammar.days[0].added] == ["N5-0", "N4-0"]  # zaliczone N5 też w planie
    assert p.grammar.total == 12 and p.due_now == 2


def test_plan_on_exam_day_and_after():
    exam = date(2026, 12, 6)
    on_day = plan(Goal("N3", exam, []), at(exam))
    assert on_day.days_left == 0 and not on_day.exam_passed and on_day.grammar is None
    after = plan(Goal("N3", exam, []), at(exam + timedelta(days=1)))
    assert after.exam_passed and after.grammar is None and after.days_left == -1


class NotLoaded:
    loaded = False

    def public_state(self):
        return {"user_level": None}


def test_plan_without_date_or_wanikani():
    p = plan(Goal("N3", None, []), NOW, wk=NotLoaded())
    assert p.days_left is None and p.weeks_left is None and p.kanji is None and p.grammar is None
    assert p.readability == {} and p.wk_today is None


def test_srs_added_since(tmp_path):
    from japanese_app.srs import GrammarSrs

    srs = GrammarSrs(tmp_path / "srs.db")
    srs.add("N4", "te")
    now = datetime.now(timezone.utc)
    assert srs.added_since(now - timedelta(minutes=1)) == {("N4", "te")}
    assert srs.added_since(now + timedelta(minutes=1)) == set()


def test_review_capacity_counts_only_study_days():
    assert review_capacity([None, 1, 40, 20, 0, None]) == 30  # dni z co najmniej 10 recenzjami
    assert review_capacity([None, 3, 0]) is None
    assert review_capacity([]) is None


# --- WaniKani dzień po dniu ---

def upcoming(days: int, per_day: dict) -> dict:
    return {(TODAY + timedelta(days=d)).isoformat(): per_day for d in range(1, days + 1)}


def test_wk_backlog_split_by_capacity():
    plan = wk_plan({"overdue": {"5": 30}, "upcoming": {}}, capacity=10, lessons_after=0, today=TODAY)
    assert plan.backlog == 30
    assert [(d.reviews, d.left) for d in plan.days[:3]] == [(10, 20), (10, 10), (10, 0)]
    assert plan.clear_day == TODAY + timedelta(days=2) and plan.needed is None


def test_wk_apprentice_items_come_back():
    plan = wk_plan({"overdue": {"1": 5}, "upcoming": {}}, capacity=100, lessons_after=0, today=TODAY)
    # A1 w południe -> A2 (8 h, też dziś) -> A3 jutro (23 h) -> A4 po 47 h -> Guru dopiero za tydzień
    assert [d.reviews for d in plan.days[:4]] == [10, 5, 0, 5]
    assert plan.clear_day == TODAY


def test_wk_lessons_start_after_backlog():
    plan = wk_plan({"overdue": {"5": 10}, "upcoming": {}}, capacity=20, lessons_after=5, today=TODAY)
    assert [d.lessons for d in plan.days[:3]] == [0, 5, 5]
    assert plan.days[1].reviews == 5  # dzisiejsze lekcje wracają po 4 h


def test_wk_backlog_that_never_clears_suggests_pace():
    queue = {"overdue": {"5": 100}, "upcoming": upcoming(30, {"5": 20})}
    plan = wk_plan(queue, capacity=10, lessons_after=5, today=TODAY)
    assert plan.clear_day is None and all(d.lessons == 0 for d in plan.days)
    assert plan.days[0].reviews == 10 and plan.needed == 30  # 20 nowych dziennie + 100 zaległych w 2 tygodnie


def test_wk_plan_reads_upcoming_days():
    queue = {"overdue": {}, "upcoming": {(TODAY + timedelta(days=1)).isoformat(): {"6": 7}}}
    plan = wk_plan(queue, capacity=50, lessons_after=0, today=TODAY)
    assert [d.reviews for d in plan.days[:2]] == [0, 7] and plan.backlog == 0


def test_wk_old_measurement_counts_past_days_as_backlog():
    queue = {"overdue": {"5": 3}, "upcoming": {(TODAY - timedelta(days=1)).isoformat(): {"5": 2}}}
    plan = wk_plan(queue, capacity=10, lessons_after=0, today=TODAY)
    assert plan.backlog == 5 and plan.days[0].reviews == 5


def test_plan_with_wanikani_queue_and_pace():
    wk = FakeWk({ch: i + 1 for i, ch in enumerate(CHARS)}, known="一二", user_level=3)
    snap = {"reviews_available": 120, "lessons_available": 3, "apprentice_count": 10,
            "taken_at": "2026-12-04T08:00:00+00:00",
            "raw_json": json.dumps({"wk_queue": {"overdue": {"5": 120}, "upcoming": {}}, "level_items_total": 100})}
    p = build_goal_plan(Goal("N3", date(2027, 7, 4), []), FakeGrammar({"N3": 4}), FakeKanji(), wk, FakeSrs(), [],
                        NOW, MODE_SENTENCES, snap, [None, 50, 3, 50])
    assert p.wk.capacity == 50 and p.wk.backlog == 120 and p.wk.days[0].reviews == 50
    assert p.wk.clear_day == TODAY + timedelta(days=2)
    assert p.wk.lessons_after == 3  # 100 elementów poziomu / (212 dni / 6 poziomów do progu 80%)
    p90 = build_goal_plan(Goal("N3", date(2027, 7, 4), [], confidence=90), FakeGrammar({"N3": 4}), FakeKanji(),
                          wk, FakeSrs(), [], NOW, MODE_SENTENCES, snap, [None, 50, 3, 50])
    assert p90.wk.lessons_after == 4  # plan pod 90%: 7 poziomów do progu, 100 / (212 / 7)
    assert p.wk_by_day[TODAY + timedelta(days=1)].reviews == 50
    without_queue = build_goal_plan(Goal("N3", date(2027, 7, 4), []), FakeGrammar({"N3": 4}), FakeKanji(), wk,
                                    FakeSrs(), [], NOW, MODE_SENTENCES, {**snap, "raw_json": "{}"}, [50])
    assert without_queue.wk is None and without_queue.wk_today["reviews"] == 120


class LevelKanji:
    """Osobne listy na poziom (jak listy JLPT: każdy poziom ma tylko swoje nowe kanji)."""
    LISTS = {"N5": list("一二"), "N4": list("三四"), "N3": list("五六七八")}

    def list_for_level(self, level):
        return self.LISTS.get(level, [])


def test_goal_kanji_include_lower_levels():
    """Egzamin N3 obejmuje kanji N5 i N4 - progi liczą się z całości (także przy zaliczonym N4)."""
    p = build_goal_plan(Goal("N3", date(2027, 7, 4), ["N4"]), FakeGrammar({"N3": 4}), LevelKanji(), WK,
                        FakeSrs(), [], NOW, MODE_SENTENCES)
    assert (p.kanji.level, p.kanji.total, p.kanji.known) == ("N3", 8, 2)  # 一二 z N5 też się liczą
    assert p.kanji.milestones[0].wk_level == 7  # 80% z 8 kanji = 7. znak (poziom 7)
    n4 = build_goal_plan(Goal("N4", None, []), FakeGrammar({"N4": 4}), LevelKanji(), WK,
                         FakeSrs(), [], NOW, MODE_SENTENCES)
    assert n4.kanji.total == 4


def test_day_done_needs_new_points_grammar_reviews_and_wanikani():
    """"Na dziś zrobione" dopiero, gdy zrobione wszystko: nowa gramatyka, powtórki i WaniKani."""
    goal = Goal("N5", date(2026, 12, 6), [])  # 4 punkty na 2 dni - dziś 2
    learned = [SrsItem("N5", f"N5-{i}", 1, NOW + timedelta(hours=4)) for i in range(2)]
    added = {("N5", "N5-0"), ("N5", "N5-1")}
    done = plan(goal, NOW, srs=FakeSrs(learned, added))
    assert done.new_grammar_done and done.grammar_reviews_done and done.day_done
    assert done.next_review_today == "14:00"
    waiting = plan(goal, NOW, srs=FakeSrs([SrsItem("N5", "N5-0", 1, NOW - timedelta(minutes=5)), learned[1]], added))
    assert waiting.new_grammar_done and not waiting.grammar_reviews_done and not waiting.day_done
    nothing_yet = plan(goal, NOW)
    assert not nothing_yet.new_grammar_done and nothing_yet.grammar_reviews_done and not nothing_yet.day_done
    assert nothing_yet.next_review_today is None

    def measured(reviews):
        return {"reviews_available": reviews, "lessons_available": 0, "apprentice_count": 0,
                "taken_at": NOW.isoformat(), "raw_json": "{}"}
    assert not plan(goal, NOW, srs=FakeSrs(learned, added), snapshot=measured(10)).day_done  # WaniKani czeka
    assert plan(goal, NOW, srs=FakeSrs(learned, added), snapshot=measured(0)).day_done


def test_wk_plan_counts_reviews_done_today():
    """Zrobione przed pomiarem wlicza się w dzisiejszą średnią: plan dnia = zrobione + reszta."""
    queue = {"overdue": {"5": 120}, "upcoming": {}}
    fresh = wk_plan(queue, capacity=50, lessons_after=0, today=TODAY)
    half = wk_plan(queue, capacity=50, lessons_after=0, today=TODAY, done_reviews=30)
    assert (half.days[0].reviews, half.days[0].reviews_done) == (50, 30) and not half.days[0].complete
    assert half.days[0].left == fresh.days[0].left + 30  # dziś zostało tylko 20 do zrobienia
    more = wk_plan(queue, capacity=50, lessons_after=0, today=TODAY, done_reviews=70)
    assert (more.days[0].reviews, more.days[0].reviews_done) == (70, 70) and more.days[0].complete
    assert not more.days[1].reviews_done  # zrobione liczy się tylko dziś


def test_wk_plan_counts_lessons_done_today():
    plan = wk_plan({"overdue": {}, "upcoming": {}}, capacity=50, lessons_after=10, today=TODAY, done_lessons=4)
    today = plan.days[0]
    assert (today.lessons, today.lessons_done) == (10, 4) and not today.complete
    assert today.reviews == 6  # pozostałe 6 lekcji wraca na recenzję po 4 h


def test_plan_checks_wanikani_done_today():
    wk = FakeWk({ch: i + 1 for i, ch in enumerate(CHARS)}, known="一二", user_level=3)
    by_day = {"since": (TODAY - timedelta(days=13)).isoformat(), "days": {TODAY.isoformat(): 50}}
    raw = {"wk_queue": {"overdue": {"5": 300}, "upcoming": {}}, "level_items_total": 100,
           "reviews_by_day": by_day, "lessons_by_day": {**by_day, "days": {TODAY.isoformat(): 2}}}
    snap = {"reviews_available": 300, "lessons_available": 3, "apprentice_count": 10,
            "taken_at": "2026-12-04T08:00:00+00:00", "raw_json": json.dumps(raw)}

    def plan(snapshot):
        return build_goal_plan(Goal("N3", date(2027, 7, 4), []), FakeGrammar({"N3": 4}), FakeKanji(), wk,
                               FakeSrs(), [], NOW, MODE_SENTENCES, snapshot, [50])

    done = plan(snap)
    assert (done.wk.days[0].reviews_done, done.wk.days[0].lessons_done) == (50, 2) and done.wk_complete
    old = plan({**snap, "raw_json": json.dumps({"reviews_by_day": {**by_day, "days": {TODAY.isoformat(): 20}}})})
    assert old.wk is None and old.wk_reviews_done == 20 and old.wk_reviews_today == 50
    assert old.wk_complete is False


def test_wk_reviews_today_without_queue_follows_your_average():
    """Pomiar bez kolejki (sprzed zmiany): dziś tyle, ile zwykle robisz - nie wszystkie czekające."""
    wk = FakeWk({ch: i + 1 for i, ch in enumerate(CHARS)}, known="一二", user_level=3)
    snap = {"reviews_available": 120, "lessons_available": 3, "apprentice_count": 10,
            "taken_at": "2026-12-04T08:00:00+00:00", "raw_json": "{}"}

    def plan(daily):
        return build_goal_plan(Goal("N3", date(2027, 7, 4), []), FakeGrammar({"N3": 4}), FakeKanji(), wk,
                               FakeSrs(), [], NOW, MODE_SENTENCES, snap, daily)

    busy = plan([50, None, 50])
    assert busy.wk is None and busy.wk_capacity == 50 and busy.wk_reviews_today == 50
    assert plan([200]).wk_reviews_today == 120  # wszystkie czekające mieszczą się w średniej
    assert plan([]).wk_capacity is None and plan([]).wk_reviews_today == 120  # bez historii - czekające


def test_kanji_goal_pct_without_kanji():
    assert kanji_goal("N1", [], FakeWk({}), 1, None, None, TODAY).pct == 0


def test_goal_store_keeps_confidence(tmp_path):
    path = tmp_path / "plan_goal.json"
    assert Goal("N3").confidence == 80
    GoalStore(path).save(Goal("N3", date(2027, 7, 4), ["N5"], confidence=90))
    assert GoalStore(path).load() == Goal("N3", date(2027, 7, 4), ["N5"], confidence=90)
    path.write_text('{"target": "N3", "confidence": 55}', encoding="utf-8")
    assert GoalStore(path).load().confidence == 80  # tylko 80 albo 90


def test_milestone_verdicts():
    """Pewność progu: czy zdążysz przed egzaminem. Bez Twojego tempa - z tempa WaniKani."""
    def verdicts(days_left, pace=None, user_level=3):
        g = kanji_goal("N3", CHARS, WK, user_level=user_level, days_left=days_left, pace=pace, today=TODAY)
        return [m.verdict for m in g.milestones]
    assert verdicts(100) == ["spokojnie", "spokojnie", None]  # 16,7 i 14,3 dnia na poziom; 100% bez oceny
    assert verdicts(70) == ["realnie", "realnie", None]  # 11,7 i 10 dni
    assert verdicts(50) == ["na granicy", "na granicy", None]  # 8,3 i 7,1
    assert verdicts(40) == ["nie da się", "nie da się", None]  # poniżej 7 dni na poziom
    assert verdicts(70, pace=8.5) == ["spokojnie", "realnie", None]  # Twoje tempo z zapasem / prawie na styk
    assert verdicts(70, pace=12.0) == ["trzeba przyspieszyć", "trzeba przyspieszyć", None]
    assert verdicts(None) == [None, None, None]  # bez daty egzaminu
    assert verdicts(70, user_level=9)[0] is None  # osiągnięte


def test_schedule_for_part_of_points_spreads_evenly():
    """Plan pod 80%: do egzaminu część punktów, dziennie raz 1, raz 2 - średnio tyle, ile trzeba."""
    queue = [gp("N4", i) for i in range(40)]
    exam = TODAY + timedelta(days=20)
    s = grammar_schedule(queue, [], days_left=20, today=TODAY, exam_date=exam, goal_count=30)
    assert (s.total, s.rate, s.per_week) == (30, 1.5, 11)
    assert {len(d.new) for d in s.days} == {1, 2}
    assert s.beyond == [("N4", 10)]  # poza progiem - po egzaminie
    whole = grammar_schedule(queue, [], days_left=20, today=TODAY, exam_date=exam, horizon=20, goal_count=30)
    assert [p.id for d in whole.days for p in d.new] == [f"N4-{i}" for i in range(30)]
    assert whole.later == []


def plan_share(confidence, srs=None):
    return build_goal_plan(Goal("N3", date(2027, 7, 4), ["N4"], confidence), FakeGrammar({"N5": 2, "N4": 3, "N3": 10}),
                           FakeKanji(), WK, srs or FakeSrs(), [], NOW, MODE_SENTENCES).grammar


def test_plan_confidence_cuts_only_target_level():
    """Niższe poziomy w całości (także zaliczone), 80 albo 90% dotyczy gramatyki poziomu celu."""
    p80, p90 = plan_share(80), plan_share(90)
    assert (p80.total, p90.total) == (2 + 3 + 8, 2 + 3 + 9)
    assert p80.beyond == [("N3", 2)] and p90.beyond == [("N3", 1)]
    learned = FakeSrs([SrsItem("N3", f"N3-{i}", 5, NOW + timedelta(days=3)) for i in (7, 8)])  # nauczone wcześniej
    assert plan_share(80, learned).total == 2 + 3 + 6  # 8 z N3 do egzaminu, 2 już są


def test_points_added_today_beyond_share_stay_in_plan():
    """Dziś dodane punkty celu ponad próg nie wypychają z planu niższych poziomów."""
    srs = FakeSrs([SrsItem("N3", f"N3-{i}", 5, NOW + timedelta(days=3)) for i in range(8)]
                  + [SrsItem("N3", "N3-8", 0, NOW)], added_today={("N3", "N3-8")})
    s = plan_share(80, srs)
    assert s.total == 2 + 3 + 1 and s.beyond == [("N3", 1)]
    assert [p.id for d in s.days for p in d.new][:5] == ["N5-0", "N5-1", "N4-0", "N4-1", "N4-2"]
