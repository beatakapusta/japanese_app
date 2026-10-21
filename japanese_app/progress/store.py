"""Trwałe przechowywanie snapshotów postępu w SQLite."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator


SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    taken_at TEXT NOT NULL,
    level INTEGER NOT NULL,
    reviews_available INTEGER NOT NULL DEFAULT 0,
    lessons_available INTEGER NOT NULL DEFAULT 0,
    apprentice_count INTEGER NOT NULL DEFAULT 0,
    guru_count INTEGER NOT NULL DEFAULT 0,
    master_count INTEGER NOT NULL DEFAULT 0,
    enlightened_count INTEGER NOT NULL DEFAULT 0,
    burned_count INTEGER NOT NULL DEFAULT 0,
    level_kanji_total INTEGER NOT NULL DEFAULT 0,
    level_kanji_passed INTEGER NOT NULL DEFAULT 0,
    reviews_since_last INTEGER NOT NULL DEFAULT 0,
    accuracy_meaning REAL,
    accuracy_reading REAL,
    raw_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_snapshots_taken_at ON snapshots(taken_at);

CREATE TABLE IF NOT EXISTS levels_history (
    level INTEGER PRIMARY KEY,
    started_at TEXT,
    passed_at TEXT,
    duration_days REAL
);
"""

# Kolumny dodane później - dokładane przez ALTER TABLE do istniejących baz.
# Liczniki narastające z WaniKani, z ich różnic liczymy tempo nauki:
#   reviews_total - suma poprawnych odpowiedzi "znaczenie" (= ukończone recenzje),
#   lessons_total - elementy z rozpoczętą nauką (started_at),
#   passed_total  - elementy, które choć raz doszły do Guru (passed_at).
ADDED_COLUMNS = {
    "reviews_total": "INTEGER",
    "lessons_total": "INTEGER",
    "passed_total": "INTEGER",
}


class ProgressStore:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as conn:
            conn.executescript(SCHEMA)
            existing = {row["name"] for row in conn.execute("PRAGMA table_info(snapshots)")}
            for column, sql_type in ADDED_COLUMNS.items():
                if column not in existing:
                    conn.execute(f"ALTER TABLE snapshots ADD COLUMN {column} {sql_type}")

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def insert_snapshot(self, snap: dict) -> int:
        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO snapshots (
                    taken_at, level,
                    reviews_available, lessons_available,
                    apprentice_count, guru_count, master_count,
                    enlightened_count, burned_count,
                    level_kanji_total, level_kanji_passed,
                    reviews_total, lessons_total, passed_total,
                    accuracy_meaning, accuracy_reading,
                    raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snap["taken_at"],
                    snap["level"],
                    snap.get("reviews_available", 0),
                    snap.get("lessons_available", 0),
                    snap.get("apprentice_count", 0),
                    snap.get("guru_count", 0),
                    snap.get("master_count", 0),
                    snap.get("enlightened_count", 0),
                    snap.get("burned_count", 0),
                    snap.get("level_kanji_total", 0),
                    snap.get("level_kanji_passed", 0),
                    snap.get("reviews_total"),
                    snap.get("lessons_total"),
                    snap.get("passed_total"),
                    snap.get("accuracy_meaning"),
                    snap.get("accuracy_reading"),
                    json.dumps(snap.get("raw", {}), ensure_ascii=False),
                ),
            )
            return int(cur.lastrowid)

    def latest_snapshot(self) -> dict | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM snapshots ORDER BY taken_at DESC LIMIT 1"
            ).fetchone()
            return dict(row) if row else None

    def snapshots_since(self, since_iso: str, limit: int = 1000) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM snapshots WHERE taken_at >= ? ORDER BY taken_at ASC LIMIT ?",
                (since_iso, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def upsert_level_record(
        self,
        level: int,
        started_at: str | None,
        passed_at: str | None,
    ) -> None:
        duration: float | None = None
        if started_at and passed_at:
            try:
                duration = (parse_iso(passed_at) - parse_iso(started_at)).total_seconds() / 86400
            except ValueError:
                duration = None
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO levels_history (level, started_at, passed_at, duration_days)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(level) DO UPDATE SET
                    started_at = excluded.started_at,
                    passed_at = excluded.passed_at,
                    duration_days = excluded.duration_days
                """,
                (level, started_at, passed_at, duration),
            )

    def levels_history(self) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM levels_history ORDER BY level ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def avg_level_duration_days(self, last_n: int = 5) -> float | None:
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT duration_days FROM levels_history
                WHERE duration_days IS NOT NULL
                ORDER BY level DESC LIMIT ?
                """,
                (last_n,),
            ).fetchall()
        vals = [float(r["duration_days"]) for r in rows if r["duration_days"]]
        if not vals:
            return None
        return sum(vals) / len(vals)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_iso(value: str) -> datetime:
    """Data ISO z WaniKani/SQLite (także z sufiksem 'Z') -> datetime ze strefą."""
    return datetime.fromisoformat(value.replace("Z", "+00:00"))
