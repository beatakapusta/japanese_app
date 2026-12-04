"""Panel postępu: pomiary w tle, dane do wykresów i strona /postep."""
import json
from datetime import datetime, timedelta, timezone

from test_progress import level_10_account

from japanese_app.progress import ProgressStore
from japanese_app.progress.collector import SnapshotCollector
from japanese_app.progress.dashboard import build_dashboard
from japanese_app.srs import GrammarSrs
from japanese_app.translator import WaniKaniClient
from japanese_app.web.app import number_pl

NOW = datetime.now(timezone.utc)


def local_noon(days_ago: int, hour: int = 12) -> str:
    """Godzina `hour` czasu lokalnego `days_ago` dni temu - jako ISO w UTC (jak w bazie)."""
    local = datetime.now().astimezone().replace(hour=hour, minute=0, second=0, microsecond=0)
    return (local - timedelta(days=days_ago)).astimezone(timezone.utc).isoformat()


def snap(taken_at: str, reviews_total: int, **extra) -> dict:
    return {
        "taken_at": taken_at, "level": 2, "reviews_available": 12, "lessons_available": 5,
        "apprentice_count": 40, "guru_count": 30, "master_count": 3, "burned_count": 1,
        "reviews_total": reviews_total, "lessons_total": 80, "passed_total": 34,
        "accuracy_meaning": 0.9, "accuracy_reading": 0.8, **extra,
    }


def seeded_store(path) -> ProgressStore:
    """Pomiary: 10 dni temu, 3 dni temu, 2 dni temu (dwa - liczy się późniejszy) i dziś.

    Wczoraj pomiaru nie było - dzisiejszy przyrost recenzji obejmuje dwa dni.
    """
    store = ProgressStore(path)
    store.insert_snapshot(snap(local_noon(10), 50))
    store.insert_snapshot(snap(local_noon(3), 100))
    store.insert_snapshot(snap(local_noon(2, hour=8), 110))
    store.insert_snapshot(snap(local_noon(2), 130, guru_count=31))
    store.insert_snapshot(snap(local_noon(0), 200, raw={"prediction": {
        "eta_at": (NOW + timedelta(days=5)).isoformat(), "eta_days": 5, "confidence": "high",
        "kanji_total": 30, "kanji_passed": 24, "kanji_needed": 3,
    }}))
    store.upsert_level_record(1, (NOW - timedelta(days=20)).isoformat(), (NOW - timedelta(days=12)).isoformat())
    store.upsert_level_record(2, (NOW - timedelta(days=12)).isoformat(), None)
    return store


# --- dane panelu ---


def test_dashboard_without_snapshots_has_only_grammar(tmp_path):
    d = build_dashboard(ProgressStore(tmp_path / "p.db"), GrammarSrs(tmp_path / "s.db"))
    assert d["latest"] is None
    assert d["grammar"]["summary"]["total"] == 0


def test_dashboard_kpis(tmp_path):
    d = build_dashboard(seeded_store(tmp_path / "p.db"), GrammarSrs(tmp_path / "s.db"), now=NOW)
    assert d["level"] == 2
    assert d["days_on_level"] == 12
    assert d["prediction"]["eta_text"] == "ok. 5 dni"
    assert d["prediction"]["kanji_needed"] == 3
    assert d["prediction"]["confidence"] == "wysoka"
    assert d["accuracy"] == {"total": 85, "meaning": 90, "reading": 80}
    assert d["velocity"].streak_days == 1  # wczoraj bez pomiaru - seria liczy się od dziś


def test_dashboard_srs_chart_uses_last_snapshot_of_each_day_in_range(tmp_path):
    d = build_dashboard(seeded_store(tmp_path / "p.db"), GrammarSrs(tmp_path / "s.db"), range_days=7, now=NOW)
    chart = d["srs_chart"]
    # pomiar sprzed 10 dni poza zakresem 7 dni; wczoraj bez pomiaru - pusta kolumna
    assert len(chart["labels"]) == 4
    guru = next(s for s in chart["series"] if s["label"] == "Guru")
    assert guru["values"] == [30, 31, None, 30]


