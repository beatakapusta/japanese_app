"""Strony aplikacji: render, polskie teksty, postęp WaniKani, plan, nawigacja, translator."""
import html
import json
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from fakes import FakeDeepL, FakeWaniKani, kanji_subject

import japanese_app.translator_runner as translator_runner
import japanese_app.wk_progress as wk_progress
from japanese_app.goal import Goal, exam_dates, format_date_pl
from japanese_app.translator.cache import JsonCache
from japanese_app.translator.pipeline import TranslationPipeline
from japanese_app.web.app import days_pl, plural_pl

PAGES = ["/", "/plan", "/jlpt/N5", "/jlpt/N5/kanji", "/jlpt/N5/grammar", "/jlpt/N5/grammar/n5-001",
         "/kanji/日", "/translator", "/grammar/import", "/search?q=xyz"]
# Typowe polskie słowa zapisane bez ogonków - nie mogą wrócić do interfejsu.
NO_DIACRITICS = re.compile(
    r"\b(Otworz|Przyklad\w*|przyklad\w*|wiecej|jesli|zostana|lacznie|punktow|recznie|Wskazowki|"
    r"Przeladuj|pobrac|tlumacz\w*|Tlumacz\w*|znaczen|mozesz|Mozesz|Pomin|sie)\b")


def visible_text(response) -> str:
    raw = re.sub(r"<script.*?</script>|<[^>]+>", " ", response.data.decode(), flags=re.S)
    return re.sub(r"\s+", " ", html.unescape(raw))


@pytest.mark.parametrize("url", PAGES)
def test_pages_render_in_polish(client, url):
    response = client.get(url)
    assert response.status_code == 200
    assert not NO_DIACRITICS.findall(visible_text(response))


def test_unknown_level_is_404(client):
    assert client.get("/jlpt/N9").status_code == 404


def test_level_overview_shows_all_kanji(app, client):
    total = len(app.config["KANJI"].list_for_level("N1"))
    body = client.get("/jlpt/N1").data.decode()
    assert len(re.findall(r'href="/kanji/', body)) == total > 1000


def test_without_wanikani_pages_hint_token(client):
    assert "WANIKANI_API_TOKEN" in visible_text(client.get("/jlpt/N5/kanji"))
    assert "Zacznij tutaj" in visible_text(client.get("/"))


# --- postęp WaniKani ---

def test_kanji_tiles_and_detail_show_progress(client, set_progress):
    set_progress({"日": "known", "本": "apprentice", "人": "lesson"})
    body = client.get("/jlpt/N5/kanji").data.decode()
    assert "Znasz" in body and 'class="kanji-tile srs-guru" title="WaniKani poz. 1 · Guru 1"' in body
    detail = visible_text(client.get("/kanji/本"))
    assert "Apprentice 2" in detail and "JLPT: N5" in detail
    assert "Tego kanji nie ma w WaniKani" in visible_text(client.get("/kanji/々"))


def test_refresh_downloads_and_caches_progress(app, monkeypatch, data_dir):
    account = FakeWaniKani(
        subjects=[{"id": 1, "data": {"characters": "日", "level": 1}},
                  {"id": 2, "data": {"characters": "旧", "level": 1, "hidden_at": "2020"}}],
        assignments=[{"subject_id": 1, "srs_stage": 5, "unlocked_at": "x", "passed_at": "x"}],
        user_level=3,
    )
    monkeypatch.setattr(wk_progress, "WaniKaniClient", lambda token: account)
    progress = app.config["WK_PROGRESS"]
    progress._token = "fake"
    assert progress.refresh_async()
    while progress.refreshing:
        time.sleep(0.02)
    assert progress.public_state()["user_level"] == 3 and not progress.public_state()["error"]
    assert progress.status("日") == "known" and progress.status("旧") == "not_in_wk"
    reloaded = wk_progress.WaniKaniProgress("", data_dir / "cache" / "wk_progress.json")
    assert reloaded.status("日") == "known"


def test_refresh_redirect_stays_local(client):
    assert client.post("/wanikani/refresh", data={"next": "https://evil.example/"}).headers["Location"] == "/"
    assert client.post("/wanikani/refresh", data={"next": "/jlpt/N4/kanji"}).headers["Location"] == "/jlpt/N4/kanji"


