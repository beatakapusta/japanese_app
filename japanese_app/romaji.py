"""Romaji -> hiragana dla wyszukiwarki ("temo" -> "ても", "taberu" -> "たべる").

Obsługuje Hepburna i popularne warianty (si/shi, ti/chi, tu/tsu, hu/fu, zi/ji),
podwojone spółgłoski (kitte -> きって) i n/n' (konnichiwa, kin'en).
"""
from __future__ import annotations

import re

ROMAJI_TABLE = {
    "a": "あ", "i": "い", "u": "う", "e": "え", "o": "お",
    "ka": "か", "ki": "き", "ku": "く", "ke": "け", "ko": "こ",
    "ga": "が", "gi": "ぎ", "gu": "ぐ", "ge": "げ", "go": "ご",
    "sa": "さ", "shi": "し", "si": "し", "su": "す", "se": "せ", "so": "そ",
    "za": "ざ", "ji": "じ", "zi": "じ", "zu": "ず", "ze": "ぜ", "zo": "ぞ",
    "ta": "た", "chi": "ち", "ti": "ち", "tsu": "つ", "tu": "つ", "te": "て", "to": "と",
    "da": "だ", "di": "ぢ", "du": "づ", "de": "で", "do": "ど",
    "na": "な", "ni": "に", "nu": "ぬ", "ne": "ね", "no": "の",
    "ha": "は", "hi": "ひ", "fu": "ふ", "hu": "ふ", "he": "へ", "ho": "ほ",
    "ba": "ば", "bi": "び", "bu": "ぶ", "be": "べ", "bo": "ぼ",
    "pa": "ぱ", "pi": "ぴ", "pu": "ぷ", "pe": "ぺ", "po": "ぽ",
    "ma": "ま", "mi": "み", "mu": "む", "me": "め", "mo": "も",
    "ya": "や", "yu": "ゆ", "yo": "よ",
    "ra": "ら", "ri": "り", "ru": "る", "re": "れ", "ro": "ろ",
    "wa": "わ", "wo": "を",
    "sha": "しゃ", "shu": "しゅ", "sho": "しょ", "sya": "しゃ", "syu": "しゅ", "syo": "しょ",
    "cha": "ちゃ", "chu": "ちゅ", "cho": "ちょ", "tya": "ちゃ", "tyu": "ちゅ", "tyo": "ちょ",
    "ja": "じゃ", "ju": "じゅ", "jo": "じょ", "jya": "じゃ", "jyu": "じゅ", "jyo": "じょ",
    "zya": "じゃ", "zyu": "じゅ", "zyo": "じょ",
}
for _c, _kana in {"k": "き", "g": "ぎ", "n": "に", "h": "ひ", "b": "び", "p": "ぴ", "m": "み", "r": "り"}.items():
    ROMAJI_TABLE.update({f"{_c}ya": _kana + "ゃ", f"{_c}yu": _kana + "ゅ", f"{_c}yo": _kana + "ょ"})

_ROMAJI_RE = re.compile(r"^[a-z'\- ]+$")
_VOWELS = set("aiueo")


def to_hiragana(text: str) -> str | None:
    """Hiragana albo None, gdy tekst nie jest poprawnym romaji (np. polskie słowo)."""
    s = text.strip().lower()
    if not s or not _ROMAJI_RE.match(s):
        return None
    s = s.replace(" ", "")
    out: list[str] = []
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "-":
            out.append("ー")
            i += 1
            continue
        if ch == "'":
            i += 1
            continue
        # podwojona spółgłoska (poza n) -> っ
        if ch not in _VOWELS and ch != "n" and i + 1 < len(s) and s[i + 1] == ch:
            out.append("っ")
            i += 1
            continue
        # n przed spółgłoską / apostrofem / na końcu -> ん
        if ch == "n" and (i + 1 == len(s) or s[i + 1] == "'" or
                          (s[i + 1] not in _VOWELS and s[i + 1] != "y")):
            out.append("ん")
            i += 1
            continue
        for size in (3, 2, 1):
            kana = ROMAJI_TABLE.get(s[i:i + size])
            if kana:
                out.append(kana)
                i += size
                break
        else:
            return None
    return "".join(out)


def kana_variants(text: str) -> list[str]:
    """Możliwe zapisy kana zapytania; partykuły mają też swój zapis ("wa" -> は)."""
    kana = to_hiragana(text)
    if not kana:
        return []
    particles = {"わ": "は", "え": "へ", "お": "を"}
    return [kana] + ([particles[kana]] if kana in particles else [])
