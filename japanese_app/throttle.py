"""Wspolny limiter odstepu miedzy zapytaniami HTTP (bezpieczny watkowo)."""
from __future__ import annotations

import threading
import time


class Throttle:
    def __init__(self, min_interval_s: float):
        self._min_interval = min_interval_s
        self._last_call = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        """Czeka, az od poprzedniego wywolania minie co najmniej `min_interval_s`."""
        with self._lock:
            delta = time.monotonic() - self._last_call
            if delta < self._min_interval:
                time.sleep(self._min_interval - delta)
            self._last_call = time.monotonic()