# --- gramatyka: czytania po kliknięciu, nawigacja, lista ---

def test_example_readings_hidden_until_click(client, set_progress):
    set_progress({"私": "known"})
    body = client.get("/jlpt/N5/grammar/n5-001").data.decode()
    assert 'class="wk-kanji wk-known"' in body and 'class="wk-kanji wk-unknown"' in body
    assert "js/readings.js" in body and 'id="toggle-readings"' in body
    assert "Pokaż całe czytanie" not in body
    static = Path(__file__).parent.parent / "japanese_app/web/static"
    assert "toggleReading" in (static / "js/readings.js").read_text(encoding="utf-8")
    css = (static / "css/style.css").read_text(encoding="utf-8")
    assert "ruby.wk-kanji rt {\n  visibility: hidden;" in css


def test_grammar_navigation_between_points(app, client):
    points = app.config["GRAMMAR"].by_level("N5")
    first = client.get(f"/jlpt/N5/grammar/{points[0].id}").data.decode()
    assert 'id="prev-link"' not in first and 'id="next-link"' in first and f"1 / {len(points)}" in first
    last = client.get(f"/jlpt/N5/grammar/{points[-1].id}").data.decode()
    assert 'id="next-link"' not in last and "ArrowRight" in last


def test_grammar_list_grouped_with_filter(client):
    body = client.get("/jlpt/N5/grammar").data.decode()
    assert body.count('class="grammar-row"') == 12 and 'id="filter"' in body and "Twoje punkty" in body


# --- plan i strona główna ---

def test_plan_and_home_with_progress(client, set_progress):
    set_progress({ch: "known" for ch in "私学生今日寒山田先猫雨降語本水飲公園散歩学校行七時起部屋"})
    plan = visible_text(client.get("/plan"))
    assert "Gramatyka na teraz: N5" in plan and "co najmniej 3 zdania" in plan
    home = visible_text(client.get("/"))
    assert "Gramatyka na teraz" in home and "poz. 7" in home and "Twoja nauka japońskiego" in home


def test_readability_mode_switch_is_remembered(client, set_progress):
    set_progress({"私": "known"})
    response = client.post("/plan/tryb/kanji", data={"next": "/plan"})
    assert response.headers["Location"] == "/plan" and "czytelnosc=kanji" in response.headers["Set-Cookie"]
    assert re.search(r"znasz \d+% kanji", client.get("/jlpt/N5/grammar").data.decode())
    bad = client.post("/plan/tryb/zly", data={"next": "https://evil.example"})
    assert "czytelnosc" not in bad.headers.get("Set-Cookie", "") and bad.headers["Location"] == "/plan"


# --- mój cel JLPT ---

def test_plan_without_goal_shows_form(client):
    page = client.get("/plan").get_data(as_text=True)
    assert "data-exam-dates" in page and "plan-goal.js" in page
    assert exam_dates(date.today(), 1)[0].isoformat() in page
    text = visible_text(client.get("/plan"))
    assert "Wybierz cel" in text and "Mój cel: JLPT" not in text and "Zrób dziś" not in text
    assert "Do jakiego poziomu się przygotowujesz?" in text and "Które poziomy masz zaliczone?" in text
    assert "Kiedy egzamin?" in text and "Anuluj" not in text


def test_save_goal_and_show_countdown(app, client, set_progress):
    set_progress({"日": "known"}, user_level=8)
    exam = exam_dates(date.today() + timedelta(days=1), 2)[1]
    r = client.post("/plan/cel", data={"target": "N3", "done": ["N5"], "exam_date": exam.isoformat()})
    assert r.status_code == 302 and r.headers["Location"] == "/plan"
    assert app.config["GOAL"].load() == Goal("N3", exam, ["N5"])
    text = visible_text(client.get("/plan"))
    assert "Zapisano cel" in text
    assert "Mój cel: JLPT N3" in text and f"egzamin {format_date_pl(exam)}" in text
    assert "Zrób dziś" in text and "Jutro" in text
    page = client.get("/plan").get_data(as_text=True)
    chips = page[page.index("Mój cel: JLPT N3"):page.index("Kanji do N3")]
    assert re.search(r'title="zaliczone">\s*&#10003; N5\s*</span>', chips.replace("✓", "&#10003;"))
    assert re.search(r'title="Twój cel">\s*N3\s*</span>', chips)
    assert "zaliczone<" not in chips and " cel<" not in chips  # same plakietki, bez słów
    assert "Twoje tempo: za mało danych - pokaże się po ukończeniu poziomu 8." in text
    assert "Więcej: gramatyka wg znanych kanji" in text and "Anuluj" in text
    assert not re.search(r"WaniKani: \d+ recenzj", text)  # bez pomiaru nie zgadujemy


