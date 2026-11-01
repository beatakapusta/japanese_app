"""Twój postęp w WaniKani w aplikacji webowej: które kanji już znasz.

Pobiera wszystkie kanji z WaniKani (subjects) i Twoje assignmenty kanji,
zapisuje wynik w data/cache/wk_progress.json i odświeża go w tle - co
`REFRESH_AFTER` albo na zadanie. Strony czytają tylko z pamięci, nigdy nie
czekają na API.

"Znasz" = kanji, które jest teraz na etapie Guru lub wyżej (kanji, które po błędzie
spadło z powrotem do Apprentice, liczymy jako jeszcze nieznane - jak pokazuje kafelek).
"""
from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

from .furigana import Segment, align, kanji_in
from .translator import WaniKaniClient

log = logging.getLogger(__name__)

REFRESH_AFTER = timedelta(hours=6)

# Etapy do wyświetlania (kafelki, legenda, pasek) - od zapamiętanych na amen do zablokowanych.
# Kolejność = kolejność w legendzie; kolory w style.css (.srs-<klucz>, gradient zieleni).
SRS_TIERS = {
    "burned": "Burned",
    "enlightened": "Enlightened",
    "master": "Master",
    "guru": "Guru",
    "apprentice": "Apprentice",
    "lesson": "Czeka na lekcję",
    "locked": "Zablokowane",
    "not_in_wk": "Spoza WaniKani",
}
SRS_STAGE_NAMES = {
    0: "lekcja",
    1: "Apprentice 1", 2: "Apprentice 2", 3: "Apprentice 3", 4: "Apprentice 4",
    5: "Guru 1", 6: "Guru 2", 7: "Master", 8: "Enlightened", 9: "Burned",
}


def _status(assignment: dict | None) -> str:
    if not assignment or not assignment.get("unlocked_at"):
        return "locked"
    return _status_for_stage(assignment.get("srs_stage") or 0)


def _status_for_stage(stage: int) -> str:
    """Status wg aktualnego etapu SRS (nie "kiedyś zaliczone" - patrz opis modułu)."""
    if stage >= 5:
        return "known"
    return "apprentice" if stage >= 1 else "lesson"


@dataclass(frozen=True)
class KanjiProgress:
    character: str
    level: int
    status: str
    srs_stage: int | None  # None = brak assignmentu (zablokowane)

    @property
    def known(self) -> bool:
        return self.status == "known"

    @property
    def tier(self) -> str:
        """Etap do wyświetlania (klucz z SRS_TIERS) - wg aktualnego etapu SRS w WaniKani."""
        if self.srs_stage is None or self.status == "locked":
            return "locked"
        if self.srs_stage >= 9:
            return "burned"
        if self.srs_stage >= 5:
            return {8: "enlightened", 7: "master"}.get(self.srs_stage, "guru")
        return "apprentice" if self.srs_stage >= 1 else "lesson"

    @property
    def stage_name(self) -> str:
        if self.srs_stage is None:
            return SRS_TIERS["locked"]
        return SRS_STAGE_NAMES.get(self.srs_stage, str(self.srs_stage))

    @property
    def url(self) -> str:
        return f"https://www.wanikani.com/kanji/{quote(self.character)}"


@dataclass(frozen=True)
class AnnotatedSegment:
    text: str
    reading: str = ""
    known: bool | None = None  # None = nie kanji albo brak danych WaniKani
    grammar: bool = False  # fragment z punktem gramatyki (wyróżniony w przykładach)


