"""Czytanki (読解) i nagrania do słuchania (聴解) N5 i N4 z projektu JLPTSuccess.

https://github.com/gauravhq/JLPTSuccess - oryginalne teksty autorów projektu (nie
z arkuszy egzaminacyjnych). Pliki pobieramy przy pierwszym użyciu do
data/cache/jlptsuccess/ z ustalonego commita.

- N5 (CC BY-SA 4.0): zadania w formacie egzaminu; nagrania głosami VOICEVOX
  (przy nagraniach podajemy postacie, jak wymagają ich zasady).
- N4 (CC BY 4.0, "JLPT N4 Tutor"): 10 czytanek i nagrania z syntezatora mowy (gTTS).
  Nagrania są generowane szablonem i część jest zepsuta (dwie takie same odpowiedzi,
  odpowiedzi po angielsku) - takie pomijamy (_usable_choices).

N3-N1 projekt jeszcze nie ma - tam są oficjalne arkusze (official_jlpt.py).
"""
from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass
from pathlib import Path

import requests

JLPTSUCCESS_COMMIT = "708a995691dcd0983e2ede47db423281b1cd343a"
JLPTSUCCESS_URL = f"https://raw.githubusercontent.com/gauravhq/JLPTSuccess/{JLPTSUCCESS_COMMIT}"
LEVELS = ("N5", "N4")
ATTRIBUTIONS = {
    "N5": "Czytanki i nagrania N5: JLPTSuccess (CC BY-SA 4.0).",
    "N4": "Czytanki i nagrania N4: JLPTSuccess - JLPT N4 Tutor (CC BY 4.0); nagrania z syntezatora mowy (gTTS).",
}

_ITEM_ID_RE = re.compile(r"^n([54])\.listen\.\d{3}$")
_LATIN_RE = re.compile(r"[A-Za-z]")
# N4 nie ma numerów もんだい: krótkie czytanki jak もんだい4 (短文), dłuższe jak もんだい5 (中文).
_N4_READING_MONDAI = {"easy": 4, "medium": 5, "hard": 5}
_VOICE_RE = re.compile(r"voicevox-speaker-\d+-([^-]+)-")


class JlptSuccessUnavailable(RuntimeError):
    """Nie da się pobrać danych (brak internetu, GitHub nie odpowiada)."""


@dataclass(frozen=True)
class ReadingQuestion:
    id: str
    prompt: str
    choices: tuple[str, ...]
    answer: str
    explanation_en: str = ""
    primary: bool = True  # pytanie jak na egzaminie; "extra" - dodatkowe, do ćwiczeń


@dataclass(frozen=True)
class Passage:
    id: str
    mondai: int
    title: str
    text: str
    translation_en: str
    questions: tuple[ReadingQuestion, ...]


@dataclass(frozen=True)
class ListeningItem:
    id: str
    mondai: int
    title: str
    prompt: str
    script: str
    choices: tuple[str, ...]
    answer: str
    explanation_en: str
    audio: str  # ścieżka w repozytorium, np. audio/listening/n5.listen.001.mp3
    voices: tuple[str, ...]  # postacie VOICEVOX - do podpisu


class JlptSuccess:
    def __init__(self, cache_dir: Path, base_url: str = JLPTSUCCESS_URL, timeout: float = 30.0):
        self._dir = cache_dir / "jlptsuccess" / JLPTSUCCESS_COMMIT[:10]
        self._base_url = base_url
        self._timeout = timeout
        self._lock = threading.Lock()
        self._reading: dict[str, list[Passage]] = {}
        self._listening: dict[str, list[ListeningItem]] = {}

    def reading(self, level: str) -> list[Passage]:
        if level not in LEVELS:
            return []
        with self._lock:
            if level not in self._reading:
                raw = json.loads(self._fetch(f"{level}/data/reading.json").read_text(encoding="utf-8"))
                self._reading[level] = [_passage(p) for p in raw.get("passages", []) if p.get("questions")]
            return self._reading[level]

    def listening(self, level: str) -> list[ListeningItem]:
        if level not in LEVELS:
            return []
        with self._lock:
            if level not in self._listening:
                raw = json.loads(self._fetch(f"{level}/data/listening.json").read_text(encoding="utf-8"))
                self._listening[level] = [
                    _listening(i) for i in raw.get("items", []) if i.get("audio") and _usable_choices(i)
                ]
            return self._listening[level]

    def audio_file(self, item_id: str) -> Path | None:
        """Plik MP3 nagrania (pobierany przy pierwszym odtworzeniu). None - nie ma takiego."""
        match = _ITEM_ID_RE.match(item_id)
        if not match:
            return None
        level = f"N{match.group(1)}"
        item = next((i for i in self.listening(level) if i.id == item_id), None)
        if item is None:
            return None
        with self._lock:
            return self._fetch(f"{level}/{item.audio}")

    def _fetch(self, rel: str) -> Path:
        path = self._dir / rel
        if path.exists():
            return path
        try:
            resp = requests.get(f"{self._base_url}/{rel}", timeout=self._timeout)
            resp.raise_for_status()
        except requests.RequestException as exc:
            raise JlptSuccessUnavailable(f"Nie udało się pobrać {rel} z JLPTSuccess: {exc}") from exc
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(resp.content)
        tmp.replace(path)
        return path


def _usable_choices(i: dict) -> bool:
    """Cztery różne odpowiedzi po japońsku, w tym poprawna (odsiewa zepsute nagrania N4)."""
    choices = i.get("choices", [])
    return (len(set(choices)) == len(choices) >= 3 and i.get("correctAnswer") in choices
            and not any(_LATIN_RE.search(c) for c in choices))


def _passage(p: dict) -> Passage:
    return Passage(
        id=p["id"],
        mondai=int(p.get("mondai") or _N4_READING_MONDAI.get(p.get("level", ""), 4)),
        title=p.get("title_ja", ""),
        text=p.get("ja", ""),
        translation_en=p.get("translation_natural") or "",
        questions=tuple(
            ReadingQuestion(q["id"], q["prompt_ja"], tuple(q["choices"]), q["correctAnswer"],
                            q.get("explanation_en", ""), q.get("format_role", "primary") != "extra")
            for q in p["questions"]
            if q.get("correctAnswer") in q.get("choices", [])
        ),
    )


def _listening(i: dict) -> ListeningItem:
    voices = i.get("audio_render_meta", {}).get("voices_used", [])
    return ListeningItem(
        id=i["id"],
        mondai=int(i.get("mondai") or 1),
        title=i.get("title_ja", ""),
        prompt=i.get("prompt_ja", ""),
        script=i.get("script_ja", ""),
        choices=tuple(i.get("choices", [])),
        answer=i.get("correctAnswer", ""),
        explanation_en=i.get("explanation_en", ""),
        audio=i["audio"],
        voices=tuple(m.group(1) for v in voices if (m := _VOICE_RE.match(v))),
    )