def test_kanji_coverage_stays_visible_with_goal(app, client, set_progress):
    set_progress({"日": "known"})
    app.config["GOAL"].save(Goal("N3", None, []))
    page = client.get("/plan").get_data(as_text=True)
    collapsed = page[page.index("Więcej: gramatyka wg znanych kanji"):]
    assert "Kanji JLPT, które znasz" in page and "Kanji JLPT, które znasz" not in collapsed
    assert "Gramatyka na teraz" in collapsed


def test_kanji_counts_include_lower_levels(app, client, set_progress):
    """Listy JLPT mają tylko nowe kanji poziomu (N3: 367); na egzamin N3 potrzeba też N5 i N4 (razem 612)."""
    set_progress({"日": "known"})  # kanji z N5
    kanji = app.config["KANJI"]
    upto_n3 = sum(len(kanji.list_for_level(lv)) for lv in ("N5", "N4", "N3"))
    app.config["GOAL"].save(Goal("N3", None, []))
    text = visible_text(client.get("/plan"))
    assert f"Kanji do N3 (z N5 i N4) znasz 1 z {upto_n3} (0%)" in text
    coverage = text[text.index("Kanji JLPT, które znasz"):]
    n3 = coverage[coverage.index(" N3 "):coverage.index(" N2 ")]
    assert f"znasz 1 z {upto_n3}" in n3  # razem z niższymi - tyle na egzaminie
    assert f"nowe kanji N3: znasz 0 z {len(kanji.list_for_level('N3'))}" in n3
    assert "dochodzi" not in coverage
    assert "razem z niższymi:" not in coverage


def test_kanji_section_without_now_badge_marks_goal(app, client, set_progress):
    """Bez "na teraz" w sekcji kanji; poziom celu oznaczony jak w karcie celu."""
    set_progress({"日": "known"})
    app.config["GOAL"].save(Goal("N3", None, []))
    text = visible_text(client.get("/plan"))
    section = text[text.index("Kanji JLPT, które znasz"):text.index("Więcej: gramatyka")]
    assert "na teraz" not in section and " cel " not in section
    page = client.get("/plan").get_data(as_text=True)
    assert re.search(r'<span class="font-bold text-sakura-600"[^>]*>\s*N3\s*</span>', page)  # cel na różowo


def test_goal_card_highlights_wanikani_level_and_keeps_change_goal_at_bottom(app, client, set_progress):
    set_progress({"日": "known"})
    app.config["GOAL"].save(Goal("N3", exam_dates(date.today() + timedelta(days=8), 1)[0], []))
    page = client.get("/plan").get_data(as_text=True)
    level = app.config["WK_PROGRESS"].public_state()["user_level"]
    assert re.search(rf'jesteś na poziomie\s*<span class="[^"]*bg-sky-100[^"]*">{level}</span>\s*WaniKani', page)
    card = page[page.index('id="cel-i-dzis"'):page.index('id="dzis"')]
    assert "flex flex-col" in card and 'id="zmien-cel" class="mt-auto' in card


def test_goal_and_today_sit_side_by_side(app, client):
    app.config["GOAL"].save(Goal("N3", exam_dates(date.today() + timedelta(days=8), 1)[0], []))
    page = client.get("/plan").get_data(as_text=True)
    grid = page[page.index('id="cel-i-dzis"'):]
    assert "lg:grid-cols-2" in grid[:200] and grid.index("Mój cel: JLPT N3") < grid.index('id="dzis"')
    assert grid.index('id="dzis"') < grid.index("Jutro")


