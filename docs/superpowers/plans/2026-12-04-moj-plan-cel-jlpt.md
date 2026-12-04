# „Mój plan”: cel JLPT – plan wdrożenia

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Sekcja „Mój cel” na górze `/plan`: cel JLPT, termin z kalendarza (różowe pierwsze niedziele lipca i grudnia), zaliczone poziomy, progi kanji WaniKani z potrzebnym tempem i tygodniowy harmonogram gramatyki.

**Architecture:** Czyste obliczenia w nowym module `japanese_app/goal.py` (ustawienia, terminy, progi kanji, tempo, kolejka gramatyki) – bez Flaska, łatwe do testów. Route `/plan` składa `GoalPlan` z danych lokalnych, `POST /plan/cel` zapisuje `data/cache/plan_goal.json`. Kalendarz to mały skrypt nakładany na zwykłe `<input type="date">`.

**Tech Stack:** Python 3.13, Flask + Jinja, pytest, Tailwind 3.4 (lokalny build), zwykły JavaScript.

**Spec:** `docs/superpowers/specs/2026-12-04-moj-plan-cel-jlpt-design.md`

## Global Constraints

- Teksty w UI po polsku, z ogonkami (test `NO_DIACRITICS` w `tests/test_web.py`).
- Tylko dane lokalne; strona nie czeka na API; testy bez sieci.
- Progi kanji: 80%, 90%, 100%. Ostrzeżenie, gdy potrzeba mniej niż **7 dni na poziom**.
- Tempo: średnia z ostatnich maks. **3** ukończonych poziomów, przejściowych w ciągu **180** dni, bez poziomów dłuższych niż **60** dni.
- Gramatyka: ostrzeżenie powyżej **25** punktów tygodniowo.
- Terminy: pierwsza niedziela lipca i grudnia; skróty pod kalendarzem: **4** najbliższe.
- Nowe klasy Tailwinda → `npm run build:css` (test `test_static_css.py`).
- **Bez commitów** – o commitach decyduje właścicielka repozytorium (zamiast kroków „Commit”: nic).
- Testy uruchamiać: `python -m pytest` z folderu `japanese_app/`.

## Review Focus

1. Dzień egzaminu (`days_left == 0`) i dzień po nim – komunikat „dziś” / „za Tobą”, bez dzielenia przez zero (Task 3, Task 4).
2. Ręcznie zepsuty `plan_goal.json` (zły JSON, nieznany poziom, zła data) – traktowany jak brak celu albo bez złego pola, strona działa (Task 1).
3. Kanji spoza WaniKani albo brak jakichkolwiek kanji celu w WK – progi je pomijają, bez `IndexError` (Task 2).
4. Poziom WK już za progiem – próg „osiągnięty”, 0 poziomów, bez tempa (Task 2).
5. Pusta kolejka gramatyki (wszystko w powtórkach / cel oznaczony jako zaliczony) – 0 tygodniowo, komunikat (Task 3).

---

### Task 1: Ustawienia celu i terminy egzaminu

**Files:**
- Create: `japanese_app/goal.py`
- Test: `tests/test_goal.py`

**Interfaces:**
- Produces:
  - `Goal(target: str, exam_date: date | None, done: list[str])` – dataclass.
  - `GoalStore(path: Path)`: `.load() -> Goal | None`, `.save(goal: Goal) -> None` (atomowo: plik `.tmp` + `os.replace`). JSON: `{"target": "N3", "exam_date": "2026-12-06", "done": ["N5"]}`.
  - `first_sunday(year: int, month: int) -> date`
  - `exam_dates(today: date, n: int = 4) -> list[date]` – pierwsze niedziele lipca/grudnia `>= today`, rosnąco.
  - `is_exam_day(d: date) -> bool`
  - `format_date_pl(d: date) -> str` – `"4.07.2027"`.

- [ ] **Step 1: Testy**

