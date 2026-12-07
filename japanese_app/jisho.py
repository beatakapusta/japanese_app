"""Klient nieoficjalnego Jisho.org API. Klucz nie jest wymagany.

Endpoint: https://jisho.org/api/v1/search/words?keyword=...
Wynik to JSON zgodny z dokumentacja https://jisho.org/api/v1/search/words

Wspiera tagi w wyszukiwaniu, m.in. #jlpt-n5, #kanji, #common, #wanikani-1.
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

import requests

from .furigana import kanji_in
from .throttle import Throttle
from .translator.cache import JsonCache, NotCached, hash_key
from .translator.deepl_client import DeepLClient

JISHO_BASE = "https://jisho.org/api/v1/search/words"
JISHO_RETRIES = 4  # przy 429 (za dużo zapytań): czekamy 5, 10, 20 s (albo Retry-After)

JISHO_EXAMPLE_GLOSS_CONTEXT = (
    "Jisho.org English sense line for a Japanese word. Translate to Polish for a learner. "
    "Rules: each English gloss separated by comma → Polish equivalents in same order; "
    "English verb glosses → Polish infinitives (bezokolicznik); "
    "English adjectives → Polish adjective m.sg. when one word (np. irytujący); "
    "nouns → Polish nouns. Use Polish diacritics (ą ę ł ó ś ć ń ż ź). "
    "Keep commas between items; no extra explanation."
)


def polish_kanjiapi_meanings(meanings_en: list[str], kanji: str, deepl: DeepLClient,
                             cached_only: bool = False) -> str:
    """Jedna linia znaczeń kanji (kanjiapi.dev) po angielsku → polski."""
    if not meanings_en:
        return ""
    line = ", ".join(meanings_en[:16])
    ctx = (
        f"Comma-separated English meanings for single kanji '{kanji}'. "
        "Translate to Polish glossary: short noun phrases or adjectives as appropriate; "
        "verb-like English words → Polish infinitives. Preserve order and comma separation. "
        "Use Polish diacritics. No English left in output."
    )
    return deepl.translate_one(line, source_lang="EN", context=ctx, cached_only=cached_only).strip()


def _enrich_jisho_examples_with_polish(
    examples: list[dict], deepl: DeepLClient, cached_only: bool = False
) -> list[dict]:
    out: list[dict] = []
    for ex in examples:
        row = dict(ex)
        glosses = row.get("meanings") or []
        if glosses:
            word = row.get("word", "")
            reading = row.get("reading", "")
            line = ", ".join(glosses)
            ctx = (
                f"{JISHO_EXAMPLE_GLOSS_CONTEXT} "
                f"Lemma: '{word}' (reading: {reading})."
            )
            row["meanings_pl"] = deepl.translate_one(
                line, source_lang="EN", context=ctx, cached_only=cached_only
            ).strip()
        out.append(row)
    return out


def polish_jisho_search_entries(
    entries: list[dict], deepl: DeepLClient, max_entries: int = 5, max_senses: int = 3,
    cached_only: bool = False,
) -> None:
    """Dopisuje polish_definitions do pierwszych senses pierwszych wpisów (in-place).

    Jedno zapytanie DeepL na wpis (wszystkie jego znaczenia razem) i tylko
    `max_entries` wpisów - dalsze zostają po angielsku. `cached_only` - tylko z cache
    (NotCached przy pierwszym brakującym; wcześniejsze wpisy zostają przetłumaczone).
    """
    for entry in entries[:max_entries]:
        jp = entry.get("japanese", [{}])[0]
        word = jp.get("word") or jp.get("reading") or ""
        reading = jp.get("reading") or ""
        senses = [s for s in (entry.get("senses") or [])[:max_senses] if s.get("english_definitions")]
        if not senses:
            continue
        ctx = (
            "Jisho dictionary sense for Japanese. "
            f"Lemma '{word}' (reading {reading}). "
            "Translate English definitions to one Polish line; "
            "verbs → infinitives; adjectives → m.sg. form; use Polish diacritics. "
            "Separate sub-senses with '; '."
        )
        lines = ["; ".join(s["english_definitions"][:6]) for s in senses]
        polish_lines = deepl.translate_many(lines, source_lang="EN", context=ctx, cached_only=cached_only)
        for sense, polish in zip(senses, polish_lines):
            sense["polish_definitions"] = polish.strip()


# Wpisy Jisho spoza JMdict (encyklopedia, nazwy własne) - nie mówią, co słowo znaczy.
_NON_DICTIONARY_POS = {"Wikipedia definition", "Place", "Full name", "Surname", "Given name"}
_PAREN_RE = re.compile(r"\([^)]*\)")
_USUALLY_KANA = "Usually written using kana alone"


def _entry_senses(entry: dict) -> list[str]:
    lines = []
    for sense in entry.get("senses") or []:
        if _NON_DICTIONARY_POS & set(sense.get("parts_of_speech") or []):
            continue
        line = "; ".join(d for d in sense.get("english_definitions") or [] if d)
        if line:
            lines.append(line)
    return lines


def _usually_kana(entry: dict) -> bool:
    return any(_USUALLY_KANA in (s.get("tags") or []) for s in entry.get("senses") or [])


def dictionary_senses(entries: list[dict], word: str, readings: list[str]) -> list[str]:
    """Znaczenia słowa ze słownika JMdict (z wyników Jisho), jedno na sens: "draw (in competition); tie".

    Bierze tylko wpisy z tym samym zapisem i jednym z czytań WaniKani - wyszukiwanie zwraca
    też słowa podobne (引き分け -> 引く). Słowo w samych kana (ここ) to w JMdict zwykle wpis
    z rzadkim kanji (此処) i znacznikiem "zwykle pisane kaną"; Jisho daje wyżej inne słowa
    o tym samym brzmieniu (個々). Wtedy bierzemy jeden wpis: ze znacznikiem, a bez niego pierwszy.
    """
    wanted = set(readings)
    kana_only = not kanji_in(word)

    def same_word(form: dict) -> bool:
        written = (form.get("word") or form.get("reading")) == word
        return ((written or (kana_only and form.get("reading") == word))
                and (not wanted or form.get("reading") in wanted))

    matching = [e for e in entries if any(same_word(f) for f in e.get("japanese") or [])]
    if kana_only and matching:
        matching = [next((e for e in matching if _usually_kana(e)), matching[0])]
    senses: list[str] = []
    for entry in matching:
        senses.extend(line for line in _entry_senses(entry) if line not in senses)
    return senses


def _plain_gloss(text: str) -> str:
    """'To Draw (a line)' -> 'draw': bez nawiasów, małe litery, bez 'to' przed czasownikiem."""
    text = " ".join(_PAREN_RE.sub(" ", text).lower().split())
    return text[3:] if text.startswith("to ") else text


def matching_sense(senses: list[str], gloss: str) -> str:
    """Pierwszy sens słownika, w którym jest gloss WaniKani ("" - żaden).

    Najpierw dokładnie ("draw" = "draw (in competition)"), potem jako początek dłuższej
    frazy ("tie" -> "tie game").
    """
    wanted = _plain_gloss(gloss)
    if not wanted:
        return ""
    for same in (lambda d: d == wanted, lambda d: d.startswith(wanted + " ")):
        for sense in senses:
            if any(same(_plain_gloss(d)) for d in sense.split(";")):
                return sense
    return ""


class JishoClient:
    def __init__(self, cache_dir: Path, timeout: float = 20.0):
        self._session = requests.Session()
        self._session.headers["User-Agent"] = "japanese_app/0.1 (+local)"
        self._cache = JsonCache(cache_dir / "jisho.json")
        self._timeout = timeout
        self._throttle = Throttle(0.4)


    def search(self, keyword: str, limit: int | None = None, cached_only: bool = False) -> list[dict]:
        key = hash_key("search", keyword)
        cached = self._cache.get(key)
        if cached is not None:
            return cached if limit is None else cached[:limit]
        if cached_only:
            raise NotCached(f"Jisho: {keyword}")

        for attempt in range(JISHO_RETRIES):
            self._throttle.wait()
            resp = self._session.get(
                JISHO_BASE, params={"keyword": keyword}, timeout=self._timeout
            )
            if resp.status_code != 429 or attempt == JISHO_RETRIES - 1:
                break
            time.sleep(float(resp.headers.get("Retry-After") or 5 * 2 ** attempt))
        if resp.status_code != 200:
            raise RuntimeError(f"Jisho {resp.status_code}: {resp.text[:200]}")
        data = resp.json().get("data", [])
        self._cache.set(key, data)
        self._cache.flush_if_due()  # cały plik - najwyżej co kilka sekund; reszta przy wyjściu
        return data if limit is None else data[:limit]

    def senses(self, word: str, readings: list[str]) -> list[str]:
        """Znaczenia słowa z JMdict (dictionary_senses) - do porównania z tłumaczeniem WaniKani."""
        return dictionary_senses(self.search(word), word, readings)

    def lookup_kanji(self, character: str) -> dict[str, Any] | None:
        """Zwraca pierwszy wpis Jisho zawierający znak `character` w polu word/kanji.

        Jisho nie ma osobnego endpointu kanji w API, ale searchem dostajemy
        słowa zawierające ten kanji + jego czytania.
        """
        results = self.search(character, limit=10)
        if not results:
            return None
        for entry in results:
            for jp in entry.get("japanese", []):
                if jp.get("word") == character or jp.get("reading") == character:
                    return entry
        return results[0]

    def example_words_with(
        self,
        character: str,
        limit: int = 6,
        deepl: DeepLClient | None = None,
        cached_only: bool = False,
    ) -> list[dict]:
        """Słowa zawierające dany znak (z podstawowymi czytaniami i znaczeniami).

        Jeśli podasz ``deepl``, dopisuje ``meanings_pl`` (tłumaczenie glossów Jisho).
        ``cached_only`` - tylko z cache (Jisho i DeepL), inaczej NotCached.
        """
        results = self.search(character, limit=30, cached_only=cached_only)
        out: list[dict] = []
        for entry in results:
            jp = entry.get("japanese", [{}])[0]
            word = jp.get("word") or jp.get("reading", "")
            if not word or character not in word:
                continue
            reading = jp.get("reading") or ""
            senses = entry.get("senses", [])
            glosses: list[str] = []
            for s in senses[:2]:
                glosses.extend(s.get("english_definitions", []))
            out.append(
                {
                    "word": word,
                    "reading": reading,
                    "meanings": glosses[:4],
                    "is_common": entry.get("is_common", False),
                    "jlpt": entry.get("jlpt", []),
                }
            )
            if len(out) >= limit:
                break
        if deepl and out:
            return _enrich_jisho_examples_with_polish(out, deepl, cached_only=cached_only)
        return out
