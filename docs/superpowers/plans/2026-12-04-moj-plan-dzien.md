# „Mój plan”: plan dnia i formularz celu – plan wdrożenia

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** „Zrób dziś / Jutro / dni 3–7” w sekcji celu i czytelniejszy formularz wyboru celu.
**Architecture:** obliczenia w `japanese_app/goal.py` (czyste funkcje), dane z `GrammarSrs`
i ostatniego pomiaru WaniKani; widok w `_plan_goal.html`, skrypt `static/js/plan-goal.js`
(dawny `exam-calendar.js`).
**Spec:** `docs/superpowers/specs/2026-12-04-moj-plan-cel-jlpt-design.md` (sekcja „Zmiana 2”).

## Global Constraints
- Jak w planie `2026-12-04-moj-plan-cel-jlpt.md` (polski z ogonkami, dane lokalne, bez commitów, `npm run build:css`).
- Horyzont: 7 dni; ostrzeżenie > 25 nowych tygodniowo; przyszłe nowe punkty dodawane o 12:00.

## Review Focus
1. Egzamin w ciągu 7 dni – lista kończy się dniem egzaminu (Task 1).
2. Więcej punktów dodanych dziś niż dzienna norma – „Dziś” bez nowych, reszta dni bez przesunięcia wstecz (Task 1).
3. Punkty dodane dziś spoza zakresu celu (np. N5 przy zaliczonym N5) – nie liczą się do „Dziś” (Task 2).
4. Brak pomiaru WaniKani – brak wiersza WK, strona działa (Task 2, Task 3).
5. Zaległe powtórki (termin w przeszłości) – liczą się dziś, nie w przeszłym dniu (Task 1).

### Task 1: Dni, powtórki, WK dziś (`goal.py`)
**Produces:**
- `GrammarSrs.added_since(since: datetime) -> set[tuple[str, str]]` (`srs.py`).
- `DayPlan(day: date, new: list, added: list, reviews: int = 0, exam: bool = False)`.
- `GrammarSchedule(total: int, per_day: int, days: list[DayPlan], later: list[tuple[str, int]])`; `per_week = per_day * 7`; `too_many = per_week > 25`.
- `grammar_schedule(queue, added_today: list, days_left: int, today: date, exam_date: date, horizon: int = 7) -> GrammarSchedule`.
- `review_forecast(items: list[SrsItem], now: datetime, new_by_day: dict[date, int], horizon: int = 7) -> dict[date, int]` – symulacja dobrych odpowiedzi, dzień w strefie `now`.
- `wk_today(snapshot: dict | None) -> dict | None` – `{"reviews", "lessons", "recommended", "taken_at"}` (`taken_at` jako "HH:MM" lokalnie).
- `until_text(days: int) -> str` – `"za 2 dni"`, `"za ok. 7 mies."` (od 60 dni).
- [ ] Testy w `tests/test_goal.py` (RED) → implementacja → GREEN.

### Task 2: `build_goal_plan` z nowymi danymi
**Produces:** `build_goal_plan(goal, grammar, kanji_service, wk, srs, levels_history, now: datetime, mode, snapshot: dict | None = None) -> GoalPlan`; `GoalPlan` zyskuje `wk_today`, `due_now: int`; `readability` liczona dla punktów z `days`. `srs` ma `learned_ids()`, `all_items()`, `added_since()`.
- [ ] Testy (RED) → implementacja → GREEN; route `/plan` przekazuje `datetime.now().astimezone()` i ostatni pomiar.

### Task 3: Widok i formularz
- Szablon wg spec „Zmiana 2”; `POST /plan/cel` pomija cel w `done`; `next` przy „Nauczone → powtórki” = `/plan#dzis`.
- [ ] Testy stron (RED) → widok → `npm run build:css` → cała suita → podgląd na kopii danych + kalendarz w Node.