def test_dashboard_reviews_per_day_marks_gaps(tmp_path):
    d = build_dashboard(seeded_store(tmp_path / "p.db"), GrammarSrs(tmp_path / "s.db"), range_days=7, now=NOW)
    chart = d["reviews_chart"]
    # 3 dni temu: przyrost od pomiaru sprzed 10 dni (też z adnotacją), potem 30, dziś 70 za dwa dni
    assert chart["values"] == [50, 30, None, 70]
    assert chart["notes"][1] == ""
    assert chart["notes"][2] == "brak pomiaru"
    assert chart["notes"][3].startswith("łącznie od ")
    assert chart["notes"][0].startswith("łącznie od ")


def test_dashboard_levels_chart_marks_current_level(tmp_path):
    d = build_dashboard(seeded_store(tmp_path / "p.db"), GrammarSrs(tmp_path / "s.db"), now=NOW)
    chart = d["levels_chart"]
    assert chart["labels"] == ["1", "2"]
    assert chart["values"] == [8.0, 12.0]
    assert chart["current"] == [False, True]


def test_dashboard_unknown_range_falls_back_to_default(tmp_path):
    d = build_dashboard(ProgressStore(tmp_path / "p.db"), GrammarSrs(tmp_path / "s.db"), range_days=999)
    assert d["range_days"] == 30


# --- pomiary w tle ---


def test_collector_saves_snapshot_prediction_and_level_history(tmp_path):
    account = level_10_account()
    account.level_progressions = [
        {"level": 9, "started_at": (NOW - timedelta(days=17)).isoformat(),
         "passed_at": (NOW - timedelta(days=7)).isoformat()},
        {"level": 10, "unlocked_at": (NOW - timedelta(days=7)).isoformat(), "started_at": None, "passed_at": None},
    ]
    store = ProgressStore(tmp_path / "p.db")
    collector = SnapshotCollector("token", store, client_factory=lambda: account)
    collector._collect()

    latest = store.latest_snapshot()
    assert latest["level"] == 10
    assert json.loads(latest["raw_json"])["prediction"]["kanji_needed"] == 4
    history = {row["level"]: row for row in store.levels_history()}
    assert round(history[9]["duration_days"]) == 10
    assert history[10]["started_at"] and history[10]["passed_at"] is None
    assert collector.error == "" and not collector.running


def test_collector_waits_after_error(tmp_path):
    def broken():
        raise RuntimeError("401 zły token")

    collector = SnapshotCollector("token", ProgressStore(tmp_path / "p.db"), client_factory=broken)
    collector._collect()
    assert "zły token" in collector.error
    assert collector.collect_if_due() is False  # nie ponawia od razu


def test_collector_skips_when_recent_snapshot_exists(tmp_path, monkeypatch):
    store = ProgressStore(tmp_path / "p.db")
    collector = SnapshotCollector("token", store)
    started = []
    monkeypatch.setattr(collector, "collect_async", lambda: started.append(1) or True)

    assert collector.collect_if_due() is True  # pusta baza - mierzymy
    store.insert_snapshot(snap(NOW.isoformat(), 10))
    collector._quiet_until = None
    assert collector.collect_if_due() is False  # świeży pomiar (np. od bota)
    assert started == [1]


def test_collector_without_token_does_nothing(tmp_path):
    collector = SnapshotCollector("", ProgressStore(tmp_path / "p.db"))
    assert collector.collect_if_due() is False
    assert collector.collect_async() is False
    assert collector.start_ticker() is False


def test_wanikani_clients_share_one_rate_limiter():
    assert WaniKaniClient("a")._throttle is WaniKaniClient("b")._throttle


def test_number_pl():
    assert number_pl(34.29) == "34,3"
    assert number_pl(12.0) == "12"
    assert number_pl(10) == "10"


# --- strona ---


def test_progress_page_empty_state(client):
    html = client.get("/postep").get_data(as_text=True)
    assert "Nie ma jeszcze żadnego pomiaru" in html
    assert "WANIKANI_API_TOKEN" in html
    assert "Powtórki gramatyki" in html


def test_progress_page_with_data(app, client):
    app.config["SNAPSHOTS"].store = seeded_store(app.config["SNAPSHOTS"].store.db_path)
    html = client.get("/postep?zakres=7").get_data(as_text=True)
    assert 'data-kind="stacked"' in html
    assert "Recenzje dziennie" in html and "Dni na poziom" in html
    assert "ok. 5 dni" in html
    assert "12 dni na tym poziomie" in html
    assert "Pokaż jako tabelę" in html
    assert 'aria-current="true"' in html and "7 dni" in html