def test_save_goal_drops_target_from_done(app, client):
    client.post("/plan/cel", data={"target": "N3", "done": ["N5", "N3"], "exam_date": ""})
    assert app.config["GOAL"].load() == Goal("N3", None, ["N5"])


def test_day_plan_learn_button_keeps_point_in_today(app, client):
    exam = exam_dates(date.today() + timedelta(days=8), 1)[0]
    app.config["GOAL"].save(Goal("N4", exam, ["N5"]))
    page = client.get("/plan").get_data(as_text=True)
    first = app.config["GRAMMAR"].by_level("N5")[0]  # zaliczone N5 też w planie - od niego start
    assert 'action="/powtorki/dodaj"' in page and f'value="{first.id}"' in page
    r = client.post("/powtorki/dodaj", data={"level": "N5", "point_id": first.id, "next": "/plan#dzis"})
    assert r.headers["Location"] == "/plan#dzis"
    today_card = visible_text(client.get("/plan")).split("Zrób dziś")[1].split("Jutro")[0]
    assert first.label in today_card and "w powtórkach" in today_card


def test_day_plan_shows_wanikani_from_last_measurement(app, client):
    app.config["SNAPSHOTS"].store.insert_snapshot({
        "taken_at": datetime.now(timezone.utc).isoformat(), "level": 8,
        "reviews_available": 36, "lessons_available": 20, "apprentice_count": 126})
    app.config["GOAL"].save(Goal("N3", exam_dates(date.today() + timedelta(days=1), 1)[0], []))
    text = visible_text(client.get("/plan"))
    assert "WaniKani: ok. 36 recenzji" in text and "nowe lekcje: do 5 z 20 dostępnych" in text


def test_day_plan_says_how_many_wanikani_reviews_today_before_new_measurement(app, client, set_progress):
    """Pomiar bez kolejki (sprzed rozpisania WK): dziś Twoja średnia, nie wszystkie 436 naraz."""
    set_progress({"私": "known"})
    today = date.today()
    app.config["SNAPSHOTS"].store.insert_snapshot({
        "taken_at": datetime.now(timezone.utc).isoformat(), "level": 8,
        "reviews_available": 436, "lessons_available": 20, "apprentice_count": 126,
        "raw": {"reviews_by_day": {"since": (today - timedelta(days=13)).isoformat(),
                                   "days": {(today - timedelta(days=1)).isoformat(): 102}}}})
    app.config["GOAL"].save(Goal("N3", exam_dates(today + timedelta(days=8), 1)[0], []))
    today_card = visible_text(client.get("/plan")).split("Zrób dziś")[1].split("Jutro")[0]
    assert "WaniKani: ok. 102 recenzje z 436 zaległych" in today_card
    assert "bez nowych lekcji - najpierw zaległe" in today_card and "do 5" not in today_card
    assert "Twoja średnia: 102 recenzje" in today_card and "po nowym pomiarze" in today_card
    home = visible_text(client.get("/"))
    assert "WaniKani ok. 102 recenzje" in home and "436" not in home


def test_full_coverage_milestone_is_only_information(app, client):
    """100% kanji to informacja - bez potrzebnego tempa i bez ostrzeżenia "nie da się"."""
    progress = app.config["WK_PROGRESS"]
    chars = app.config["KANJI"].list_for_level("N3")
    progress._kanji = {ch: wk_progress.KanjiProgress(ch, 60 if i == 0 else 1, "locked", None)
                       for i, ch in enumerate(chars)}
    progress._user_level = 8
    progress._updated_at = datetime.now(timezone.utc)
    app.config["GOAL"].save(Goal("N3", exam_dates(date.today() + timedelta(days=1), 1)[0], []))
    text = visible_text(client.get("/plan"))
    assert "100% kanji poziom 60" in text and "Szybciej, niż się da" not in text
    assert "ostatnie to zwykle kilka rzadkich znaków" in text