```python
def test_exam_dates_from_today():
    assert exam_dates(date(2026, 12, 4)) == [date(2026, 12, 6), date(2027, 7, 4), date(2027, 12, 5), date(2028, 7, 2)]
    assert exam_dates(date(2026, 12, 6), n=1) == [date(2026, 12, 6)]   # dzień egzaminu się liczy
    assert exam_dates(date(2026, 12, 7), n=1) == [date(2027, 7, 4)]

def test_is_exam_day():
    assert is_exam_day(date(2027, 7, 4)) and not is_exam_day(date(2027, 7, 11)) and not is_exam_day(date(2027, 6, 6))

def test_format_date_pl():
    assert format_date_pl(date(2027, 7, 4)) == "4.07.2027"

def test_store_roundtrip(tmp_path):
    store = GoalStore(tmp_path / "plan_goal.json")
    assert store.load() is None
    store.save(Goal("N3", date(2027, 7, 4), ["N5"]))
    assert store.load() == Goal("N3", date(2027, 7, 4), ["N5"])

def test_store_tolerates_broken_file(tmp_path):
    path = tmp_path / "plan_goal.json"
    path.write_text("{zepsute", encoding="utf-8")
    assert GoalStore(path).load() is None
    path.write_text('{"target": "N9"}', encoding="utf-8")
    assert GoalStore(path).load() is None                       # nieznany cel = brak celu
    path.write_text('{"target": "N3", "exam_date": "jutro", "done": ["N5", "X"]}', encoding="utf-8")
    assert GoalStore(path).load() == Goal("N3", None, ["N5"])   # złe pola pominięte
```

- [ ] **Step 2:** `python -m pytest tests/test_goal.py -q` → FAIL (brak modułu).
- [ ] **Step 3:** Implementacja w `japanese_app/goal.py` (poziomy z `config.JLPT_LEVELS`; `done` w kolejności `JLPT_LEVELS`).
- [ ] **Step 4:** `python -m pytest tests/test_goal.py -q` → PASS.

### Task 2: Progi kanji i tempo

**Files:**
- Modify: `japanese_app/goal.py`
- Test: `tests/test_goal.py`

**Interfaces:**
- Consumes: `WaniKaniProgress.get(ch) -> KanjiProgress | None` (`.level`, `.status`).
- Produces:
  - `MIN_DAYS_PER_LEVEL = 7`, `MILESTONES = (80, 90, 100)`, `PACE_LAST_N = 3`, `PACE_WINDOW_DAYS = 180`, `PACE_MAX_LEVEL_DAYS = 60`.
  - `Milestone(pct: int, wk_level: int, levels_left: int, days_per_level: float | None, eta: date | None)`; property `reached` (`levels_left == 0`), property `possible` (`days_per_level is None or >= MIN_DAYS_PER_LEVEL`). Porównanie `eta` z datą egzaminu robi szablon.
  - `KanjiGoal(level: str, total: int, known: int, not_in_wk: int, milestones: list[Milestone])`
  - `kanji_goal(level: str, chars: list[str], wk, user_level: int, days_left: int | None, pace: float | None, today: date) -> KanjiGoal`
  - `recent_pace(levels: list[dict], today: date) -> float | None` – `levels` jak `ProgressStore.levels_history()` (`level`, `started_at`, `passed_at`, `duration_days`).

Algorytm progu: `in_wk = sorted(poziomy WK kanji celu)`; `need = ceil(pct/100 * len(in_wk))`; `wk_level = in_wk[need - 1]`; `levels_left = max(0, wk_level - user_level + 1)`; `days_per_level = days_left / levels_left` gdy `levels_left` i `days_left` > 0, inaczej `None`; `eta = today + levels_left * pace` (dni) gdy `pace` i `levels_left`. Bez kanji w WK: `milestones = []`.

- [ ] **Step 1: Testy** (fałszywy `wk` z `get()` zwracającym `KanjiProgress(ch, poziom, status, etap)`)

