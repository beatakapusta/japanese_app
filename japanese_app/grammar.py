"""Wczytuje definicje gramatyki z plików JSON per poziom JLPT.

Dwa źródła:
- data/grammar/{level}.json - własny, kuratorowany zestaw (trafia do gita),
- data/grammar/imported/{level}.json - punkty zaimportowane z Bunpro (git je
  pomija - treści Bunpro są tylko do użytku własnego).

Gdy zaimportowany punkt ma ten sam wzorzec co własny (np. "は"), własny opis
wygrywa, a zdania przykładowe z importu są do niego dokładane.

Format punktu:
{
  "id": "n5-001",
  "title": "は (temat zdania – „jeśli chodzi o…”)",
  "structure": "Rzeczownik + は",
  "meaning": "Wskazuje temat zdania - to, o czym mówimy.",
  "explanation": "Dłuższe wyjaśnienie...",
  "examples": [
    {"jp": "私は学生です。", "kana": "わたしはがくせいです。", "pl": "Jestem studentką."}
  ],
  "bunpro_url": "https://bunpro.jp/grammar_points/..."
}
Import z Bunpro dodaje "pattern", "meaning_en", "explanation_en" i "en" w przykładach -
polskie tłumaczenia objaśnień i zdań powstają dopiero przy otwarciu punktu. Zdania
ćwiczeniowe Bunpro mają też dane do powtórek: "cloze" (zdanie z luką ＿＿),
"answers" (poprawne odpowiedzi), "prompt" (słowo do odmiany), "tense" (wymagana
forma) i "near_misses" (prawie dobre odpowiedzi -> podpowiedź po angielsku).
"""
from __future__ import annotations

import json
import html
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote

from .config import JLPT_LEVELS
from .furigana import has_japanese
from .romaji import kana_variants, to_hiragana

IMPORTED_SUBDIR = "imported"
# Polskie nazwy lekcji Bunpro poprawione ręcznie: {"Lekcja 16: ...": "Lekcja 16: ..."}.
LESSON_NAMES_FILE = "lekcje.json"
_PATTERN_NOISE_RE = re.compile(r"[~〜～\s]")
_VARIANT_SPLIT_RE = re.compile(r"[/・,、\s\[\]［］+]+")  # "Verb[て]" -> Verb, て
_VARIANT_NOISE_RE = re.compile(r"[~〜～]|\(.*?\)|（.*?）")