def seed_wanikani_measurement(app, overdue: int, yesterday_reviews: int, today_reviews: int = 0,
                              today_lessons: int = 0):
    today = date.today()
    since = (today - timedelta(days=13)).isoformat()
    reviews = {(today - timedelta(days=1)).isoformat(): yesterday_reviews}
    if today_reviews:
        reviews[today.isoformat()] = today_reviews
    app.config["SNAPSHOTS"].store.insert_snapshot({
        "taken_at": datetime.now(timezone.utc).isoformat(), "level": 8,
        "reviews_available": overdue, "lessons_available": 20, "apprentice_count": 126,
        "raw": {"wk_queue": {"overdue": {"5": overdue}, "upcoming": {}}, "level_items_total": 140,
                "reviews_by_day": {"since": since, "days": reviews},
                "lessons_by_day": {"since": since, "days": {today.isoformat(): today_lessons}}}})


def test_day_plan_checks_off_wanikani_done_today(app, client, set_progress):
    """Jak przy gramatyce: z pomiaru widać, ile z planu WaniKani na dziś już zrobione."""
    set_progress({"私": "known"})
    seed_wanikani_measurement(app, overdue=120, yesterday_reviews=50, today_reviews=20)
    app.config["GOAL"].save(Goal("N3", exam_dates(date.today() + timedelta(days=8), 1)[0], []))
    page = client.get("/plan").get_data(as_text=True)
    today_card = visible_text(client.get("/plan")).split("Zrób dziś")[1].split("Powtórki gramatyki")[0]
    assert "Zrobione dziś: 20 z ok. 50 recenzji" in today_card and "na dziś zrobione" not in today_card
    assert "WaniKani →" in today_card and "Sprawdź teraz" in today_card
    assert 'action="/postep/zmierz"' in page
    assert "WaniKani 20 z ok. 50 recenzji" in visible_text(client.get("/"))

    seed_wanikani_measurement(app, overdue=100, yesterday_reviews=50, today_reviews=50)  # nowszy pomiar
    today_card = visible_text(client.get("/plan")).split("Zrób dziś")[1].split("Powtórki gramatyki")[0]
    assert "WaniKani: 50 recenzji" in today_card and "na dziś zrobione" in today_card
    assert "WaniKani na dziś zrobione ✓" in visible_text(client.get("/"))


def test_day_done_only_when_wanikani_and_grammar_are_done(app, client, set_progress):
    """Każda część z ✓ osobno, a "Na dziś zrobione - świetnie!" - dopiero gdy zrobione wszystko."""
    set_progress({"私": "known"})
    seed_wanikani_measurement(app, overdue=0, yesterday_reviews=50, today_reviews=30, today_lessons=20)
    app.config["GOAL"].save(Goal("N4", exam_dates(date.today() + timedelta(days=300), 1)[0], ["N5"]))
    home = visible_text(client.get("/"))
    assert "WaniKani na dziś zrobione ✓" in home and "powtórki gramatyki zrobione ✓" in home
    assert "1 nowy punkt gramatyki" in home and "Na dziś zrobione" not in home

    first = app.config["GRAMMAR"].by_level("N4")[0]
    client.post("/powtorki/dodaj", data={"level": "N4", "point_id": first.id, "next": "/plan#dzis"})
    home = visible_text(client.get("/"))
    assert "gramatyka: 1 powtórka" in home and "nowa gramatyka na dziś zrobiona ✓" in home
    today_card = visible_text(client.get("/plan")).split("Zrób dziś")[1].split("Jutro")[0]
    assert "Na dziś zrobione" not in today_card and "na dziś zrobiona" in today_card
    assert "Zacznij →" in today_card

    app.config["SRS"].record("N4", first.id, correct=True)
    home = visible_text(client.get("/"))
    assert "Na dziś zrobione - świetnie! ✓" in home and "WaniKani na dziś zrobione" not in home
    today_card = visible_text(client.get("/plan")).split("Zrób dziś")[1].split("Jutro")[0]
    assert "Na dziś zrobione - świetnie!" in today_card and "Zacznij →" not in today_card
    reviews_row = today_card.split("Powtórki gramatyki")[1].split("Nowa gramatyka")[0]
    assert "zrobione" in reviews_row


def test_day_plan_reloads_after_measurement(app, client):
    """"Sprawdź teraz" mierzy w tle - strona sama się odświeża, gdy pomiar się skończy."""
    seed_wanikani_measurement(app, overdue=120, yesterday_reviews=50)
    app.config["GOAL"].save(Goal("N3", exam_dates(date.today() + timedelta(days=8), 1)[0], []))
    app.config["SNAPSHOTS"]._running = True
    page = client.get("/plan").get_data(as_text=True)
    assert "Sprawdzam WaniKani" in page and "data-measuring-url" in page and "js/measuring.js" in page


