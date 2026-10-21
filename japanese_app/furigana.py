"""Dopasowuje zapis w kana do blokow kanji w zdaniu (do furigany).

Przyklady gramatyki maja pelne zdanie (`jp`) i jego zapis w kanie (`kana`),
ale bez informacji, ktore czytanie nalezy do ktorego kanji. Tekst poza kanji
(hiragana, katakana, interpunkcja) jest w obu wersjach taki sam, wiec traktujemy
go jak "kotwice", a bloki kanji wypelniamy tym, co zostaje pomiedzy.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

KANJI_CHARS = "㐀-鿿々〆ヶ"
_KANJI_BLOCK_RE = re.compile(f"([{KANJI_CHARS}]+)")
_KANJI_RE = re.compile(f"[{KANJI_CHARS}]")
_WHITESPACE_RE = re.compile(r"\s+")
_JAPANESE_RE = re.compile(f"[぀-ヿ{KANJI_CHARS}]")


@dataclass(frozen=True)
class Segment:
    text: str
    reading: str = ""  # tylko dla blokow kanji

    @property
    def is_kanji(self) -> bool:
        return bool(self.reading)


def is_kanji(ch: str) -> bool:
    return bool(_KANJI_RE.fullmatch(ch))


def has_japanese(text: str) -> bool:
    """Czy tekst zawiera kane albo kanji."""
    return bool(_JAPANESE_RE.search(text))


def kanji_in(text: str) -> list[str]:
    """Unikalne kanji w kolejnosci wystapienia."""
    return list(dict.fromkeys(_KANJI_RE.findall(text)))


def _to_hiragana(text: str) -> str:
    """Katakana -> hiragana (zeby 'アイス' w jp pasowalo do 'あいす' w kana)."""
    return "".join(
        chr(ord(ch) - 0x60) if "ァ" <= ch <= "ヶ" else ch for ch in text
    )


def align(jp: str, kana: str) -> list[Segment] | None:
    """Dzieli `jp` na segmenty; bloki kanji dostaja czytanie z `kana`.

    Zwraca None, gdy zapisow nie da sie jednoznacznie dopasowac
    (np. rozna interpunkcja albo literowka w danych).
    """
    jp = _WHITESPACE_RE.sub("", jp or "")
    kana = _WHITESPACE_RE.sub("", kana or "")
    if not jp or not kana:
        return None

    parts = [p for p in _KANJI_BLOCK_RE.split(jp) if p]
    if not any(_KANJI_RE.match(p) for p in parts):
        return [Segment(jp)]

    pattern = "".join(
        "(.+?)" if _KANJI_RE.match(p) else re.escape(_to_hiragana(p)) for p in parts
    )
    normalized_kana = _to_hiragana(kana)
    match = re.fullmatch(pattern, normalized_kana)
    if not match:
        return None

    readings = iter(match.groups())
    return [
        Segment(p, next(readings)) if _KANJI_RE.match(p) else Segment(p)
        for p in parts
    ]
