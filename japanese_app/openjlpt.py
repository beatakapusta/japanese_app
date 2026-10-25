"""Słownictwo i kanji JLPT z otwartego zbioru OpenJLPT (CC BY-SA 4.0).

https://github.com/evanclan/OpenJLPT - poziomy z list Jonathana Wallera, czytania
z JMdict/KANJIDIC2 (EDRDG), zdania przykładowe z Tatoeby (z furiganą). Pliki
pobieramy przy pierwszym użyciu do data/cache/openjlpt/ (nie trafiają do repo)
z ustalonego commita, żeby pytania nie zmieniały się same z dnia na dzień.
"""
from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass
from pathlib import Path

import requests

OPENJLPT_COMMIT = "0d1d3410bec90bd4098a7c72de820543cb4f707c"
OPENJLPT_URL = f"https://raw.githubusercontent.com/evanclan/OpenJLPT/{OPENJLPT_COMMIT}/data/json"
ATTRIBUTION = (
    "Słownictwo i zdania: OpenJLPT (CC BY-SA 4.0) - JMdict i KANJIDIC2 (EDRDG), "
    "listy JLPT Jonathana Wallera, zdania z Tatoeby (CC BY 2.0 FR)."
)

_FURIGANA_RE = re.compile(r"\{([^|{}]+)\|([^{}]+)\}")


class OpenJlptUnavailable(RuntimeError):
    """Nie da się pobrać danych (brak internetu, GitHub nie odpowiada)."""


@dataclass(frozen=True)
class Sentence:
    ja: str
    en: str
    tokens: tuple[tuple[str, str], ...]  # (tekst, czytanie) - czytanie tylko nad kanji
    tatoeba_id: int | None = None

    @property
    def has_readings(self) -> bool:
        return any(reading for _, reading in self.tokens)


@dataclass(frozen=True)
class Word:
    word: str
    reading: str
    meanings: tuple[str, ...]
    level: str
    pos: tuple[str, ...]
    examples: tuple[Sentence, ...]

    @property
    def meaning(self) -> str:
        return ", ".join(self.meanings[:3])


@dataclass(frozen=True)
class KanjiInfo:
    character: str
    level: str
    onyomi: tuple[str, ...]
    kunyomi: tuple[str, ...]


def parse_furigana(furigana: str, ja: str) -> tuple[tuple[str, str], ...]:
    """"{信号|しんごう}が{青|あお}に" -> (("信号", "しんごう"), ("が", ""), ("青", "あお"), ("に", "")).

    Bez furigany albo gdy nie zgadza się ze zdaniem - całe zdanie jako jeden fragment.
    """
    if not furigana:
        return ((ja, ""),)
    tokens: list[tuple[str, str]] = []
    pos = 0
    for m in _FURIGANA_RE.finditer(furigana):
        if m.start() > pos:
            tokens.append((furigana[pos:m.start()], ""))
        tokens.append((m.group(1), m.group(2)))
        pos = m.end()
    if pos < len(furigana):
        tokens.append((furigana[pos:], ""))
    if "".join(text for text, _ in tokens) != ja:
        return ((ja, ""),)
    return tuple(tokens)


class OpenJlpt:
    def __init__(self, cache_dir: Path, base_url: str = OPENJLPT_URL, timeout: float = 30.0):
        self._dir = cache_dir / "openjlpt" / OPENJLPT_COMMIT[:10]
        self._base_url = base_url
        self._timeout = timeout
        self._lock = threading.Lock()
        self._vocab: dict[str, list[Word]] = {}
        self._kanji: dict[str, list[KanjiInfo]] = {}

    def vocab(self, level: str, download: bool = True) -> list[Word]:
        """Słownictwo poziomu (N5..N1). OpenJlptUnavailable, gdy nie da się pobrać.

        `download=False` - tylko już pobrane (wyszukiwarka nie ściąga przy okazji 4 MB); [] gdy brak.
        """
        if not download and level not in self._vocab and not (self._dir / "vocab" / f"{level.lower()}.json").exists():
            return []
        with self._lock:
            if level not in self._vocab:
                self._vocab[level] = [_word(entry) for entry in self._load("vocab", level)]
            return self._vocab[level]

    def kanji(self, level: str) -> list[KanjiInfo]:
        with self._lock:
            if level not in self._kanji:
                self._kanji[level] = [
                    KanjiInfo(k["character"], k["level"], tuple(k.get("onyomi", [])), tuple(k.get("kunyomi", [])))
                    for k in self._load("kanji", level)
                ]
            return self._kanji[level]

    def _load(self, kind: str, level: str) -> list[dict]:
        path = self._dir / kind / f"{level.lower()}.json"
        if not path.exists():
            url = f"{self._base_url}/{kind}/{level.lower()}.json"
            try:
                resp = requests.get(url, timeout=self._timeout)
                resp.raise_for_status()
                data = resp.json()
            except (requests.RequestException, ValueError) as exc:
                raise OpenJlptUnavailable(f"Nie udało się pobrać {kind} {level} z OpenJLPT: {exc}") from exc
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            tmp.replace(path)
        return json.loads(path.read_text(encoding="utf-8"))


def _word(entry: dict) -> Word:
    return Word(
        word=entry["word"],
        reading=entry.get("reading", ""),
        meanings=tuple(entry.get("meanings", [])),
        level=entry.get("level", ""),
        pos=tuple(entry.get("pos", [])),
        examples=tuple(
            Sentence(ex["ja"], ex.get("en", ""), parse_furigana(ex.get("furigana", ""), ex["ja"]),
                     ex.get("tatoeba_id"))
            for ex in entry.get("examples", [])
            if ex.get("ja")
        ),
    )