def test_day_plan_spreads_wanikani_backlog_at_your_pace(app, client):
    seed_wanikani_measurement(app, overdue=120, yesterday_reviews=50)
    app.config["GOAL"].save(Goal("N3", exam_dates(date.today() + timedelta(days=8), 1)[0], []))
    text = visible_text(client.get("/plan"))
    today_card = text.split("Zrób dziś")[1].split("Jutro")[0]
    assert "WaniKani: ok. 50 recenzji z 120 zaległych" in today_card
    assert "bez nowych lekcji - najpierw zaległe" in today_card
    clear = date.today() + timedelta(days=2)
    assert f"Zaległe znikną ok. {clear.day}.{clear.month:02d}" in today_card and "Twoja średnia: 50 recenzji" in today_card
    assert "WaniKani: ok. 50 recenzji" in text.split("Jutro")[1]


def test_home_shows_plan_for_now(app, client, set_progress):
    set_progress({"私": "known"})
    assert "Gramatyka na teraz" in visible_text(client.get("/"))  # bez celu - jak dotąd
    seed_wanikani_measurement(app, overdue=120, yesterday_reviews=50)
    app.config["GOAL"].save(Goal("N4", exam_dates(date.today() + timedelta(days=8), 1)[0], ["N5"]))
    first = app.config["GRAMMAR"].by_level("N5")[0]
    page = client.get("/").get_data(as_text=True)
    text = visible_text(client.get("/"))
    assert "Plan na teraz" in text and "Gramatyka na teraz" not in text
    assert "Plan na teraz N4 · WaniKani ok. 50 recenzji" in text and "Dziś" not in text
    assert re.search(r"\d+ now(y punkt|e punkty) gramatyki", text)
    assert f"/jlpt/N5/grammar/{first.id}" in page and "Ucz się:" in text


def test_home_links_to_wanikani(client, set_progress):
    set_progress({"私": "known"})
    page = client.get("/").get_data(as_text=True)
    assert re.search(r'<a href="https://www\.wanikani\.com/dashboard"[^>]*target="_blank"[^>]*>\s*WaniKani\s*</a>', page)
    assert "↗" not in page and "&nearr;" not in page  # bez strzałki-emoji


def test_kanji_goal_says_pace_needed_before_exam_plainly(app, client):
    """Zamiast "potrzeba ok. 11,8 dni na poziom": ile poziomów, w ile dni, czyli poziom co ile dni."""
    progress = app.config["WK_PROGRESS"]
    chars = app.config["KANJI"].list_for_level("N3")
    progress._kanji = {ch: wk_progress.KanjiProgress(ch, 25, "locked", None) for ch in chars}
    progress._user_level = 8
    progress._updated_at = datetime.now(timezone.utc)
    exam = date.today() + timedelta(days=212)  # data nie musi być niedzielą - liczy się liczba dni
    app.config["GOAL"].save(Goal("N3", exam, []))
    text = visible_text(client.get("/plan"))
    assert "jesteś na poziomie 8 WaniKani" in text
    assert "Po ukończeniu poziomu WaniKani znasz:" in text
    assert "80% kanji · solidne minimum poziom 25 zostało 18 poziomów żeby zdążyć: 1 poziom co ok. 12 dni" in text
    assert "90% kanji · z zapasem poziom 25" in text  # 80, 90 i 100% od razu, bez rozwijania
    page = client.get("/plan").get_data(as_text=True)
    assert re.search(r'id="progi-kanji" class="[^"]*sm:grid-cols-3', page)  # kafelki obok siebie
    assert "dni na poziom" not in text and "Kanji i tempo - szczegóły" not in text
    assert "realnie" in text  # 1 poziom co ok. 12 dni


