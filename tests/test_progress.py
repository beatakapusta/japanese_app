"""Postęp WaniKani: prognoza końca poziomu, snapshot, tempo, streak, baza SQLite."""
import sqlite3
from datetime import datetime, timedelta, timezone

from fakes import FakeWaniKani

from japanese_app.progress import ProgressStore, predict_level_completion, take_snapshot, velocity
from japanese_app.progress.analytics import time_to_guru_seconds

H = 3600
NOW = datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.isoformat().replace("+00:00", "Z")


def level_10_account() -> FakeWaniKani:
    """Poziom 10: 10 kanji - 5 zaliczonych, 3 w trakcie, 2 zablokowane; do tego 1 ukryte.

    Zablokowany kanji 8 ma klucz 100 (już Guru), kanji 9 - klucz 101 (Apprentice 2).
    """
    subjects = [
        {"id": i, "object": "kanji", "data": {"level": 10, "component_subject_ids": [100 if i < 9 else 101]}}
        for i in range(10)
    ]
    subjects.append({"id": 50, "object": "kanji", "data": {"level": 10, "hidden_at": iso(NOW)}})
    passed = {"srs_stage": 5, "unlocked_at": iso(NOW), "started_at": iso(NOW), "passed_at": iso(NOW)}
    assignments = [{"subject_id": i, "subject_type": "kanji", **passed} for i in range(5)]
    assignments += [
        {"subject_id": i, "subject_type": "kanji", "srs_stage": 3, "unlocked_at": iso(NOW),
         "started_at": iso(NOW), "passed_at": None, "available_at": iso(NOW + timedelta(hours=5))}
        for i in range(5, 8)
    ]
    assignments.append({"subject_id": 100, "subject_type": "radical", "srs_stage": 6, **{
        k: v for k, v in passed.items() if k != "srs_stage"}})
    assignments.append({"subject_id": 101, "subject_type": "radical", "srs_stage": 2,
                        "unlocked_at": iso(NOW), "started_at": iso(NOW), "passed_at": None,
                        "available_at": iso(NOW + timedelta(hours=1))})
    return FakeWaniKani(
        subjects=subjects,
        assignments=assignments,
        review_stats=[{"meaning_correct": 40, "meaning_incorrect": 10,
                       "reading_correct": 30, "reading_incorrect": 10}],
        user_level=10,
    )


def test_time_to_guru_counts_each_stage_once():
    assert time_to_guru_seconds(4, NOW + timedelta(hours=10), NOW) == 10 * H
    assert time_to_guru_seconds(1, NOW, NOW) == (8 + 23 + 47) * H
    assert time_to_guru_seconds(0, None, NOW) == (4 + 8 + 23 + 47) * H
    assert time_to_guru_seconds(0, None, NOW, accelerated=True) == (2 + 4 + 8 + 23) * H


def test_prediction_counts_locked_kanji_and_skips_hidden():
    pred = predict_level_completion(level_10_account(), user_level=10)
    assert pred.kanji_total == 10
    assert pred.blocked_by_locked == 2
    assert pred.kanji_needed == 4  # próg 9 z 10, zaliczone 5
    # 9. najszybszy: zablokowany kanji 8 (klucz już Guru) -> pełna ścieżka 82h
    assert pred.eta_seconds == 82 * H


def test_snapshot_counts_level_kanji_and_cumulative_totals():
    snap = take_snapshot(level_10_account())
    assert (snap.level_kanji_passed, snap.level_kanji_total) == (5, 10)
    assert snap.reviews_total == 40
    assert snap.lessons_total == 10
    assert abs(snap.accuracy - (0.8 + 0.75) / 2) < 1e-9


