"""Listy słówek JLPT N5-N1 (OpenJLPT): części mowy po polsku, wyszukiwanie i strony.

Słowa i zdania przykładowe (Tatoeba) daje openjlpt.py; polskie znaczenia tłumaczy DeepL
na bieżąco, stronami (web/routes.py), więc limit DeepL schodzi tylko na oglądane strony.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from .furigana import _to_hiragana, kanji_in
from .openjlpt import Word
from .romaji import to_hiragana

PER_PAGE = 60

# Kody części mowy z JMdict -> nazwa po polsku, po początku kodu (v5r, v5k... -> v5).
POS_PL = (
    ("adj-i", "przymiotnik -i"),
    ("adj-na", "przymiotnik -na"),
    ("adj-no", "rzeczownik z の"),
    ("adj-pn", "przydawka"),
    ("adj", "przymiotnik"),
    ("adv", "przysłówek"),
    ("aux", "posiłkowy"),
    ("conj", "spójnik"),
    ("ctr", "klasyfikator"),
    ("exp", "wyrażenie"),
    ("int", "wykrzyknik"),
    ("n-suf", "przyrostek"),
    ("num", "liczebnik"),
    ("n", "rzeczownik"),
    ("pn", "zaimek"),
    ("pref", "przedrostek"),
    ("prt", "partykuła"),
    ("suf", "przyrostek"),
    ("v1", "czasownik -ru"),
    ("v5", "czasownik -u"),
    ("vs", "czasownik z する"),
    ("vz", "czasownik z する"),
)


def pos_labels(pos: tuple[str, ...], limit: int = 2) -> list[str]:
    """("n", "vs") -> ["rzeczownik", "czasownik z する"]; nieznane kody pomijamy."""
    labels: list[str] = []
    for code in pos:  # POS_PL: dłuższe kody przed krótszymi ("n-suf", "num" przed "n")
        label = next((pl for prefix, pl in POS_PL if code.startswith(prefix)), None)
        if label and label not in labels:
            labels.append(label)
    return labels[:limit]


def normalize_query(query: str) -> str:
    """Pełna szerokość (ｔａｂｅｒｕ) i kana połówkowa jak zwykłe znaki, bez spacji na brzegach."""
    return unicodedata.normalize("NFKC", query).strip()


def english_terms(english: str) -> list[str]:
    """Angielskie tłumaczenie polskiego zapytania -> czego szukać w znaczeniach.

    DeepL daje "to eat", "eat" albo "dog; hound" - bez "to " przed czasownikiem,
    żeby "to eat" znalazło też "eat (formal)".
    """
    terms = []
    for part in re.split(r"[;,/]", english.lower()):
        part = re.sub(r"^(to|a|an|the)\s+", "", part.strip()).strip(" .!?")
        if part and part not in terms:
            terms.append(part)
    return terms


def matches(word: Word, query: str, english: list[str] | None = None) -> bool:
    """Szukanie na liście: zapis, czytanie (też wpisane romaji: taberu) albo angielskie znaczenie.

    Angielskie - od początku słowa: "eat" znajdzie "to eat", ale nie "great" ani "weather".
    `english` - zapytanie było po polsku: szukamy jego angielskich słów ("jeść" -> ["eat"]),
    całych, a nie samego zapytania ("dom" nie znajdzie "domestic").
    """
    q = normalize_query(query).lower()
    if not q:
        return True
    reading = _to_hiragana(word.reading)
    kana = to_hiragana(q)
    meanings = [m.lower() for m in word.meanings]
    if english is None:
        patterns = [re.compile(rf"\b{re.escape(q)}")]
    else:
        patterns = [re.compile(rf"\b{re.escape(t)}\b") for t in english]
    return (q in word.word or q in word.reading or _to_hiragana(q) in reading
            or bool(kana and kana in reading) or any(p.search(m) for p in patterns for m in meanings))


def kanji_known(word: Word, wk) -> bool:
    """Wszystkie kanji słowa znasz w WaniKani (Guru i wyżej). False, gdy brak kanji albo danych."""
    chars = kanji_in(word.word)
    return bool(chars) and all(wk.is_known(ch) for ch in chars)


@dataclass(frozen=True)
class Page:
    items: list  # [(numer słowa na liście poziomu, Word)]
    number: int
    pages: int
    total: int
    first: int  # numer pierwszego elementu na stronie (od 1); 0 - pusta lista
    last: int

    def window(self, around: int = 2) -> list[int | None]:
        """Numery stron do paska: 1 … 4 5 [6] 7 8 … 31 (None = przerwa)."""
        keep = {1, self.pages} | set(range(self.number - around, self.number + around + 1))
        out: list[int | None] = []
        for n in range(1, self.pages + 1):
            if n in keep:
                out.append(n)
            elif out and out[-1] is not None:
                out.append(None)
        return out


def paginate(items: list, number: int, per_page: int = PER_PAGE) -> Page:
    pages = max(1, -(-len(items) // per_page))
    number = min(max(1, number), pages)
    start = (number - 1) * per_page
    chunk = items[start:start + per_page]
    return Page(chunk, number, pages, len(items), start + 1 if chunk else 0, start + len(chunk))