def test_save_goal_rejects_bad_input(app, client):
    for data in ({"target": "N9", "exam_date": ""},
                 {"target": "N3", "exam_date": "2020-01-01"},
                 {"target": "N3", "exam_date": "jutro"}):
        assert client.post("/plan/cel", data=data).headers["Location"] == "/plan"
    assert app.config["GOAL"].load() is None
    client.post("/plan/cel", data={"target": "N2", "exam_date": ""})  # bez daty też można
    assert app.config["GOAL"].load() == Goal("N2", None, [])


def test_plan_on_exam_day_and_after(app, client):
    app.config["GOAL"].save(Goal("N3", date.today(), []))
    assert "Egzamin dziś - powodzenia!" in visible_text(client.get("/plan"))
    app.config["GOAL"].save(Goal("N3", date.today() - timedelta(days=1), []))
    text = visible_text(client.get("/plan"))
    assert "za Tobą" in text and "Zrób dziś" not in text


def test_polish_plural():
    forms = [plural_pl(n, "punkt", "punkty", "punktów") for n in (1, 2, 5, 12, 22, 25)]
    assert forms == ["1 punkt", "2 punkty", "5 punktów", "12 punktów", "22 punkty", "25 punktów"]


def test_polish_days():
    """Od 10 dni w górę bez ułamka; ułamek dnia: "6,6 dnia"."""
    assert [days_pl(x) for x in (11.78, 7.0, 6.6, 1, 0.11)] == ["12 dni", "7 dni", "6,6 dnia", "1 dzień", "0,1 dnia"]


# --- translator ---

def test_translator_form_without_preview(client, set_progress):
    set_progress({}, user_level=7)
    body = client.get("/translator").data.decode()
    assert "Przetłumacz i zapisz" in body and "dry_run" not in body
    assert "Mój poziom (7)" in body and 'name="levels" required' in body


def test_translator_job_progress_and_live_rows(app, client, monkeypatch, tmp_path):
    account = FakeWaniKani(subjects=[kanji_subject(i, chr(0x4E00 + i)) for i in range(5)])
    monkeypatch.setattr(translator_runner, "build_pipeline",
                        lambda token, deepl, data_dir: TranslationPipeline(account, deepl, JsonCache(tmp_path / "a.json")))
    cfg = app.config["CFG"]
    object.__setattr__(cfg, "wanikani_token", "x")
    object.__setattr__(cfg, "deepl_key", "x")
    app.config["TRANSLATOR"]._deepl = FakeDeepL()

    response = client.post("/translator", data={"levels": "1", "types": ["kanji"], "synonyms": "on",
                                                "meaning_note": "on", "reading_note": "on"})
    job_url = response.headers["Location"]
    job = app.config["TRANSLATOR"].get(job_url.rsplit("/", 1)[1])
    while job.status in ("pending", "running"):
        time.sleep(0.02)
    assert job.dry_run is False and job.stats["created"] == 5
    page = client.get(job_url).data.decode()
    assert 'id="bar"' in page and 'id="rows"' in page
    api = f"/api/translator/jobs/{job.id}"
    assert len(client.get(f"{api}?since=0").get_json()["items"]) == 5
    tail = client.get(f"{api}?since=3").get_json()
    assert len(tail["items"]) == 2 and tail["items"][0]["synonyms"] == ["PL:meaning-3"]


def test_translator_without_keys_shows_error_in_polish(app):
    job = app.config["TRANSLATOR"].submit(
        levels=[1], types=("kanji",), update_synonyms=True, update_meaning_note=True,
        update_reading_note=True, dry_run=False, force=False, limit=None)
    while job.status in ("pending", "running"):
        time.sleep(0.02)
    assert job.status == "error" and "Brakuje" in job.error


@pytest.mark.parametrize("stage, tier", [
    (None, "locked"), (0, "lesson"), (1, "apprentice"), (4, "apprentice"), (5, "guru"),
    (6, "guru"), (7, "master"), (8, "enlightened"), (9, "burned"),
])
def test_srs_tiers_follow_wanikani_stages(stage, tier):
    from japanese_app.wk_progress import KanjiProgress
    from japanese_app.wk_progress import _status_for_stage
    status = "locked" if stage is None else _status_for_stage(stage)
    assert KanjiProgress("日", 1, status, stage).tier == tier
    assert KanjiProgress("日", 1, "locked", 0).tier == "locked"  # zablokowane wygrywa z etapem