```python
def test_milestones_levels_and_needed_pace():
    # 10 kanji na poziomach 1..10, jesteś na 3, 70 dni do egzaminu
    g = kanji_goal("N3", chars, wk, user_level=3, days_left=70, pace=None, today=date(2026, 12, 4))
    assert [(m.pct, m.wk_level, m.levels_left) for m in g.milestones] == [(80, 8, 6), (90, 9, 7), (100, 10, 8)]
    assert g.milestones[0].days_per_level == pytest.approx(70 / 6) and g.milestones[0].possible
    assert not kanji_goal("N3", chars, wk, 3, 40, None, date(2026, 12, 4)).milestones[2].possible  # 40/8 = 5 dni

def test_milestone_already_reached():
    g = kanji_goal("N3", chars, wk, user_level=9, days_left=70, pace=10.0, today=date(2026, 12, 4))
    m80 = g.milestones[0]
    assert m80.reached and m80.days_per_level is None and m80.eta is None
    assert g.milestones[2].eta == date(2026, 12, 4) + timedelta(days=20)   # 2 poziomy x 10 dni

def test_kanji_outside_wanikani_are_skipped():
    g = kanji_goal("N1", ["一", "鬱"], wk_only_ichi, user_level=1, days_left=None, pace=None, today=date(2026, 12, 4))
    assert (g.total, g.not_in_wk) == (2, 1) and g.milestones[-1].wk_level == 1
    assert kanji_goal("N1", ["鬱"], wk_only_ichi, 1, None, None, date(2026, 12, 4)).milestones == []

def test_recent_pace_skips_breaks_and_old_levels():
    today = date(2026, 12, 4)
    levels = [lvl(5, passed="2026-06-01", days=10),     # starszy niż 180 dni – pominięty
              lvl(6, passed="2026-10-01", days=12),
              lvl(7, passed="2026-11-15", days=1170),   # przerwa – pominięty
              lvl(8, passed=None, days=None)]
    assert recent_pace(levels, today) == 12
    assert recent_pace(levels[2:], today) is None
```

- [ ] **Step 2:** `python -m pytest tests/test_goal.py -q` → nowe testy FAIL.
- [ ] **Step 3:** Implementacja w `goal.py`.
- [ ] **Step 4:** `python -m pytest tests/test_goal.py -q` → PASS.

### Task 3: Kolejka gramatyki i całość planu

**Files:**
- Modify: `japanese_app/goal.py`
- Test: `tests/test_goal.py`

**Interfaces:**
- Consumes: `GrammarService.by_level(level) -> list[GrammarPoint]` (kolejność nauki), `GrammarSrs.learned_ids() -> set[(poziom, id)]`, `readability_by_id(points, wk, mode)` z `recommend.py`, wszystko z Task 1–2.
- Produces:
  - `MAX_POINTS_PER_WEEK = 25`
  - `grammar_queue(grammar, target: str, done: list[str], learned: set[tuple[str, str]]) -> list[GrammarPoint]` – poziomy od N5 do celu włącznie, bez zaliczonych i bez punktów w powtórkach.
  - `GrammarSchedule(total: int, per_week: int, per_day: float, this_week: list[GrammarPoint], next_week: list[GrammarPoint], later: list[tuple[str, int]])`; property `too_many` (`per_week > MAX_POINTS_PER_WEEK`). `later` = (poziom, liczba) dla reszty kolejki, w kolejności poziomów.
  - `grammar_schedule(queue: list[GrammarPoint], days_left: int) -> GrammarSchedule` – `weeks = ceil(days_left / 7)`; `per_week = ceil(total / weeks)` (0 dla pustej kolejki); `per_day = total / days_left`.
  - `GoalPlan(goal: Goal, today: date, days_left: int | None, exam_passed: bool, user_level: int | None, pace: float | None, kanji: KanjiGoal | None, grammar: GrammarSchedule | None, readability: dict)`; property `weeks_left` (`ceil(days_left / 7)` albo `None`).
  - `build_goal_plan(goal, grammar, kanji_service, wk, learned, levels_history, today, mode) -> GoalPlan`. `days_left = (exam_date - today).days` gdy data jest; `exam_passed = days_left < 0`. `kanji` = `None` bez danych WK (`not wk.loaded` lub brak `user_level`); `user_level` z `wk.public_state()["user_level"]`. `grammar` = `None`, gdy brak daty albo `days_left <= 0`. `readability` = `readability_by_id(this_week + next_week, wk, mode)`.

