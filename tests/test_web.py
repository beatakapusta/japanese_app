"""Strony aplikacji: render, polskie teksty, postęp WaniKani, plan, nawigacja, translator."""
import html
import re
import time
from pathlib import Path

import pytest
from fakes import FakeDeepL, FakeWaniKani, kanji_subject

import japanese_app.translator_runner as translator_runner
import japanese_app.wk_progress as wk_progress
from japanese_app.translator.cache import JsonCache
from japanese_app.translator.pipeline import TranslationPipeline
from japanese_app.web.app import plural_pl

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
    assert "Znasz" in body and re.search(r'title="WaniKani poz\. 1 · Guru 1"[^>]*\n?\s*class="[^"]*srs-guru', body)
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


def test_polish_plural():
    forms = [plural_pl(n, "punkt", "punkty", "punktów") for n in (1, 2, 5, 12, 22, 25)]
    assert forms == ["1 punkt", "2 punkty", "5 punktów", "12 punktów", "22 punkty", "25 punktów"]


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
