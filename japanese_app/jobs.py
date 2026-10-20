"""Wspolna obsluga zadan w tle (translator, import gramatyki).

Kazdy runner trzyma swoje joby w pamieci, pozwala uruchomic tylko jeden naraz
i zbiera logi wybranych loggerow do joba, zeby UI moglo je pokazywac na zywo.
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Generic, TypeVar

# Do wyswietlania w UI (status w kodzie zostaje po angielsku).
STATUS_LABELS = {
    "pending": "czeka na start",
    "running": "w toku",
    "done": "gotowe",
    "error": "błąd",
}


@dataclass(kw_only=True)
class BackgroundJob:
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    status: str = "pending"  # pending | running | done | error
    started_at: float = 0.0
    finished_at: float = 0.0
    error: str = ""
    logs: deque = field(default_factory=lambda: deque(maxlen=1000))

    def add_log(self, level: str, message: str) -> None:
        ts = time.time()
        self.logs.append(
            {
                "ts": ts,
                "time": time.strftime("%H:%M:%S", time.localtime(ts)),
                "level": level,
                "message": message,
            }
        )

    def public_state(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "status": self.status,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "error": self.error,
            "logs": list(self.logs),
            "summary": {
                "started": time.strftime(
                    "%H:%M:%S", time.localtime(self.started_at)
                ) if self.started_at else "",
                "duration": (
                    f"{int(self.finished_at - self.started_at)}s"
                    if self.finished_at and self.started_at
                    else ""
                ),
            },
        }


J = TypeVar("J", bound=BackgroundJob)


class _JobLogHandler(logging.Handler):
    def __init__(self, job: BackgroundJob):
        super().__init__(level=logging.INFO)
        self._job = job
        self.setFormatter(logging.Formatter("%(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._job.add_log(record.levelname, self.format(record))
        except Exception:  # noqa: BLE001
            pass


class JobRunner(Generic[J]):
    """Baza runnerow: jeden job naraz, logi z `logger_names` trafiaja do joba.

    Podklasy implementuja `_execute(job)`.
    """

    busy_message = "Poprzednie zadanie jeszcze trwa. Poczekaj na jego zakończenie."
    # Wystarczy logger nadrzedny - logi z modulow podrzednych propaguja do niego.
    logger_names: tuple[str, ...] = ()

    def __init__(self) -> None:
        self._jobs: dict[str, J] = {}
        self._current_id: str | None = None
        self._lock = threading.Lock()

    def _is_busy_locked(self) -> bool:
        job = self._jobs.get(self._current_id) if self._current_id else None
        return bool(job and job.status in ("pending", "running"))

    @property
    def is_busy(self) -> bool:
        with self._lock:
            return self._is_busy_locked()

    @property
    def last_job(self) -> J | None:
        with self._lock:
            return self._jobs.get(self._current_id) if self._current_id else None

    def get(self, job_id: str) -> J | None:
        return self._jobs.get(job_id)

    def _start(self, job: J) -> J:
        with self._lock:
            if self._is_busy_locked():
                raise RuntimeError(self.busy_message)
            self._jobs[job.id] = job
            self._current_id = job.id

        thread = threading.Thread(
            target=self._run,
            args=(job,),
            daemon=True,
            name=f"{type(self).__name__}-{job.id}",
        )
        thread.start()
        return job

    def _run(self, job: J) -> None:
        job.status = "running"
        job.started_at = time.time()

        handler = _JobLogHandler(job)
        loggers = [logging.getLogger(name) for name in self.logger_names]
        for lg in loggers:
            lg.addHandler(handler)
            lg.setLevel(logging.INFO)

        try:
            self._execute(job)
            job.status = "done"
        except Exception as exc:  # noqa: BLE001
            job.status = "error"
            job.error = str(exc)
            job.add_log("ERROR", f"Błąd: {exc}")
        finally:
            job.finished_at = time.time()
            for lg in loggers:
                lg.removeHandler(handler)

    def _execute(self, job: J) -> None:
        raise NotImplementedError