- [ ] **Step 1: Testy** (fałszywe `grammar` z `by_level`, punkty `GrammarPoint(id=..., level=..., title=...)`)

```python
def test_queue_skips_done_levels_and_reviews():
    q = grammar_queue(fake_grammar({"N5": 3, "N4": 2, "N3": 2, "N2": 5}), "N3", ["N5"], {("N4", "N4-0")})
    assert [p.id for p in q] == ["N4-1", "N3-0", "N3-1"]

def test_schedule_splits_into_weeks():
    s = grammar_schedule(points(30), days_left=21)          # 3 tygodnie
    assert (s.total, s.per_week, len(s.this_week), len(s.next_week)) == (30, 10, 10, 10)
    assert s.later == [("N4", 10)] and not s.too_many
    assert grammar_schedule(points(30), days_left=7).too_many  # 30 w tydzień

def test_empty_queue():
    s = grammar_schedule([], days_left=30)
    assert (s.total, s.per_week, s.this_week, s.later) == (0, 0, [], [])

def test_plan_on_exam_day_and_after():
    today = date(2026, 12, 6)
    on_day = build_goal_plan(Goal("N3", today, []), ..., today=today, ...)
    assert on_day.days_left == 0 and not on_day.exam_passed and on_day.grammar is None
    after = build_goal_plan(Goal("N3", today, []), ..., today=date(2026, 12, 7), ...)
    assert after.exam_passed and after.grammar is None

def test_plan_without_date_or_wanikani():
    p = build_goal_plan(Goal("N3", None, []), ..., wk=not_loaded_wk, ...)
    assert p.days_left is None and p.kanji is None and p.grammar is None
```

- [ ] **Step 2:** `python -m pytest tests/test_goal.py -q` → nowe testy FAIL.
- [ ] **Step 3:** Implementacja w `goal.py`.
- [ ] **Step 4:** `python -m pytest tests/test_goal.py -q` → PASS.

### Task 4: Strona – sekcja „Mój cel”, formularz, kalendarz

**Files:**
- Modify: `japanese_app/web/app.py` (`app.config["GOAL"] = GoalStore(cache_dir / "plan_goal.json")`, filtr `pl_date` = `format_date_pl`)
- Modify: `japanese_app/web/routes.py` (`_goal()`, `plan()`, nowy `POST /plan/cel` → `save_goal`)
- Create: `japanese_app/web/templates/_plan_goal.html` (makro `goal_section(goal_plan, goal, exam_dates, today)`)
- Modify: `japanese_app/web/templates/plan.html` (sekcja nad `{% if not recs %}`; skrypt w `{% block scripts %}`)
- Create: `japanese_app/web/static/js/exam-calendar.js`
- Modify: `japanese_app/web/static/css/tailwind.css` (przez `npm run build:css`)
- Modify: `README.md` (opis „Mój plan”), `PLAN.md` (odhaczenie)
- Test: `tests/test_web.py`