def test_progress_collect_without_token_shows_error(client):
    resp = client.post("/postep/zmierz", data={"next": "/postep"}, follow_redirects=True)
    assert "Brakuje WANIKANI_API_TOKEN" in resp.get_data(as_text=True)


def test_progress_status_api(client):
    assert client.get("/api/postep/status").get_json() == {"running": False, "error": ""}


def test_nav_links_to_progress(client):
    assert 'href="/postep"' in client.get("/").get_data(as_text=True)


def test_reviews_per_day_from_snapshot_fill_days_without_measurement(tmp_path):
    """Aplikacja wyłączona wczoraj i przedwczoraj - dzisiejszy pomiar zna recenzje dzień po dniu."""
    today = datetime.now().astimezone().date()
    day = lambda n: (today - timedelta(days=n)).isoformat()
    store = ProgressStore(tmp_path / "p.db")
    store.insert_snapshot(snap(local_noon(5), 100))
    store.insert_snapshot(snap(local_noon(3), 160))
    store.insert_snapshot(snap(local_noon(0), 300, raw={"reviews_by_day": {
        "since": day(13), "days": {day(3): 20, day(2): 40, day(1): 35, day(0): 25}}}))
    d = build_dashboard(store, GrammarSrs(tmp_path / "s.db"), range_days=7, now=NOW)
    chart = d["reviews_chart"]
    # 5 i 4 dni temu bez danych (poza osią); 3 i 2 dni temu - dolna granica z dzisiejszego pomiaru
    # (zamiast "łącznie od"), wczoraj dokładnie (pomiar następnego dnia), dziś - do godziny pomiaru
    assert chart["values"] == [20, 40, 35, 25]
    assert chart["notes"][0].startswith("co najmniej") and chart["notes"][1].startswith("co najmniej")
    assert chart["notes"][2] == "" and chart["notes"][3].startswith("do ")
    assert d["velocity"].streak_days == 4


def test_snapshot_records_reviews_by_day(tmp_path):
    from japanese_app.progress.snapshot import take_snapshot

    wk = level_10_account()
    now = datetime.now(timezone.utc)
    wk.review_stats = [
        {"meaning_correct": 3, "data_updated_at": now.isoformat()},
        {"meaning_correct": 1, "data_updated_at": now.isoformat()},
        {"meaning_correct": 5, "data_updated_at": (now - timedelta(days=40)).isoformat()},
    ]
    stats = take_snapshot(wk).raw["reviews_by_day"]
    assert stats["days"] == {datetime.now().astimezone().date().isoformat(): 2}


def test_progress_page_takes_fresh_snapshot_when_last_is_older_than_an_hour(tmp_path, monkeypatch):
    from japanese_app.progress.collector import FRESH_FOR

    store = ProgressStore(tmp_path / "p.db")
    collector = SnapshotCollector("token", store)
    started = []
    monkeypatch.setattr(collector, "collect_async", lambda: started.append(1) or True)
    store.insert_snapshot(snap((NOW - timedelta(minutes=20)).isoformat(), 10))
    assert collector.collect_if_due(FRESH_FOR) is False  # 20 minut - jeszcze świeży
    collector.store = ProgressStore(tmp_path / "q.db")
    collector.store.insert_snapshot(snap((NOW - timedelta(hours=2)).isoformat(), 10))
    assert collector.collect_if_due(FRESH_FOR) is True  # 2 godziny - mierzymy przy otwarciu strony
    assert collector.collect_if_due() is False  # zegar w tle (co 6 h) jeszcze czeka
    assert started == [1]


def test_daily_reviews_for_plan(tmp_path):
    """Recenzje dzień po dniu z ostatnich dni (bez dziś) - do tempa WaniKani w planie dnia."""
    from japanese_app.progress.dashboard import daily_reviews

    today = datetime.now().astimezone().date()
    store = ProgressStore(tmp_path / "p.db")
    days = {(today - timedelta(days=n)).isoformat(): count for n, count in ((0, 7), (1, 40), (3, 20), (5, 1))}
    store.insert_snapshot(snap(local_noon(0), 100, raw={"reviews_by_day": {
        "since": (today - timedelta(days=13)).isoformat(), "days": days}}))
    values = daily_reviews(store, datetime.now().astimezone(), days=30)
    assert sorted(v for v in values if v) == [1, 20, 40]  # dzisiejsze 7 się nie liczy