# Angielskie terminy w nazwach wzorców i strukturach Bunpro -> po polsku
# ("る-Verb (Negative)" -> "る-Czasownik (przeczenie)"). Dane zostają po angielsku,
# tłumaczymy przy wyświetlaniu - wyszukiwanie po nazwach form ("nai form") dalej działa.
GRAMMAR_TERMS_PL = {
    "Question Word": "Słowo pytające", "Question-phrase": "Zdanie pytające",
    "Negative-Past": "przeczenie, przeszły", "Causative-Passive": "Forma kauzatywno-bierna",
    "Non-past": "nieprzeszły", "Adjectives": "Przymiotniki", "Adjective": "Przymiotnik",
    "Adj": "Przym.", "Verbs": "Czasowniki", "Verb": "Czasownik", "Noun": "Rzeczownik",
    "Adverb": "Przysłówek", "Phrase": "Zdanie", "Number": "Liczba", "Amount": "Ilość",
    "Particle": "Partykuła", "Dictionary": "słownikowa", "Negative": "przeczenie",
    "Past": "przeszły", "Predicate": "orzeczenie", "Potential": "potencjalna",
    "volitional": "wolicjonalna", "Questions": "pytania", "Subject": "podmiot",
    "Frequency": "częstotliwość", "Have": "mieć", "Wear": "nosić", "Time": "czas",
    "Price": "cena", "Cost": "koszt", "counter": "klasyfikator", "Interjection": "wykrzyknik",
    "Filler": "wypełniacz", "Casual": "potocznie", "stem": "rdzeń -masu", "Counter": "Klasyfikator",
    "Antonym": "antonim", "Time-Related Expression": "Określenie czasu",
    "Time Expression": "Określenie czasu", "Timeframe": "Okres", "Number of Times": "Liczba razy",
    "Demonstrative noun": "Zaimek wskazujący", "Non-Past": "nieprzeszły", "Quotation": "Cytat",
    "Giver": "Dający", "Recipient": "Odbiorca", "Object": "Dopełnienie", "Place": "Miejsce",
    # nazwy miejsc w schematach struktur: "(Situation) Zdanie。そこで + (Solution) Zdanie"
    "Negative Situation": "sytuacja negatywna", "Negative Result": "negatywny skutek",
    "Unexpected Result": "nieoczekiwany skutek", "Past Tense": "czas przeszły",
    "Desired Outcome": "pożądany skutek", "New Topic": "nowy temat",
    "Preferred Choice": "to, co lepsze", "Chinese Origin": "pochodzenie chińskie",
    "Western Origin": "pochodzenie zachodnie", "Additional Information": "dodatkowa informacja",
    "Starting Point": "Punkt początkowy", "Ending Point": "Punkt końcowy",
    "Sentence topic": "Temat zdania", "Set Expressions": "Stałe wyrażenia",
    "Negative Forms": "Formy przeczące", "WH-Word": "Słowo pytające",
    "Situation": "sytuacja", "Result": "skutek", "Outcome": "skutek", "Task": "zadanie",
    "Target": "adresat", "Question": "pytanie", "Cause": "przyczyna", "Option": "Opcja",
    "Method": "sposób", "Action": "czynność", "Quote": "Cytat", "Season": "pora roku",
    "Exception": "Wyjątek", "Expectation": "oczekiwanie", "Definition": "definicja",
    "Solution": "rozwiązanie", "Summary": "podsumowanie", "Chapter": "rozdział",
    "Section": "sekcja", "Comment": "komentarz", "Suggestion": "Propozycja", "Pronoun": "Zaimek",
    "Transitive": "przechodni", "Intransitive": "nieprzechodni", "Conjugations": "Odmiana",
    "Category": "kategoria", "Sentence": "Zdanie", "Demonstrative": "Wskazujący",
    "Tentative": "Przypuszczenie", "Degree": "stopień", "causative": "forma kauzatywna",
    "possession": "(przynależność)", "Topic": "temat", "Pronounced": "czyt.",
}
_GRAMMAR_TERMS_RE = re.compile(
    r"(?<![A-Za-z])(" + "|".join(sorted(map(re.escape, GRAMMAR_TERMS_PL), key=len, reverse=True))
    + r")(?![A-Za-z])"
)


def polish_grammar_terms(text: str) -> str:
    return _GRAMMAR_TERMS_RE.sub(lambda m: GRAMMAR_TERMS_PL[m.group(1)], text)