**Interfaces:**
- Consumes: wszystko z `goal.py`; `_snapshots().store.levels_history()`; `_srs().learned_ids()`; `readability_mode()`.
- Produces:
  - `plan()` renderuje `plan.html` z `recs`, `goal`, `goal_plan` (albo `None` bez celu), `exam_dates=exam_dates(today, 4)`, `calendar_dates=exam_dates(today, 10)`, `today`.
  - `POST /plan/cel`: pola `target`, `done` (wielokrotne), `exam_date` (`YYYY-MM-DD` albo puste). Zły poziom albo data w przeszłości/zła → `flash(..., "error")`, bez zapisu. Sukces → `flash("Zapisano cel.", "success")`. Zawsze `redirect(url_for("plan"))`.
  - Kalendarz: `<input type="date" name="exam_date" id="exam-date" min="{today}" value="..." data-exam-dates='[...]'>` + przyciski `<button type="button" data-exam-date="YYYY-MM-DD">`. `exam-calendar.js` zamienia pole na `type="hidden"` i rysuje miesiąc: nagłówek „grudzień 2026” z ‹ ›, dni Pn–Nd, dni z `data-exam-dates` na różowo (`bg-sakura-100 text-sakura-700 font-semibold`), wybrany dzień `bg-sakura-600 text-white`, dni przed `min` wyszarzone i nieklikalne; start w miesiącu wybranej daty, inaczej w bieżącym. Przyciski skrótów ustawiają datę i przełączają miesiąc. Bez JS: zwykłe pole daty.

Treści (dokładnie): nagłówek „Mój cel: JLPT N3”, odliczanie „egzamin D.MM.RRRR (za N dni, T tyg.)”, w dniu egzaminu „Egzamin dziś - powodzenia!”, po egzaminie „Egzamin 6.12.2026 za Tobą - gdy przyjdą wyniki, zaznacz poziom jako zaliczony i wybierz kolejny termin.”, bez tempa „Twoje tempo: za mało danych - pokaże się po ukończeniu poziomu L.”, pusty formularz „Wybierz cel”. Formularz w `<details>` („Zmień cel”), otwarty, gdy celu nie ma. Pozostała treść jak w szkicu w spec.

- [ ] **Step 1: Testy w `tests/test_web.py`**

```python
def test_plan_without_goal_shows_form(client):
    page = client.get("/plan").get_data(as_text=True)
    assert "Wybierz cel" in page and 'data-exam-dates' in page
    assert exam_dates(date.today(), 1)[0].isoformat() in page

def test_save_goal_and_show_countdown(app, client, set_progress):
    set_progress({"日": "known"}, user_level=8)
    exam = exam_dates(date.today(), 2)[1]
    r = client.post("/plan/cel", data={"target": "N3", "done": ["N5"], "exam_date": exam.isoformat()})
    assert r.status_code == 302 and r.headers["Location"] == "/plan"
    assert app.config["GOAL"].load() == Goal("N3", exam, ["N5"])
    text = visible_text(client.get("/plan"))
    assert "Mój cel: JLPT N3" in text and f"egzamin {format_date_pl(exam)}" in text
    assert "Ten tydzień" in text and "Twoje tempo: za mało danych" in text

def test_save_goal_rejects_bad_input(app, client):
    client.post("/plan/cel", data={"target": "N9", "exam_date": ""})
    client.post("/plan/cel", data={"target": "N3", "exam_date": "2020-01-01"})
    assert app.config["GOAL"].load() is None

def test_plan_after_exam(app, client):
    app.config["GOAL"].save(Goal("N3", date.today() - timedelta(days=1), []))
    text = visible_text(client.get("/plan"))
    assert "za Tobą" in text and "Ten tydzień" not in text
```

- [ ] **Step 2:** `python -m pytest tests/test_web.py -q -k "goal or exam"` → FAIL.
- [ ] **Step 3:** Route, szablon, skrypt kalendarza, wpisy w `app.py`.
- [ ] **Step 4:** `npm run build:css`, potem `python -m pytest -q` → wszystkie PASS (łącznie z `test_static_css.py` i `NO_DIACRITICS`).
- [ ] **Step 5:** Sprawdzenie na żywo: `python run.py`, `/plan` – kalendarz (różowe 6.12.2026, 4.07.2027), zapis celu, harmonogram; README i PLAN.md uzupełnione.
