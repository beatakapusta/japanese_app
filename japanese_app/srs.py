"""Powtórki gramatyki w odstępach (SRS) - zapis w SQLite (data/cache/, poza gitem).

Etapy jak w WaniKani: punkt dodany do powtórek jest do zrobienia od razu (etap 0),
każda dobra odpowiedź przesuwa go o etap dalej i wydłuża przerwę, zła cofa
o dwa etapy. Po ostatnim etapie punkt jest "zapamiętany" i nie wraca.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator

# Przerwa po dobrej odpowiedzi na danym etapie -> przejście na etap+1.
INTERVALS = {
    1: timedelta(hours=4),
    2: timedelta(hours=8),
    3: timedelta(days=1),
    4: timedelta(days=2),
    5: timedelta(weeks=1),
    6: timedelta(weeks=2),
    7: timedelta(days=30),
    8: timedelta(days=120),
}
DONE_STAGE = 9
WRONG_PENALTY = 2

# Grupy etapów (jak w WaniKani) - do etykiet i statystyk.
STAGE_GROUPS = (
    ("new", "Nowe", range(0, 1)),
    ("learning", "Uczysz się", range(1, 5)),
    ("solid", "Utrwalone", range(5, 7)),
    ("mastered", "Opanowane", range(7, DONE_STAGE)),
    ("done", "Zapamiętane", range(DONE_STAGE, DONE_STAGE + 1)),
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS grammar_srs (
    level TEXT NOT NULL,
    point_id TEXT NOT NULL,
    stage INTEGER NOT NULL DEFAULT 0,
    next_review_at TEXT NOT NULL,
    added_at TEXT NOT NULL,
    correct INTEGER NOT NULL DEFAULT 0,
    incorrect INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (level, point_id)
);
CREATE INDEX IF NOT EXISTS idx_grammar_srs_next ON grammar_srs(next_review_at);
"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class SrsItem:
    level: str
    point_id: str
    stage: int
    next_review_at: datetime
    correct: int = 0
    incorrect: int = 0

    @property
    def done(self) -> bool:
        return self.stage >= DONE_STAGE

    def is_due(self, now: datetime | None = None) -> bool:
        return not self.done and self.next_review_at <= (now or _now())

    @property
    def group(self) -> tuple[str, str]:
        """(klucz, etykieta) grupy etapu, np. ("learning", "Uczysz się")."""
        for key, label, stages in STAGE_GROUPS:
            if self.stage in stages:
                return key, label
        return STAGE_GROUPS[-1][0], STAGE_GROUPS[-1][1]

    def next_review_text(self, now: datetime | None = None) -> str:
        if self.done:
            return "już nie wraca"
        delta = self.next_review_at - (now or _now())
        if delta <= timedelta(0):
            return "teraz"
        hours = delta.total_seconds() / 3600
        if hours < 1:
            return f"za {max(1, round(hours * 60))} min"
        if hours < 36:
            return f"za {round(hours)} h"
        return f"za {round(hours / 24)} dni"


class GrammarSrs:
    def __init__(self, db_path: Path):
        self._path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self._path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    @staticmethod
    def _item(row: sqlite3.Row) -> SrsItem:
        return SrsItem(
            level=row["level"],
            point_id=row["point_id"],
            stage=row["stage"],
            next_review_at=datetime.fromisoformat(row["next_review_at"]),
            correct=row["correct"],
            incorrect=row["incorrect"],
        )

    def add(self, level: str, point_id: str) -> None:
        """Dodaje punkt do powtórek (pierwsza od razu). Już dodany zostaje bez zmian."""
        now = _now().isoformat()
        with self._conn() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO grammar_srs (level, point_id, stage, next_review_at, added_at) "
                "VALUES (?, ?, 0, ?, ?)",
                (level, point_id, now, now),
            )

    def remove(self, level: str, point_id: str) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM grammar_srs WHERE level = ? AND point_id = ?", (level, point_id))

    def get(self, level: str, point_id: str) -> SrsItem | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM grammar_srs WHERE level = ? AND point_id = ?", (level, point_id)
            ).fetchone()
        return self._item(row) if row else None

    def all_items(self) -> list[SrsItem]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM grammar_srs ORDER BY next_review_at").fetchall()
        return [self._item(r) for r in rows]

    def due(self, now: datetime | None = None) -> list[SrsItem]:
        """Punkty do powtórki teraz - najdawniej zaległe pierwsze."""
        now = now or _now()
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM grammar_srs WHERE stage < ? AND next_review_at <= ? ORDER BY next_review_at",
                (DONE_STAGE, now.isoformat()),
            ).fetchall()
        return [self._item(r) for r in rows]

    def record(self, level: str, point_id: str, correct: bool, now: datetime | None = None) -> SrsItem:
        """Zapisuje odpowiedź i ustala następny termin."""
        item = self.get(level, point_id)
        if item is None:
            raise KeyError(f"{level}/{point_id} nie jest w powtórkach")
        now = now or _now()
        if correct:
            stage = min(DONE_STAGE, item.stage + 1)
            next_at = now + INTERVALS[stage] if stage < DONE_STAGE else now
        else:
            stage = max(1, item.stage - WRONG_PENALTY)
            next_at = now + INTERVALS[stage]
        with self._conn() as conn:
            conn.execute(
                "UPDATE grammar_srs SET stage = ?, next_review_at = ?, correct = correct + ?, "
                "incorrect = incorrect + ? WHERE level = ? AND point_id = ?",
                (stage, next_at.isoformat(), int(correct), int(not correct), level, point_id),
            )
        return self.get(level, point_id)

    def added_since(self, since: datetime) -> set[tuple[str, str]]:
        """(poziom, id) punktów dodanych do powtórek od `since` - "Zrób dziś" w Moim planie."""
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT level, point_id FROM grammar_srs WHERE added_at >= ?", (since.astimezone(timezone.utc).isoformat(),)
            ).fetchall()
        return {(r["level"], r["point_id"]) for r in rows}

    def learned_ids(self) -> set[tuple[str, str]]:
        """(poziom, id) wszystkich punktów w powtórkach - plan ich już nie poleca."""
        with self._conn() as conn:
            rows = conn.execute("SELECT level, point_id FROM grammar_srs").fetchall()
        return {(r["level"], r["point_id"]) for r in rows}

    def summary(self, now: datetime | None = None) -> dict:
        items = self.all_items()
        now = now or _now()
        groups = {key: 0 for key, _, _ in STAGE_GROUPS}
        for item in items:
            groups[item.group[0]] += 1
        upcoming = [i for i in items if not i.done and not i.is_due(now)]
        return {
            "total": len(items),
            "due": sum(1 for i in items if i.is_due(now)),
            "groups": groups,
            "next": min(upcoming, key=lambda i: i.next_review_at) if upcoming else None,
        }