# Stałe nagłówki i przypisy w strukturach Bunpro ("Examples:", "(*) The same verb has to
# be repeated") - powtarzają się w dziesiątkach punktów, więc tłumaczymy je słownikiem.
STRUCTURE_PHRASES_PL = {
    "Examples": "Przykłady",
    "More common patterns": "Częstsze konstrukcje",
    "Less common patterns": "Rzadsze konstrukcje",
    "Most common pattern": "Najczęstsza konstrukcja",
    "More common pairings": "Częstsze połączenia",
    "Less common pairings": "Rzadsze połączenia",
    "Set expression": "Stałe wyrażenie",
    "Less formal": "Mniej formalnie",
    "Levels of politeness": "Stopnie grzeczności",
    "Wishing for others": "Życzenie dla innych",
    "Wishing for oneself": "Życzenie dla siebie",
    "Used with a limited set of expressions": "Tylko w niektórych wyrażeniach",
    "Common": "Często",
    "Uncommon/sometimes used in literary language": "Rzadko, czasem w języku literackim",
    "Generally not used in modern language": "Raczej nieużywane we współczesnym języku",
    "which is generally limited to": "zwykle tylko w wyrażeniach",
    "The same verb has to be repeated": "Ten sam czasownik musi się powtórzyć",
    "The same Czasownik has to be repeated": "Ten sam czasownik musi się powtórzyć",
    "The same Przymiotnik, Czasownik or Rzeczownik has to be repeated":
        "Ten sam przymiotnik, czasownik lub rzeczownik musi się powtórzyć",
    "The same Przymiotnik, Czasownik, or Rzeczownik": "Ten sam przymiotnik, czasownik lub rzeczownik",
    "Mostly found in literary/written language": "Głównie w języku pisanym i literackim",
    "Mostly found in spoken language": "Głównie w języku mówionym",
    "Less common": "rzadziej",
    "Exceptions": "Wyjątki",
    "(Polite)": "(forma grzeczna)",
    "(Reason)": "(Powód)",
    "Reason for": "Powód",
    "Politeness Levels": "Stopnie grzeczności",
    "(previously mentioned noun)": "(wcześniej wspomniany rzeczownik)",
    "ない-stem": "rdzeń -nai",  # przed "stem" -> "rdzeń -masu" z GRAMMAR_TERMS_PL
}
_STRUCTURE_PHRASES_RE = re.compile(
    r"(?<![A-Za-z])(" + "|".join(sorted(map(re.escape, STRUCTURE_PHRASES_PL), key=len, reverse=True))
    + r")(?![A-Za-z])"
)


# Szczegóły punktu z Bunpro (część mowy, rodzaj, rejestr) - stały, krótki zbiór nazw.
DETAIL_TERMS_PL = {
    # część mowy
    "particle": "partykuła", "expression": "wyrażenie", "verb": "czasownik", "noun": "rzeczownik",
    "adverb": "przysłówek", "conjunction": "spójnik", "adjective": "przymiotnik", "pronoun": "zaimek",
    "auxiliary verb": "czasownik posiłkowy", "suffix": "przyrostek", "prefix": "przedrostek",
    "copula": "łącznik („jest”)", "interjection": "wykrzyknik", "phrase": "zwrot", "counter": "klasyfikator",
    "adnominal": "przydawka", "pre-noun adjectival": "przydawka", "conjunctive": "łącznik",
    # rodzaj
    "adverbial particle": "partykuła przysłówkowa", "case marking particle": "partykuła przypadka",
    "conjunctive particle": "partykuła łącząca", "sentence ending particle": "partykuła na końcu zdania",
    "binding particle": "partykuła wiążąca", "parallel marker": "wyliczanie",
    "auxiliary adjective": "przymiotnik posiłkowy", "い-adjective": "przymiotnik -i", "な-adjective": "przymiotnik -na",
    "dependent noun": "rzeczownik zależny", "noun suffix": "przyrostek rzeczownika", "verb suffix": "przyrostek czasownika",
    "set phrase": "stały zwrot", "demonstrative": "zaimek wskazujący",
    "adjective + conjunctions": "przymiotnik + spójnik", "fixed adjective": "przydawka (stały przymiotnik)",
    "adjectival noun": "rzeczownik przymiotnikowy (-na)", "adverb phrase": "wyrażenie przysłówkowe",
    "dependent word": "słowo niesamodzielne", "independent word": "słowo samodzielne",
    "dictionary form": "forma słownikowa", "informal speech": "mowa potoczna",
    "linking particle": "partykuła łącząca", "ordinary": "zwykły",
    "particle / auxiliary verb": "partykuła / czasownik posiłkowy",
    # rejestr
    "standard": "neutralny", "formal": "formalny", "casual": "potoczny", "polite": "uprzejmy",
    "honorific": "honoryfikatywny (z szacunkiem o kimś)", "humble": "skromny (uprzejmie o sobie)",
    "written language": "język pisany", "literary": "książkowy", "spoken language": "mowa potoczna",
    "colloquial": "potoczny", "slang": "slang", "archaic": "archaiczny", "rude": "niegrzeczny",
    "dialect": "dialekt", "masculine": "męski", "feminine": "kobiecy",
}


