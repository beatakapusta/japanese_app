"""Dopasowuje zapis w kana do bloków kanji w zdaniu (do furigany).

Przykłady gramatyki mają pełne zdanie (`jp`) i jego zapis w kanie (`kana`),
ale bez informacji, które czytanie należy do którego kanji. Tekst poza kanji
(hiragana, katakana, interpunkcja) jest w obu wersjach taki sam, więc traktujemy
go jak "kotwicę", a bloki kanji wypełniamy tym, co zostaje pomiędzy.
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
    reading: str = ""  # tylko dla bloków kanji

    @property
    def is_kanji(self) -> bool:
        return bool(self.reading)


def is_kanji(ch: str) -> bool:
    return bool(_KANJI_RE.fullmatch(ch))


def has_japanese(text: str) -> bool:
    """Czy tekst zawiera kanę albo kanji."""
    return bool(_JAPANESE_RE.search(text))


def kanji_in(text: str) -> list[str]:
    """Unikalne kanji w kolejności wystąpienia."""
    return list(dict.fromkeys(_KANJI_RE.findall(text)))


def _to_hiragana(text: str) -> str:
    """Katakana -> hiragana (żeby 'アイス' w jp pasowało do 'あいす' w kana)."""
    return "".join(
        chr(ord(ch) - 0x60) if "ァ" <= ch <= "ヶ" else ch for ch in text
    )


def align(jp: str, kana: str) -> list[Segment] | None:
    """Dzieli `jp` na segmenty; bloki kanji dostają czytanie z `kana`.

    Zwraca None, gdy zapisów nie da się jednoznacznie dopasować
    (np. różna interpunkcja albo literówka w danych). Dopasowanie idzie bez odstępów (kana
    bywa inaczej podzielone), ale segmenty mają je z powrotem: razem dają dokładnie `jp`.
    """
    original = jp or ""
    jp = _WHITESPACE_RE.sub("", original)
    kana = _WHITESPACE_RE.sub("", kana or "")
    if not jp or not kana:
        return None

    parts = [p for p in _KANJI_BLOCK_RE.split(jp) if p]
    if not any(_KANJI_RE.match(p) for p in parts):
        return [Segment(original)]

    pattern = "".join(
        "(.+?)" if _KANJI_RE.match(p) else re.escape(_to_hiragana(p)) for p in parts
    )
    normalized_kana = _to_hiragana(kana)
    match = re.fullmatch(pattern, normalized_kana)
    if not match:
        return None

    readings = iter(match.groups())
    return _with_spaces(original, [
        Segment(p, next(readings)) if _KANJI_RE.match(p) else Segment(p)
        for p in parts
    ])


def _with_spaces(original: str, segments: list[Segment]) -> list[Segment]:
    """Segmenty dopasowane bez odstępów - z odstępami i nowymi liniami z `original`.

    Odstęp przed blokiem kanji trafia do tekstu obok (nie pod furiganę): "見る → 見ます".
    """
    out: list[Segment] = []

    def add_plain(text: str) -> None:
        if out and not out[-1].is_kanji:
            out[-1] = Segment(out[-1].text + text)
        else:
            out.append(Segment(text))

    pos = 0
    for seg in segments:
        lead = pos
        while original[pos].isspace():
            pos += 1
        if pos > lead:
            add_plain(original[lead:pos])
        start = pos
        for ch in seg.text:
            while original[pos] != ch:  # odstęp w środku segmentu
                pos += 1
            pos += 1
        if seg.is_kanji:
            out.append(Segment(original[start:pos], seg.reading))
        else:
            add_plain(original[start:pos])
    if pos < len(original):
        add_plain(original[pos:])
    return out
