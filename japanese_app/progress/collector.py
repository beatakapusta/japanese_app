"""Snapshoty postępu WaniKani w tle - zbiera je aplikacja webowa (nie tylko bot).

Co `INTERVAL` (zegar w tle startowany w run.py, albo przycisk na stronie) zapisuje do progress.db: snapshot stanu (etapy SRS,
liczniki, skuteczność), prognozę końca poziomu oraz historię poziomów z WaniKani.
Gdy bot na Discordzie zrobił snapshot niedawno, kolejny pomijamy - wspólna baza,
bez dublowania. Panel postępu czyta tylko z bazy, nigdy nie czeka na API.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta, timezone

from ..translator import WaniKaniClient
from .analytics import predict_level_completion
from .snapshot import take_snapshot
from .store import ProgressStore, parse_iso

log = logging.getLogger(__name__)

INTERVAL = timedelta(hours=6)
# Otwarcie panelu postępu robi świeży pomiar, gdy ostatni jest starszy (dzisiejsze recenzje).
FRESH_FOR = timedelta(hours=1)
RETRY_AFTER_ERROR = timedelta(hours=1)
CHECK_EVERY = timedelta(minutes=15)


class SnapshotCollector:
    def __init__(self, token: str, store: ProgressStore, client_factory=None):
        self._token = token
        # testy podstawiają tu sztuczne konto WaniKani
        self._client_factory = client_factory or (lambda: WaniKaniClient(token))
        self.store = store
        self._lock = threading.Lock()
        self._running = False
        self.error = ""
        # Do kiedy nie trzeba nawet zaglądać do bazy - before_request woła nas przy
        # każdym żądaniu, więc termin trzymamy w pamięci.
        self._quiet_until: datetime | None = None

    @property
    def enabled(self) -> bool:
        return bool(self._token)

    @property
    def running(self) -> bool:
        return self._running

    def next_due(self) -> datetime | None:
        latest = self.store.latest_snapshot()
        return parse_iso(latest["taken_at"]) + INTERVAL if latest else None

    def collect_if_due(self, max_age: timedelta = INTERVAL) -> bool:
        """Startuje pomiar w tle, gdy od ostatniego minęło `max_age` (albo nie było żadnego)."""
        if not self.enabled or self._running:
            return False
        now = datetime.now(timezone.utc)
        if self._quiet_until and now < self._quiet_until:
            return False
        latest = self.store.latest_snapshot()
        due = parse_iso(latest["taken_at"]) + max_age if latest else None
        if due and now < due:
            if max_age == INTERVAL:  # krótszy termin (FRESH_FOR) nie wycisza zegara w tle
                self._quiet_until = due
            return False
        return self.collect_async()

    def start_ticker(self) -> bool:
        """Zegar w tle: co `CHECK_EVERY` sprawdza, czy pora na pomiar (póki działa serwer)."""
        if not self.enabled:
            return False

        def loop() -> None:
            while True:
                self.collect_if_due()
                time.sleep(CHECK_EVERY.total_seconds())

        threading.Thread(target=loop, daemon=True, name="wk-snapshot-ticker").start()
        return True

    def collect_async(self) -> bool:
        """Pomiar teraz, w tle. False, gdy brak tokenu albo pomiar już trwa."""
        if not self.enabled:
            return False
        with self._lock:
            if self._running:
                return False
            self._running = True
        threading.Thread(target=self._collect, daemon=True, name="wk-snapshot").start()
        return True

    def _collect(self) -> None:
        try:
            wk = self._client_factory()
            snap = take_snapshot(wk)
            pred = predict_level_completion(wk, user_level=snap.level, accuracy=snap.accuracy)
            snap.raw["prediction"] = {
                "eta_at": pred.eta_at.isoformat() if pred.eta_at else None,
                "eta_days": round(pred.eta_days, 2),
                "confidence": pred.confidence,
                "kanji_total": pred.kanji_total,
                "kanji_passed": pred.kanji_passed,
                "kanji_needed": pred.kanji_needed,
            }
            self.store.insert_snapshot(snap.to_dict())
            for progression in wk.iter_level_progressions():
                data = progression.get("data", {})
                self.store.upsert_level_record(
                    data.get("level"),
                    data.get("started_at") or data.get("unlocked_at"),
                    data.get("passed_at"),
                )
            self.error = ""
            self._quiet_until = None
            log.info("Snapshot postępu zapisany (poziom %s).", snap.level)
        except Exception as exc:  # noqa: BLE001
            self.error = str(exc)
            # nie ponawiaj przy każdym żądaniu (np. zły token) - jest przycisk "Zmierz teraz"
            self._quiet_until = datetime.now(timezone.utc) + RETRY_AFTER_ERROR
            log.warning("Snapshot postępu nie powiódł się: %s", exc)
        finally:
            self._running = False