def polish_detail(value: str) -> str:
    """"Adverbial Particle" -> "partykuła przysłówkowa"; nieznane - w oryginale."""
    return DETAIL_TERMS_PL.get(value.strip().lower(), value)


# Znaczniki w structure_html (grammar_importer._parse_structure): <b> główny punkt,
# <em> zasady tworzenia, <del> końcówka do odcięcia, <sup> (る¹/る⁵), <a gp="slug"> odnośnik
# do innego punktu (slug Bunpro, zakodowany jak w adresie). Tekst między nimi - escapowany.
STRUCTURE_TAG_RE = re.compile(r'</?(?:b|em|del|sup|a)>|<a gp="[^"<>\s]+">')


def strip_structure_markup(markup: str) -> str:
    return html.unescape(STRUCTURE_TAG_RE.sub("", markup))


_STRUCTURE_PARTS_RE = re.compile(f"({STRUCTURE_TAG_RE.pattern})")


def polish_markup(markup: str) -> str:
    """polish_structure tylko dla tekstu między znacznikami - slug w <a gp="る-Verbs"> zostaje."""
    parts = _STRUCTURE_PARTS_RE.split(markup)
    return "".join(part if i % 2 else polish_structure(part) for i, part in enumerate(parts))


def polish_structure(text: str) -> str:
    """Struktura punktu po polsku: najpierw stałe zwroty, potem nazwy części mowy."""
    text = _STRUCTURE_PHRASES_RE.sub(lambda m: STRUCTURE_PHRASES_PL[m.group(1)], text)
    return polish_grammar_terms(text)


# Ranking wyników wyszukiwania: im mniejszy, tym wyżej.
TIER_EXACT, TIER_PATTERN, TIER_MEANING, TIER_EXPLANATION, TIER_EXAMPLES = range(5)
# Krótkie zapytania pasują do wszystkiego - tniemy szum:
LATIN_MIN_LEN = 3  # "te", "wa" - tylko jako romaji, nie początek polskich słów
# "te form", "masu-form", "forma te": słowo "form/forma" + romaji samej formy
_FORM_WORD_RE = re.compile(r"\bform(a|y|ie|e|s)?\b")
# Formy, które Bunpro nazywa po angielsku ("る-Verb (Negative)", "Verb[volitional]").
FORM_LABELS = {
    "nai": "negative",
    "ta": "past",
    "jisho": "dictionary",
    "you": "volitional",
    "ou": "volitional",
}
JAPANESE_MIN_LEN_FOR_TEXT = 2  # "は" - tylko we wzorcach, nie w objaśnieniach i zdaniach
ROMAJI_MIN_LEN_FOR_EXAMPLES = 3  # "mimo" -> みも nie szuka w zdaniach, "taberu" -> たべる tak


CLOZE_BLANK = "＿＿"

# Koniec zdania: japońskie bez 。 dostają 。, tłumaczenia bez kropki - kropkę. Niewidoczne
# znaki z Bunpro po 。 (U+FE0E) odcinamy; tabelek odmiany (見る → 見ます) nie ruszamy.
_TRAILING_INVISIBLE_RE = re.compile(r"[\ufe0e\ufe0f\u200b\u200d\s]+$")
_CLOSING_QUOTES = "'\"”’»)]）」』"
_JP_SENTENCE_END = "。．！？!?…～〜♪"
_SENTENCE_END = ".!?…"
_NOT_A_SENTENCE = ("→", "￫")

# Bunpro trzyma inne formy zdania (np. zwykła i ます) w [[ … ]] - w powtórce są ukryte.
_VARIANTS_RE = re.compile(r"\[\[(.*?)\]\]", re.S)


