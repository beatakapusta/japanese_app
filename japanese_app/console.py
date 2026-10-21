"""Konsola Windows: polskie znaki w print/logach nie wywracają programu.

Gdy wyjście jest przekierowane (plik, potok), Python na Windows używa
kodowania systemowego (np. cp1252), w którym nie ma "ą" czy "ł" - wtedy
print() rzuca UnicodeEncodeError. Przełączamy takie strumienie na UTF-8.
"""
from __future__ import annotations

import sys


def setup_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and not stream.isatty() and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