def test_summary_counts_every_tier_and_known(app, set_progress):
    from datetime import datetime, timezone

    from japanese_app.wk_progress import KanjiProgress

    progress = app.config["WK_PROGRESS"]
    progress._kanji = {ch: KanjiProgress(ch, 1, status, stage) for ch, status, stage in [
        ("日", "known", 9), ("月", "known", 7), ("火", "known", 5),
        ("水", "apprentice", 2), ("木", "lesson", 0), ("金", "locked", None)]}
    progress._updated_at = datetime.now(timezone.utc)
    summary = progress.summary(list("日月火水木金土"))
    assert summary["known"] == 3 and summary["total"] == 7
    assert {k: v for k, v in summary["counts"].items() if v} == {
        "burned": 1, "master": 1, "guru": 1, "apprentice": 1, "lesson": 1, "locked": 1, "not_in_wk": 1}


def put_point_first(data_dir, level: str, entry: dict) -> None:
    """Punkt na początku własnej listy poziomu - pierwszy w planie dnia."""
    path = data_dir / "grammar" / f"{level.lower()}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["points"].insert(0, entry)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def write_imported_point(data_dir, level: str, entry: dict) -> None:
    path = data_dir / "grammar" / "imported" / f"{level.lower()}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"level": level, "points": [entry]}, ensure_ascii=False), encoding="utf-8")


PASSIVE = {"id": "Verb[passive]", "title": "Verb［れる・られる］ (strona bierna)", "pattern": "Verb［れる・られる］",
           "meaning": "strona bierna", "examples": [], "source": "bunpro"}


def test_day_plan_shows_grammar_names_in_polish(app, client, data_dir):
    """Punkty z Bunpro mają w tytule angielskie terminy ("Verb") - plan pokazuje je po polsku."""
    put_point_first(data_dir, "N4", PASSIVE)
    app.config["GRAMMAR"].reload()
    app.config["GOAL"].save(Goal("N4", date.today() + timedelta(days=1), ["N5"]))  # wszystko na dziś
    today_card = visible_text(client.get("/plan")).split("Zrób dziś")[1].split("Jutro")[0]
    assert "Czasownik［れる・られる］ strona bierna" in today_card
    assert "Verb" not in today_card


def test_grammar_page_tab_title_in_polish(app, client, data_dir):
    write_imported_point(data_dir, "N4", PASSIVE)
    app.config["GRAMMAR"].reload()
    page = client.get("/jlpt/N4/grammar/Verb%5Bpassive%5D").get_data(as_text=True)
    title = page[page.index("<title>"):page.index("</title>")]
    assert "Czasownik［れる・られる］" in title and "Verb" not in title


def test_choose_confidence_by_clicking_milestone(app, client, set_progress):
    set_progress({"日": "known"})
    app.config["GOAL"].save(Goal("N3", exam_dates(date.today() + timedelta(days=8), 1)[0], ["N5"]))
    page = client.get("/plan").get_data(as_text=True)
    assert re.search(r'<button[^>]*name="confidence"[^>]*value="90"', page)
    text = visible_text(client.get("/plan"))
    assert "solidne minimum" in text and "z zapasem" in text
    assert "plan pod ten próg" in text and "(N5 i N4 w całości, N3 w 80%)" in text  # domyślnie 80%
    r = client.post("/plan/pewnosc", data={"confidence": "90"})
    assert r.status_code == 302 and r.headers["Location"] == "/plan#moj-cel"
    assert app.config["GOAL"].load().confidence == 90
    assert "(N5 i N4 w całości, N3 w 90%)" in visible_text(client.get("/plan"))
    client.post("/plan/pewnosc", data={"confidence": "55"})
    assert app.config["GOAL"].load().confidence == 90  # tylko 80 albo 90
    client.post("/plan/cel", data={"target": "N3", "done": ["N5"], "exam_date": ""})
    assert app.config["GOAL"].load().confidence == 90  # zmiana celu nie gubi wyboru


def test_choose_confidence_without_goal_does_nothing(app, client):
    r = client.post("/plan/pewnosc", data={"confidence": "90"})
    assert r.status_code == 302 and app.config["GOAL"].load() is None