def end_sentence(text: str, japanese: bool = False) -> str:
    """"Moja książka" -> "Moja książka.", "私の本" -> "私の本。" (z cudzysłowem: 'X' -> 'X'.)."""
    text = _TRAILING_INVISIBLE_RE.sub("", text or "")
    if not text or any(mark in text for mark in _NOT_A_SENTENCE):
        return text
    if japanese and text.endswith(("」", "』", "）")):  # 「はい」 - cytat to już całe zdanie
        return text
    core = text.rstrip(_CLOSING_QUOTES)
    if core.endswith(tuple(_JP_SENTENCE_END + _SENTENCE_END)):
        return text
    return text + ("。" if japanese else ".")


@dataclass
class GrammarExample:
    jp: str
    kana: str = ""
    pl: str = ""
    en: str = ""
    cloze: str = ""
    answers: list[str] = field(default_factory=list)
    prompt: str = ""
    prompt_kana: str = ""
    tense: str = ""
    near_misses: dict[str, str] = field(default_factory=dict)
    audio: str = ""  # nagranie zdania z Bunpro (adres pliku)
    variants: list[tuple[str, str]] = field(default_factory=list)  # inne formy zdania: (jp, kana)

    @property
    def translation(self) -> str:
        return self.pl or self.en

    @property
    def texts(self) -> list[str]:
        """Zdanie i jego warianty (do szukania i liczenia kanji)."""
        return [self.jp, self.kana, *(t for v in self.variants for t in v)]


@dataclass
class GrammarPoint:
    id: str
    level: str
    title: str
    structure: str = ""
    meaning: str = ""
    explanation: str = ""
    examples: list[GrammarExample] = field(default_factory=list)
    bunpro_url: str = ""
    lesson: str = ""
    source: str = ""
    pattern: str = ""
    explanation_en: str = ""
    structure_html: str = ""  # struktura z kolorami Bunpro (STRUCTURE_TAG_RE); pusta = bez kolorów
    # z Bunpro (grammar_importer._parse_extras): część mowy / rodzaj / rejestr, uwaga,
    # podobne punkty {slug, title, meaning_en, level, relation, note_en}, artykuły, podręczniki
    details: dict[str, str] = field(default_factory=dict)
    caution_en: str = ""
    related: list[dict] = field(default_factory=list)
    links: list[dict] = field(default_factory=list)
    books: list[dict] = field(default_factory=list)

    @property
    def bunpro_slug(self) -> str:
        """Nazwa punktu w adresie Bunpro (.../grammar_points/は -> "は")."""
        return unquote(self.bunpro_url.rstrip("/").rsplit("/", 1)[-1]) if self.bunpro_url else ""

    @property
    def search_blob(self) -> str:
        parts = [self.title, self.structure, self.meaning, self.explanation or self.explanation_en]
        for e in self.examples:
            parts.extend([e.jp, e.kana, e.translation])
        return " ".join(parts).lower()

    @property
    def display_pattern(self) -> str:
        """Sam wzorzec, np. "~ても" (oryginalny zapis - do wyszukiwania i dopasowań)."""
        return self.pattern or self.title.split(" (")[0]

    @property
    def label(self) -> str:
        """Wzorzec do wyświetlania - angielskie terminy Bunpro po polsku."""
        return polish_grammar_terms(self.display_pattern)

    @property
    def short_meaning(self) -> str:
        """Krótki opis: dla własnych punktów to, co w nawiasie tytułu."""
        if not self.pattern and " (" in self.title and self.title.endswith(")"):
            return self.title.split(" (", 1)[1][:-1]
        return self.meaning

    @property
    def pattern_variants(self) -> list[str]:
        """Formy wzorca, najdłuższe pierwsze ("~わりに(は)" -> ["わりに"], "如く・如き" -> 2)."""
        parts = _VARIANT_SPLIT_RE.split(_VARIANT_NOISE_RE.sub("", self.display_pattern))
        return sorted({p for p in parts if p}, key=len, reverse=True)

    @property
    def pattern_key(self) -> str:
        """Wzorzec do wykrywania duplikatów między własnym zestawem a importem."""
        raw = self.pattern or self.title.split(" (")[0]
        return _PATTERN_NOISE_RE.sub("", raw)