class WaniKaniProgress:
    def __init__(self, token: str, cache_path: Path):
        self._token = token
        self._path = cache_path
        self._lock = threading.Lock()
        self._refreshing = False
        self._error = ""
        self._kanji: dict[str, KanjiProgress] = {}
        self._user_level: int | None = None
        self._updated_at: datetime | None = None
        self._load()

    # --- stan ---

    @property
    def enabled(self) -> bool:
        return bool(self._token)

    @property
    def loaded(self) -> bool:
        return self._updated_at is not None

    @property
    def refreshing(self) -> bool:
        return self._refreshing

    def public_state(self) -> dict:
        updated = self._updated_at.astimezone().strftime("%d.%m %H:%M") if self._updated_at else ""
        return {
            "enabled": self.enabled,
            "loaded": self.loaded,
            "refreshing": self._refreshing,
            "updated_at": updated,
            "user_level": self._user_level,
            "error": self._error,
        }

    # --- odczyt ---

    def get(self, character: str) -> KanjiProgress | None:
        """None = brak danych albo znak spoza WaniKani (sprawdz `loaded`)."""
        return self._kanji.get(character)

    def status(self, character: str) -> str | None:
        if not self.loaded:
            return None
        kp = self._kanji.get(character)
        return kp.status if kp else "not_in_wk"

    def tier(self, character: str) -> str | None:
        """Etap do wyświetlania (klucz z SRS_TIERS); None bez danych."""
        if not self.loaded:
            return None
        kp = self._kanji.get(character)
        return kp.tier if kp else "not_in_wk"

    def is_known(self, character: str) -> bool | None:
        status = self.status(character)
        return None if status is None else status == "known"

    def known_total(self) -> int:
        """Ile wszystkich kanji WaniKani znasz (Guru+)."""
        return sum(1 for kp in self._kanji.values() if kp.known)

    def summary(self, characters: list[str]) -> dict | None:
        """Ile kanji z listy jest na każdym etapie (None bez danych).

        "known" - kanji teraz na etapie Guru lub wyżej.
        """
        if not self.loaded:
            return None
        counts = {key: 0 for key in SRS_TIERS}
        for ch in characters:
            counts[self.tier(ch)] += 1
        known = sum(1 for ch in characters if self.status(ch) == "known")
        return {"total": len(characters), "known": known, "counts": counts}

    def annotate(self, jp: str, kana: str) -> list[AnnotatedSegment] | None:
        """Zdanie podzielone na segmenty z czytaniem i informacja, czy znasz kanji.

        None, gdy zapisu kana nie da się dopasować do zdania.
        """
        segments: list[Segment] | None = align(jp, kana)
        if segments is None:
            return None
        out: list[AnnotatedSegment] = []
        for seg in segments:
            if not seg.is_kanji:
                out.append(AnnotatedSegment(seg.text))
                continue
            known = [self.is_known(ch) for ch in seg.text]
            out.append(
                AnnotatedSegment(
                    seg.text,
                    seg.reading,
                    None if None in known else all(known),
                )
            )
        return out

    def summary_for_texts(self, texts: list[str]) -> dict | None:
        """Jak `summary`, ale dla wszystkich unikalnych kanji w podanych tekstach."""
        chars = list(dict.fromkeys(ch for text in texts for ch in kanji_in(text)))
        return self.summary(chars)

    # --- odświeżanie ---

    def refresh_if_stale(self) -> None:
        if not self.enabled or self._refreshing:
            return
        if self._updated_at and datetime.now(timezone.utc) - self._updated_at < REFRESH_AFTER:
            return
        if self._error and not self.loaded:
            return  # nie ponawiaj w kółko po błędzie (np. zły token) - jest przycisk
        self.refresh_async()

    def refresh_async(self) -> bool:
        """Startuje odświeżanie w tle. False, gdy brak tokenu lub już trwa."""
        if not self.enabled:
            return False
        with self._lock:
            if self._refreshing:
                return False
            self._refreshing = True
        threading.Thread(target=self._refresh, daemon=True, name="wk-progress").start()
        return True

    def _refresh(self) -> None:
        try:
            wk = WaniKaniClient(token=self._token)
            user_level = wk.get_user().get("level")
            assignments = {
                a["data"]["subject_id"]: a["data"]
                for a in wk.iter_assignments(subject_types=("kanji",))
            }
            kanji: dict[str, KanjiProgress] = {}
            for subject in wk.iter_subjects(types=("kanji",)):
                data = subject.get("data", {})
                character = data.get("characters")
                if not character or data.get("hidden_at"):
                    continue
                asg = assignments.get(subject["id"])
                kanji[character] = KanjiProgress(
                    character=character,
                    level=int(data.get("level", 0)),
                    status=_status(asg),
                    srs_stage=asg.get("srs_stage") if asg else None,
                )
            updated_at = datetime.now(timezone.utc)
            self._save(kanji, user_level, updated_at)
            self._kanji, self._user_level, self._updated_at = kanji, user_level, updated_at
            self._error = ""
            log.info("WaniKani: pobrano stan %d kanji (poziom %s).", len(kanji), user_level)
        except Exception as exc:  # noqa: BLE001
            self._error = str(exc)
            log.warning("WaniKani: nie udało się pobrać postępu: %s", exc)
        finally:
            self._refreshing = False

    # --- cache na dysku ---

    def _load(self) -> None:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            self._kanji = {
                # status liczymy na nowo z etapu - cache z wcześniejszych wersji
                # mógł mieć inną zasadę "znasz"
                ch: KanjiProgress(
                    ch, level,
                    "locked" if status == "locked" or stage is None else _status_for_stage(stage),
                    stage,
                )
                for ch, (level, status, stage) in raw["kanji"].items()
            }
            self._user_level = raw.get("user_level")
            self._updated_at = datetime.fromisoformat(raw["updated_at"])
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _save(self, kanji: dict[str, KanjiProgress], user_level: int | None, updated_at: datetime) -> None:
        payload = {
            "updated_at": updated_at.isoformat(),
            "user_level": user_level,
            "kanji": {ch: [kp.level, kp.status, kp.srs_stage] for ch, kp in kanji.items()},
        }
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self._path)
