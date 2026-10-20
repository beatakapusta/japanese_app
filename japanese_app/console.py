"""Konsola Windows: polskie znaki w print/logach nie wywracaja programu.

Gdy wyjscie jest przekierowane (plik, potok), Python na Windows uzywa
kodowania systemowego (np. cp1252), w ktorym nie ma "ą" czy "ł" - wtedy
print() rzuca UnicodeEncodeError. Przelaczamy takie strumienie na UTF-8.
"""
from __future__ import annotations

import sys


def setup_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and not stream.isatty() and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