class GrammarService:
    def __init__(self, grammar_dir: Path):
        self._dir = grammar_dir
        self._cache: dict[str, list[GrammarPoint]] = {}

    def _read(self, path: Path, level: str) -> list[GrammarPoint]:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        return [_build_point(entry, level) for entry in raw.get("points", [])]

    def _load_level(self, level: str) -> list[GrammarPoint]:
        if level in self._cache:
            return self._cache[level]
        own = self._read(self._dir / f"{level.lower()}.json", level)
        imported = self._read(self._dir / IMPORTED_SUBDIR / f"{level.lower()}.json", level)

        by_pattern = {p.pattern_key: p for p in own}
        own_ids = {p.id for p in own}
        points = list(own)
        for p in imported:
            twin = by_pattern.get(p.pattern_key)
            if twin is not None:
                known = {e.jp for e in twin.examples}
                twin.examples.extend(e for e in p.examples if e.jp not in known)
                audio = {e.jp: e.audio for e in p.examples if e.audio}
                for e in twin.examples:
                    e.audio = e.audio or audio.get(e.jp, "")
                for name in ("details", "caution_en", "related", "links", "books"):
                    if not getattr(twin, name):
                        setattr(twin, name, getattr(p, name))
                # kolory tylko do tej samej struktury - własna, inna struktura zostaje bez nich
                if not twin.structure_html and twin.structure == p.structure:
                    twin.structure_html = p.structure_html
                # adres z importu to prawdziwa strona Bunpro (z ich listy) - ma pierwszeństwo
                twin.bunpro_url = p.bunpro_url or twin.bunpro_url
            elif p.id not in own_ids:
                points.append(p)
        self._cache[level] = points
        return points

    def find_by_bunpro_slug(self, slug: str, level: str = "") -> GrammarPoint | None:
        """Punkt o danym adresie Bunpro - do linków "podobne punkty" (najpierw na podanym poziomie)."""
        levels = [level] + [l for l in JLPT_LEVELS if l != level] if level in JLPT_LEVELS else list(JLPT_LEVELS)
        for lvl in levels:
            for p in self._load_level(lvl):
                if p.bunpro_slug == slug or p.id == slug:
                    return p
        # własny punkt połączony z importem ma adres innego wariantu ("か-or") - wtedy po wzorcu ("か")
        key = _PATTERN_NOISE_RE.sub("", slug)
        for lvl in levels:
            for p in self._load_level(lvl):
                if p.pattern_key == key:
                    return p
        return None

    def lesson_names(self) -> dict[str, str]:
        """Nazwy lekcji po polsku z data/grammar/imported/lekcje.json (pusty słownik bez pliku)."""
        try:
            raw = json.loads((self._dir / IMPORTED_SUBDIR / LESSON_NAMES_FILE).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return raw if isinstance(raw, dict) else {}

    def by_level(self, level: str) -> list[GrammarPoint]:
        return self._load_level(level)

    def get(self, level: str, point_id: str) -> GrammarPoint | None:
        for p in self._load_level(level):
            if p.id == point_id:
                return p
        return None

    def neighbors(
        self, level: str, point_id: str
    ) -> tuple[GrammarPoint | None, GrammarPoint | None, int, int]:
        """(poprzedni, następny, numer punktu od 1, liczba punktów) w kolejności listy."""
        points = self._load_level(level)
        idx = next(i for i, p in enumerate(points) if p.id == point_id)
        prev = points[idx - 1] if idx > 0 else None
        nxt = points[idx + 1] if idx + 1 < len(points) else None
        return prev, nxt, idx + 1, len(points)

    def grouped(self, level: str) -> list[tuple[str, list[tuple[int, GrammarPoint]]]]:
        """Punkty pogrupowane wg lekcji (kolejność zachowana), z numerem na liście."""
        groups: list[tuple[str, list[tuple[int, GrammarPoint]]]] = []
        for number, p in enumerate(self._load_level(level), 1):
            label = p.lesson or "Twoje punkty"
            if not groups or groups[-1][0] != label:
                groups.append((label, []))
            groups[-1][1].append((number, p))
        return groups

    def search(self, query: str, level: str | None = None) -> list[tuple[int, GrammarPoint]]:
        """Punkty pasujące do zapytania jako (poziom dopasowania, punkt), najlepsze pierwsze.

        Zapytanie japońskie lub romaji ("temo" -> ても) szuka we wzorcach, objaśnieniach
        i przykładach; polskie/angielskie - w znaczeniu i objaśnieniu, od początku
        słowa i bez względu na ogonki ("jeśli" znajdzie "jeśli"). Znaki pełnej szerokości
        (ｔｅｍｏ, ～) i kana połówkowa - jak zwykłe (NFKC).
        """
        q = unicodedata.normalize("NFKC", query).strip()
        if not q:
            return []
        is_japanese = has_japanese(q)
        form_kana, form_labels = ([], []) if is_japanese else _form_query(q)
        japanese = [_normalize_jp(q)] if is_japanese else kana_variants(q) or form_kana
        latin = "" if is_japanese else _fold(q)
        word_re = re.compile(r"(?<!\w)" + re.escape(latin)) if len(latin) >= LATIN_MIN_LEN else None
        examples_min = JAPANESE_MIN_LEN_FOR_TEXT if is_japanese else ROMAJI_MIN_LEN_FOR_EXAMPLES

        found: list[tuple[int, int, GrammarPoint]] = []
        levels = [level] if level else JLPT_LEVELS
        position = 0
        for lvl in levels:
            for p in self._load_level(lvl):
                position += 1
                tier = _match_tier(p, japanese, form_labels, word_re, examples_min)
                if tier is not None:
                    found.append((tier, position, p))
        found.sort(key=lambda t: (t[0], t[1]))
        return [(tier, p) for tier, _, p in found]

    def stats(self) -> dict[str, int]:
        return {lvl: len(self._load_level(lvl)) for lvl in JLPT_LEVELS}

    def reload(self) -> None:
        """Czyści cache - wymusza ponowne odczytanie JSON-ów z dysku."""
        self._cache.clear()


def _normalize_jp(text: str) -> str:
    """Bez ~ i spacji, katakana -> hiragana (ても = テモ)."""
    text = _PATTERN_NOISE_RE.sub("", text)
    return "".join(chr(ord(c) - 0x60) if "\u30a1" <= c <= "\u30f6" else c for c in text)


def _fold(text: str) -> str:
    """Małe litery bez polskich znaków, łącznik jak spacja: "Te-forma" -> "te forma"."""
    text = unicodedata.normalize("NFD", text.lower().replace("ł", "l").replace("-", " "))
    return "".join(c for c in text if not unicodedata.combining(c))


def _form_query(query: str) -> tuple[list[str], list[str]]:
    """Zapytanie o formę: "te form", "masu-form", "forma te", "past form".

    Zwraca (kana formy, angielskie nazwy z Bunpro), np. "nai form" -> (["ない"], ["negative"]).
    """
    folded = _fold(query).strip()
    core = _FORM_WORD_RE.sub(" ", folded).strip()
    if not core or core == folded:
        return [], []
    label = FORM_LABELS.get(core, core)
    labels = [label] if label in FORM_LABELS.values() or to_hiragana(label) is None else []
    return kana_variants(core), labels


def _match_tier(
    p: GrammarPoint, japanese: list[str], form_labels: list[str], word_re, examples_min: int
) -> int | None:
    if form_labels:
        folded = _fold(p.display_pattern)
        if any(re.search(r"[(\[［]" + re.escape(label), folded) for label in form_labels):
            return TIER_EXACT
    if japanese:
        variants = {_normalize_jp(v) for v in p.pattern_variants} | {_normalize_jp(p.display_pattern)}
        pattern = _normalize_jp(p.display_pattern)
        if any(q in variants for q in japanese):
            return TIER_EXACT
        if any(q in pattern for q in japanese):
            return TIER_PATTERN
    if word_re and word_re.search(_fold(f"{p.label} {p.short_meaning} {p.meaning} {p.title}")):
        return TIER_MEANING
    if word_re and word_re.search(_fold(f"{p.structure} {p.explanation} {p.explanation_en}")):
        return TIER_EXPLANATION
    text_queries = [q for q in japanese if len(q) >= JAPANESE_MIN_LEN_FOR_TEXT]
    if any(q in _normalize_jp(f"{p.structure} {p.explanation} {p.explanation_en}") for q in text_queries):
        return TIER_EXPLANATION
    example_queries = [q for q in japanese if len(q) >= examples_min]
    if any(q in _normalize_jp(text) for ex in p.examples for text in ex.texts for q in example_queries):
        return TIER_EXAMPLES
    return None


def _split_variants(text: str) -> tuple[str, list[str]]:
    """"[[A。]]\n\nB。\n\n[[\nC。]]" -> ("B。", ["A。", "C。"]): zdanie spoza nawiasów i warianty."""
    if "[[" not in text:
        return text, []

    def lines(t: str) -> list[str]:
        return [line.strip() for line in t.split("\n") if line.strip()]

    variants = [line for inside in _VARIANTS_RE.findall(text) for line in lines(inside)]
    return "\n".join(lines(_VARIANTS_RE.sub("\n", text))), variants


def _build_example(ex: dict) -> GrammarExample:
    jp, jp_variants = _split_variants(ex.get("jp", ""))
    kana, kana_variants = _split_variants(ex.get("kana", ""))
    cloze, _ = _split_variants(ex.get("cloze", ""))
    if len(kana_variants) != len(jp_variants):
        kana_variants = [""] * len(jp_variants)
    return GrammarExample(
        jp=end_sentence(jp, japanese=True),
        kana=end_sentence(kana, japanese=True),
        pl=ex.get("pl", ""),
        en=ex.get("en", ""),
        cloze=end_sentence(cloze, japanese=True),
        answers=list(ex.get("answers", [])),
        prompt=ex.get("prompt", ""),
        prompt_kana=ex.get("prompt_kana", ""),
        tense=ex.get("tense", ""),
        near_misses=dict(ex.get("near_misses", {})),
        audio=ex.get("audio", "") if str(ex.get("audio", "")).startswith("https://") else "",
        variants=[(end_sentence(j, japanese=True), end_sentence(k, japanese=True))
                  for j, k in zip(jp_variants, kana_variants)],
    )


def _build_point(entry: dict, level: str) -> GrammarPoint:
    return GrammarPoint(
        id=entry["id"],
        level=level,
        title=entry["title"],
        structure=entry.get("structure", ""),
        meaning=entry.get("meaning", ""),
        explanation=entry.get("explanation", ""),
        examples=[_build_example(ex) for ex in entry.get("examples", [])],
        bunpro_url=entry.get("bunpro_url", ""),
        lesson=entry.get("lesson", ""),
        source=entry.get("source", ""),
        pattern=entry.get("pattern", ""),
        explanation_en=entry.get("explanation_en", ""),
        structure_html=entry.get("structure_html", ""),
        details=dict(entry.get("details", {})),
        caution_en=entry.get("caution_en", ""),
        related=list(entry.get("related", [])),
        links=[l for l in entry.get("links", []) if str(l.get("url", "")).startswith("https://")],
        books=list(entry.get("books", [])),
    )