def test_snapshot_saves_wanikani_queue_and_level_items():
    """Kolejka do planu dnia: zaległe wg etapu, nadchodzące wg dnia (lokalnie) i etapu."""
    started = {"unlocked_at": iso(NOW), "started_at": iso(NOW), "passed_at": None}
    tomorrow = NOW.astimezone().replace(hour=12, minute=0, second=0, microsecond=0) + timedelta(days=1)
    assignments = [
        {"subject_id": 1, "srs_stage": 1, "available_at": iso(NOW - timedelta(days=3)), **started},
        {"subject_id": 2, "srs_stage": 1, "available_at": iso(NOW - timedelta(hours=1)), **started},
        {"subject_id": 3, "srs_stage": 4, "available_at": iso(tomorrow), **started},
        {"subject_id": 4, "srs_stage": 6, "available_at": iso(NOW + timedelta(days=40)), **started},  # poza 30 dniami
        {"subject_id": 5, "srs_stage": 9, "available_at": None, **started},  # spalone
        {"subject_id": 6, "srs_stage": 0, "available_at": None, "unlocked_at": iso(NOW),
         "started_at": None, "passed_at": None},  # lekcja
    ]
    subjects = [{"id": 1, "object": "kanji", "data": {"level": 3}},
                {"id": 2, "object": "radical", "data": {"level": 3}},
                {"id": 3, "object": "vocabulary", "data": {"level": 3}},
                {"id": 7, "object": "vocabulary", "data": {"level": 3, "hidden_at": iso(NOW)}}]
    snap = take_snapshot(FakeWaniKani(subjects=subjects, assignments=assignments, user_level=3))
    queue = snap.raw["wk_queue"]
    assert queue["overdue"] == {"1": 2}
    assert queue["upcoming"] == {tomorrow.date().isoformat(): {"4": 1}}
    assert snap.raw["level_items_total"] == 3 and snap.level_kanji_total == 1


def test_snapshot_counts_lessons_started_per_day():
    """Lekcje dzień po dniu (czas lokalny) - do sprawdzania, czy plan WaniKani na dziś zrobiony."""
    def started(i, when):
        return {"subject_id": i, "srs_stage": 1, "available_at": iso(NOW + timedelta(hours=4)),
                "unlocked_at": iso(when), "started_at": iso(when), "passed_at": None}
    assignments = [started(1, NOW), started(2, NOW), started(3, NOW - timedelta(days=2)),
                   started(4, NOW - timedelta(days=40))]  # poza oknem 14 dni
    snap = take_snapshot(FakeWaniKani(subjects=[], assignments=assignments, user_level=3))
    days = snap.raw["lessons_by_day"]["days"]
    today = NOW.astimezone().date()
    assert days[today.isoformat()] == 2
    assert days[(NOW - timedelta(days=2)).astimezone().date().isoformat()] == 1 and len(days) == 2


def make_old_database(path):
    """Baza w schemacie sprzed dodania liczników (reviews_total itd.)."""
    con = sqlite3.connect(path)
    con.execute(
        "CREATE TABLE snapshots (id INTEGER PRIMARY KEY AUTOINCREMENT, taken_at TEXT NOT NULL, "
        "level INTEGER NOT NULL, reviews_available INTEGER NOT NULL DEFAULT 0, "
        "lessons_available INTEGER NOT NULL DEFAULT 0, apprentice_count INTEGER NOT NULL DEFAULT 0, "
        "guru_count INTEGER NOT NULL DEFAULT 0, master_count INTEGER NOT NULL DEFAULT 0, "
        "enlightened_count INTEGER NOT NULL DEFAULT 0, burned_count INTEGER NOT NULL DEFAULT 0, "
        "level_kanji_total INTEGER NOT NULL DEFAULT 0, level_kanji_passed INTEGER NOT NULL DEFAULT 0, "
        "reviews_since_last INTEGER NOT NULL DEFAULT 0, accuracy_meaning REAL, accuracy_reading REAL, "
        "raw_json TEXT NOT NULL DEFAULT '{}')"
    )
    con.execute("INSERT INTO snapshots (taken_at, level) VALUES (?, 9)", (iso(NOW - timedelta(days=9)),))
    con.commit()
    con.close()


def test_store_migrates_old_database_and_computes_velocity(tmp_path):
    db = tmp_path / "progress.db"
    make_old_database(db)
    store = ProgressStore(db)
    base_snapshot = take_snapshot(level_10_account()).to_dict()
    # snapshot co 12h przez 6 dni; recenzje dopiero od 3. dnia
    totals = [0, 0, 0, 0, 10, 20, 30, 40, 55, 70, 80, 90, 100]
    start = NOW - timedelta(days=6)
    for k, total in enumerate(totals):
        store.insert_snapshot({**base_snapshot, "taken_at": iso(start + timedelta(hours=12 * k)),
                               "reviews_total": total, "lessons_total": total // 10,
                               "passed_total": total // 20})

    history = store.snapshots_since(iso(NOW - timedelta(days=30)))
    assert len(history) == len(totals) + 1  # stary rekord zachowany
    stats = velocity(history)
    assert abs(stats.avg_reviews_done_per_day - round(100 / 6, 2)) < 0.01
    assert stats.streak_days in (4, 5)  # zależy od tego, gdzie wypada północ w Twojej strefie

    without_reviews = [dict(h, reviews_total=0) for h in history]
    assert velocity(without_reviews).streak_days == 0
