"""Prosty cache w plikach JSON, oszczędza zapytania do DeepL przy ponownych uruchomieniach."""
from __future__ import annotations

import atexit
import hashlib
import json
import threading
import time
from pathlib import Path
from typing import Any


class NotCached(LookupError):
    """Brak w cache, a wołający chciał tylko danych z cache (bez czekania na sieć).

    Strona pokazuje wtedy to, co ma, a resztę doładowuje w tle (static/js/deferred.js).
    """


class JsonCache:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        self._dirty = False
        self._last_flush = time.monotonic()
        if path.exists():
            try:
                self._data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                self._data = {}
        else:
            self._data = {}
        # Przy flush_if_due ostatnie wpisy mogłyby zostać tylko w pamięci.
        atexit.register(self.flush)

    def get(self, key: str) -> Any | None:
        return self._data.get(key)

    def values(self) -> list[Any]:
        with self._lock:
            return list(self._data.values())

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            self._data[key] = value
            self._dirty = True

    def flush(self) -> None:
        with self._lock:
            if not self._dirty:
                return
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_text(
                json.dumps(self._data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            tmp.replace(self.path)
            self._dirty = False
            self._last_flush = time.monotonic()

    def flush_if_due(self, interval_s: float = 5.0) -> None:
        """Zapis na dysk najwyżej co `interval_s` - cały plik jest przepisywany."""
        if self._dirty and time.monotonic() - self._last_flush >= interval_s:
            self.flush()


def hash_key(*parts: str) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(p.encode("utf-8"))
        h.update(b"\x1f")
    return h.hexdigest()
