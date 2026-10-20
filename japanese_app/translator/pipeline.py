"""Glowna logika tlumaczenia: pobiera subjects, tlumaczy DeepL z kontekstem,
zapisuje study_materials z roznymi strategiami merge/replace."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from tqdm import tqdm

from .cache import JsonCache, hash_key
from .deepl_client import DeepLClient, DeepLQuotaExceeded
from .wanikani import WaniKaniClient

log = logging.getLogger(__name__)

WANIKANI_NOTE_MAX = 500
WANIKANI_SYNONYM_MAX = 64
WANIKANI_SYNONYMS_MAX_COUNT = 8

Mode = Literal["replace", "add", "update", "check"]
SynonymStrategy = Literal["merge", "replace", "only_if_empty"]
NoteStrategy = Literal["replace", "only_if_empty", "append"]
Action = Literal["created", "updated", "skipped", "error", "dry_run"]

# Pseudo-tagi WaniKani - potrzebne DeepL-owi (tag_handling=xml), ale notatki
# w WaniKani to zwykly tekst, wiec po tlumaczeniu je zdejmujemy.
_WK_MARKUP_RE = re.compile(r"</?(?:radical|kanji|vocabulary|meaning|reading|ja)>")


def _strip_wk_markup(text: str) -> str:
    return _WK_MARKUP_RE.sub("", text)


# Czytelne opisy parts_of_speech dla DeepL kontekstu.
PART_OF_SPEECH_LABELS = {
    "noun": "noun (rzeczownik)",
    "verb": "verb (czasownik)",
    "godan_verb": "godan verb (czasownik godan, I koniugacja)",
    "ichidan_verb": "ichidan verb (czasownik ichidan, II koniugacja)",
    "transitive_verb": "transitive verb (czasownik przechodni)",
    "intransitive_verb": "intransitive verb (czasownik nieprzechodni)",
    "i_adjective": "i-adjective (przymiotnik na -i)",
    "na_adjective": "na-adjective (przymiotnik na -na)",
    "no_adjective": "no-adjective (przymiotnik laczony przez no)",
    "adverb": "adverb (przyslowek)",
    "particle": "particle (partykula)",
    "expression": "expression / set phrase (wyrazenie)",
    "prefix": "prefix (przedrostek)",
    "suffix": "suffix (przyrostek)",
    "conjunction": "conjunction (spojnik)",
    "pronoun": "pronoun (zaimek)",
    "interjection": "interjection (wykrzyknienie)",
    "counter": "counter (klasyfikator licznikowy)",
    "numeral": "numeral (liczebnik)",
    "auxiliary_verb": "auxiliary verb (czasownik posilkowy)",
}


@dataclass
class TranslatedSubject:
    subject_id: int
    object_type: str
    characters: str
    level: int
    meaning_synonyms: list[str]
    meaning_note: str
    reading_note: str
    parts_of_speech: list[str] = field(default_factory=list)
    original_meanings_en: list[str] = field(default_factory=list)

    @property
    def fingerprint(self) -> str:
        return hash_key(
            str(self.subject_id),
            "|".join(self.meaning_synonyms),
            self.meaning_note,
            self.reading_note,
        )


@dataclass
class SubjectResult:
    """Co stalo sie z jednym subjectem - do raportu i UI."""

    subject_id: int
    object_type: str
    characters: str
    level: int
    action: Action
    reason: str = ""
    diff: dict[str, Any] = field(default_factory=dict)


def _build_subject_context_prefix(
    object_type: str,
    characters: str,
    parts_of_speech: list[str],
    readings: list[str],
) -> str:
    """Wspolny opis lematu (bez konkretnego glossu) - do kontekstu DeepL."""
    parts: list[str] = []

    if object_type == "kanji":
        parts.append(
            f"WaniKani English gloss for Japanese kanji '{characters}' "
            "(single dictionary sense) will be translated to Polish."
        )
    elif object_type == "radical":
        parts.append(
            f"WaniKani English gloss for Japanese radical '{characters}' "
            "(mnemonic component) will be translated to Polish."
        )
    elif object_type == "vocabulary":
        parts.append(
            f"WaniKani English gloss for Japanese vocabulary '{characters}' "
            "will be translated to Polish."
        )
    elif object_type == "kana_vocabulary":
        parts.append(
            f"WaniKani English gloss for Japanese kana word '{characters}' "
            "will be translated to Polish."
        )
    else:
        parts.append("WaniKani English gloss for a Japanese study item → Polish.")

    if parts_of_speech:
        labels = [PART_OF_SPEECH_LABELS.get(p, p) for p in parts_of_speech]
        parts.append(f"WaniKani tags part of speech as: {', '.join(labels)}.")

    if readings:
        parts.append(f"Reading(s): {', '.join(readings[:3])}.")

    return " ".join(parts)


def _build_single_meaning_context(
    object_type: str,
    characters: str,
    parts_of_speech: list[str],
    readings: list[str],
    all_meanings_en: list[str],
    this_gloss_en: str,
) -> str:
    """Kontekst dla JEDNEGO angielskiego glossu - wymusza zgodnosc czesci mowy po polsku."""
    base = _build_subject_context_prefix(
        object_type, characters, parts_of_speech, readings
    )
    siblings = [m for m in all_meanings_en if m and m != this_gloss_en][:7]
    sib = f" Other English senses for the same item: {', '.join(siblings)}." if siblings else ""

    rules = (
        "CRITICAL: Output exactly ONE Polish dictionary headword or very short phrase. "
        "Match English part of speech: "
        "If the English gloss is a verb (base form: go, eat, annoy, run) → Polish infinitive "
        "(bezokolicznik), e.g. annoy → irytować, NOT irytacja. "
        "If it is an adjective (annoying, big, blue) or WaniKani marks i/na-adjective → Polish adjective "
        "in masculine singular dictionary form (np. irytujący, duży). "
        "If it is a noun → Polish noun (correct gender when obvious). "
        "If it is an adverb → Polish adverb. "
        "Use natural Polish with proper diacritics (ą ę ł ó ś ć ń ż ź). "
        "Do not explain; no English in output."
    )
    return f"{base}{sib} The gloss to translate (English only): «{this_gloss_en}». {rules}"


class TranslationPipeline:
    def __init__(
        self,
        wk: WaniKaniClient,
        deepl: DeepLClient,
        applied_cache: JsonCache,
    ):
        self.wk = wk
        self.deepl = deepl
        self.applied = applied_cache

    @staticmethod
    def _join_explanation(*parts: str | None) -> str:
        return "\n\n".join(p.strip() for p in parts if p and p.strip())

    @staticmethod
    def _truncate(text: str, limit: int) -> str:
        if len(text) <= limit:
            return text
        cut = text[: limit - 1].rstrip()
        return cut + "…"

    @staticmethod
    def _dedupe_keep_order(values: list[str], max_len: int) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for v in values:
            cleaned = v.strip()
            if not cleaned:
                continue
            cleaned = cleaned[:max_len].rstrip()
            key = cleaned.lower()
            if key in seen:
                continue
            seen.add(key)
            out.append(cleaned)
        return out

    @classmethod
    def _merge_synonyms(
        cls,
        existing: list[str],
        new: list[str],
        strategy: SynonymStrategy,
    ) -> list[str]:
        if strategy == "only_if_empty":
            if existing:
                return list(existing)[:WANIKANI_SYNONYMS_MAX_COUNT]
            base = new
        elif strategy == "replace":
            base = new
        else:  # merge
            base = list(existing) + [n for n in new if n not in existing]

        return cls._dedupe_keep_order(base, WANIKANI_SYNONYM_MAX)[:WANIKANI_SYNONYMS_MAX_COUNT]

    @classmethod
    def _merge_note(
        cls,
        existing: str,
        new: str,
        strategy: NoteStrategy,
    ) -> str:
        existing = (existing or "").strip()
        new = (new or "").strip()
        if not new:
            return existing
        if strategy == "only_if_empty":
            return existing if existing else cls._truncate(new, WANIKANI_NOTE_MAX)
        if strategy == "append":
            if not existing:
                return cls._truncate(new, WANIKANI_NOTE_MAX)
            combined = f"{existing}\n\n--- auto ---\n{new}"
            return cls._truncate(combined, WANIKANI_NOTE_MAX)
        return cls._truncate(new, WANIKANI_NOTE_MAX)

    def translate_subject(
        self,
        subject: dict,
        *,
        synonyms: bool = True,
        meaning_note: bool = True,
        reading_note: bool = True,
    ) -> TranslatedSubject:
        """Tlumaczy wybrane czesci subjectu (pominiete czesci zostaja puste)."""
        sid: int = subject["id"]
        obj: str = subject["object"]
        data: dict[str, Any] = subject["data"]
        characters = data.get("characters") or data.get("slug") or ""
        level = int(data.get("level", 0))
        parts_of_speech = list(data.get("parts_of_speech") or [])
        readings = [r.get("reading", "") for r in data.get("readings", []) if r.get("reading")]

        meanings_en = [m["meaning"] for m in data.get("meanings", []) if m.get("meaning")]

        synonyms_pl: list[str] = []
        if synonyms and meanings_en:
            translated_meanings: list[str] = []
            for gloss in meanings_en:
                g = gloss.strip()
                if not g:
                    continue
                ctx = _build_single_meaning_context(
                    object_type=obj,
                    characters=characters,
                    parts_of_speech=parts_of_speech,
                    readings=readings,
                    all_meanings_en=meanings_en,
                    this_gloss_en=g,
                )
                translated_meanings.append(
                    self.deepl.translate_one(g, source_lang="EN", context=ctx)
                )
            synonyms_pl = self._dedupe_keep_order(
                translated_meanings, WANIKANI_SYNONYM_MAX
            )[:WANIKANI_SYNONYMS_MAX_COUNT]

        meaning_explanation_en = self._join_explanation(
            data.get("meaning_mnemonic"),
            data.get("meaning_hint"),
        )
        reading_explanation_en = self._join_explanation(
            data.get("reading_mnemonic"),
            data.get("reading_hint"),
        )

        notes_context = (
            f"Memorization mnemonic for Japanese {obj} '{characters}' (WaniKani). "
            "Translate to natural Polish for a learner. Keep XML tags and Japanese text inside tags unchanged. "
            "Use correct Polish diacritics (ą ę ł ó ś ć ń ż ź). "
            "Prefer everyday wording; verbs as infinitives or natural phrasing matching the English sense."
        )

        def translate_note(text_en: str) -> str:
            translated = self.deepl.translate_one(
                text_en,
                source_lang="EN",
                tag_handling="xml",
                context=notes_context,
            )
            return self._truncate(_strip_wk_markup(translated), WANIKANI_NOTE_MAX)

        meaning_note_pl = ""
        reading_note_pl = ""
        if meaning_note and meaning_explanation_en:
            meaning_note_pl = translate_note(meaning_explanation_en)
        if reading_note and reading_explanation_en and obj != "radical":
            reading_note_pl = translate_note(reading_explanation_en)

        return TranslatedSubject(
            subject_id=sid,
            object_type=obj,
            characters=characters,
            level=level,
            meaning_synonyms=synonyms_pl,
            meaning_note=meaning_note_pl,
            reading_note=reading_note_pl,
            parts_of_speech=parts_of_speech,
            original_meanings_en=meanings_en,
        )

    def _build_payload(
        self,
        translated: TranslatedSubject,
        existing: dict | None,
        update_synonyms: bool,
        update_meaning_note: bool,
        update_reading_note: bool,
        synonym_strategy: SynonymStrategy,
        note_strategy: NoteStrategy,
    ) -> tuple[dict, dict]:
        """Zwraca (kwargs do API, diff dla raportu)."""
        existing_data = (existing or {}).get("data", {}) if existing else {}
        existing_synonyms = existing_data.get("meaning_synonyms") or []
        existing_meaning_note = existing_data.get("meaning_note") or ""
        existing_reading_note = existing_data.get("reading_note") or ""

        kwargs: dict[str, Any] = {}
        diff: dict[str, Any] = {}

        if update_synonyms and translated.meaning_synonyms:
            merged = self._merge_synonyms(
                existing_synonyms, translated.meaning_synonyms, synonym_strategy
            )
            if merged != existing_synonyms:
                kwargs["meaning_synonyms"] = merged
                diff["meaning_synonyms"] = {
                    "before": existing_synonyms,
                    "after": merged,
                }

        if update_meaning_note and translated.meaning_note:
            new_note = self._merge_note(
                existing_meaning_note, translated.meaning_note, note_strategy
            )
            if new_note != existing_meaning_note:
                kwargs["meaning_note"] = new_note
                diff["meaning_note"] = {
                    "before_len": len(existing_meaning_note),
                    "after_len": len(new_note),
                }

        if (
            update_reading_note
            and translated.reading_note
            and translated.object_type != "radical"
        ):
            new_note = self._merge_note(
                existing_reading_note, translated.reading_note, note_strategy
            )
            if new_note != existing_reading_note:
                kwargs["reading_note"] = new_note
                diff["reading_note"] = {
                    "before_len": len(existing_reading_note),
                    "after_len": len(new_note),
                }

        return kwargs, diff

    def _check_deepl_quota(self) -> None:
        """Loguje zuzycie DeepL i przerywa od razu, gdy limit jest wyczerpany."""
        try:
            usage = self.deepl.usage()
        except Exception as exc:  # noqa: BLE001
            log.warning("Nie udalo sie odczytac zuzycia DeepL: %s", exc)
            return
        used = usage.get("character_count", 0)
        limit = usage.get("character_limit", 0)
        log.info("DeepL: zuzyte %s / %s znakow w tym miesiacu.", f"{used:,}", f"{limit:,}")
        if limit and used >= limit:
            raise DeepLQuotaExceeded("DeepL: miesieczny limit znakow juz wyczerpany")

    @staticmethod
    def _parts_to_translate(
        existing: dict | None,
        object_type: str,
        *,
        update_synonyms: bool,
        update_meaning_note: bool,
        update_reading_note: bool,
        synonym_strategy: SynonymStrategy,
        note_strategy: NoteStrategy,
    ) -> tuple[bool, bool, bool]:
        """Ktore czesci warto tlumaczyc - przy 'only_if_empty' nie placimy za
        tlumaczenie czegos, co i tak nie zostaloby zapisane."""
        data = (existing or {}).get("data", {})
        has_synonyms = bool(data.get("meaning_synonyms"))
        has_meaning_note = bool((data.get("meaning_note") or "").strip())
        has_reading_note = bool((data.get("reading_note") or "").strip())
        keep_notes = note_strategy == "only_if_empty"
        return (
            update_synonyms and not (synonym_strategy == "only_if_empty" and has_synonyms),
            update_meaning_note and not (keep_notes and has_meaning_note),
            update_reading_note
            and object_type != "radical"
            and not (keep_notes and has_reading_note),
        )

    def run(
        self,
        types: tuple[str, ...],
        levels: list[int] | None,
        ids: list[int] | None,
        skip_unchanged: bool = True,
        dry_run: bool = False,
        update_synonyms: bool = True,
        update_meaning_note: bool = True,
        update_reading_note: bool = True,
        limit: int | None = None,
        mode: Mode = "replace",
        synonym_strategy: SynonymStrategy = "merge",
        note_strategy: NoteStrategy = "only_if_empty",
    ) -> dict[str, Any]:
        self._check_deepl_quota()

        log.info("Pobieram liste subjects z WaniKani...")
        subjects = [
            s
            for s in self.wk.iter_subjects(types=types, levels=levels, ids=ids)
            if not s.get("data", {}).get("hidden_at")  # wycofane z WaniKani
        ]
        if limit:
            subjects = subjects[:limit]
        log.info("Pobrano %d obiektow do tlumaczenia.", len(subjects))

        log.info("Pobieram istniejace study_materials...")
        existing_materials: dict[int, dict] = {}
        for m in self.wk.iter_study_materials():
            existing_materials[m["data"]["subject_id"]] = m
        log.info("Konto ma %d istniejacych study_materials.", len(existing_materials))

        results: list[SubjectResult] = []
        stats = {"created": 0, "updated": 0, "skipped": 0, "errors": 0, "dry_run": 0}

        for subject in tqdm(subjects, desc="Tlumaczenie", unit="obj"):
            sid = subject["id"]
            data_for_log = subject.get("data", {})
            char = data_for_log.get("characters") or data_for_log.get("slug") or "?"
            obj = subject.get("object", "?")
            level = int(data_for_log.get("level", 0))

            existing = existing_materials.get(sid)

            if mode == "add" and existing:
                stats["skipped"] += 1
                results.append(
                    SubjectResult(sid, obj, char, level, "skipped", "tryb add - juz istnieje")
                )
                log.info("[SKIP] %s (%s, lvl %s) - juz istnieje (tryb=add)", char, obj, level)
                continue
            if mode == "update" and not existing:
                stats["skipped"] += 1
                results.append(
                    SubjectResult(sid, obj, char, level, "skipped", "tryb update - brak study_material")
                )
                log.info("[SKIP] %s (%s, lvl %s) - brak study_material (tryb=update)", char, obj, level)
                continue

            need_syn, need_mnote, need_rnote = self._parts_to_translate(
                existing,
                obj,
                update_synonyms=update_synonyms,
                update_meaning_note=update_meaning_note,
                update_reading_note=update_reading_note,
                synonym_strategy=synonym_strategy,
                note_strategy=note_strategy,
            )
            if not (need_syn or need_mnote or need_rnote):
                stats["skipped"] += 1
                results.append(
                    SubjectResult(sid, obj, char, level, "skipped", "wszystko juz wypelnione")
                )
                log.info("[SKIP] %s (%s, lvl %s) - wszystko juz wypelnione", char, obj, level)
                continue

            try:
                translated = self.translate_subject(
                    subject,
                    synonyms=need_syn,
                    meaning_note=need_mnote,
                    reading_note=need_rnote,
                )
            except DeepLQuotaExceeded:
                raise
            except Exception as exc:  # noqa: BLE001
                log.error("[ERR ] %s (%s, lvl %s) - tlumaczenie: %s", char, obj, level, exc)
                stats["errors"] += 1
                results.append(
                    SubjectResult(sid, obj, char, level, "error", f"tlumaczenie: {exc}")
                )
                continue

            kwargs, diff = self._build_payload(
                translated,
                existing,
                update_synonyms=update_synonyms,
                update_meaning_note=update_meaning_note,
                update_reading_note=update_reading_note,
                synonym_strategy=synonym_strategy,
                note_strategy=note_strategy,
            )

            if not kwargs:
                stats["skipped"] += 1
                results.append(
                    SubjectResult(sid, obj, char, level, "skipped", "brak zmian")
                )
                log.info("[SKIP] %s (%s, lvl %s) - brak zmian", char, obj, level)
                continue

            if skip_unchanged:
                last = self.applied.get(str(sid))
                if last and last.get("fingerprint") == translated.fingerprint:
                    stats["skipped"] += 1
                    results.append(
                        SubjectResult(sid, obj, char, level, "skipped", "fingerprint w cache")
                    )
                    continue

            if mode == "check" or dry_run:
                stats["dry_run"] += 1
                results.append(
                    SubjectResult(sid, obj, char, level, "dry_run", "podglad", diff)
                )
                log.info(
                    "[DRY ] %s (%s, lvl %s) | diff=%s",
                    char,
                    obj,
                    level,
                    _summarize_diff(diff),
                )
                continue

            try:
                _, action = self.wk.upsert_study_material(
                    subject_id=sid,
                    existing=existing,
                    **kwargs,
                )
            except Exception as exc:  # noqa: BLE001
                log.error("[ERR ] %s (%s, lvl %s) - zapis WK: %s", char, obj, level, exc)
                stats["errors"] += 1
                results.append(
                    SubjectResult(sid, obj, char, level, "error", f"zapis WK: {exc}")
                )
                continue

            if action == "created":
                stats["created"] += 1
                results.append(SubjectResult(sid, obj, char, level, "created", "POST", diff))
                log.info(
                    "[ADD ] %s (%s, lvl %s) | %s",
                    char,
                    obj,
                    level,
                    _summarize_diff(diff),
                )
            elif action == "updated":
                stats["updated"] += 1
                results.append(SubjectResult(sid, obj, char, level, "updated", "PUT", diff))
                log.info(
                    "[UPD ] %s (%s, lvl %s) | %s",
                    char,
                    obj,
                    level,
                    _summarize_diff(diff),
                )

            self.applied.set(
                str(sid),
                {
                    "fingerprint": translated.fingerprint,
                    "characters": translated.characters,
                    "object": translated.object_type,
                },
            )
            self.applied.flush()

        summary = _summarize_results(results)
        for line in _format_summary_lines(stats, summary):
            log.info(line)

        return {
            "stats": stats,
            "results": [r.__dict__ for r in results],
            "added_chars": summary["added_chars"],
            "updated_chars": summary["updated_chars"],
            "skipped_chars": summary["skipped_chars"],
            "error_chars": summary["error_chars"],
            "dry_run_chars": summary["dry_run_chars"],
        }


def _summarize_diff(diff: dict[str, Any]) -> str:
    parts: list[str] = []
    if "meaning_synonyms" in diff:
        before = diff["meaning_synonyms"]["before"]
        after = diff["meaning_synonyms"]["after"]
        parts.append(f"synonyms: {len(before)}->{len(after)} ({', '.join(after[:5])})")
    if "meaning_note" in diff:
        d = diff["meaning_note"]
        parts.append(f"mnote: {d['before_len']}->{d['after_len']} zn.")
    if "reading_note" in diff:
        d = diff["reading_note"]
        parts.append(f"rnote: {d['before_len']}->{d['after_len']} zn.")
    return " | ".join(parts) if parts else "(no diff)"


def _summarize_results(results: list[SubjectResult]) -> dict[str, list[str]]:
    out = {
        "added_chars": [],
        "updated_chars": [],
        "skipped_chars": [],
        "error_chars": [],
        "dry_run_chars": [],
    }
    for r in results:
        if r.action == "created":
            out["added_chars"].append(r.characters)
        elif r.action == "updated":
            out["updated_chars"].append(r.characters)
        elif r.action == "skipped":
            out["skipped_chars"].append(r.characters)
        elif r.action == "error":
            out["error_chars"].append(r.characters)
        elif r.action == "dry_run":
            out["dry_run_chars"].append(r.characters)
    return out


def _format_summary_lines(stats: dict[str, int], summary: dict[str, list[str]]) -> list[str]:
    lines: list[str] = ["", "=" * 60, "PODSUMOWANIE TLUMACZENIA", "=" * 60]
    lines.append(
        f"Created: {stats['created']}  Updated: {stats['updated']}  "
        f"Skipped: {stats['skipped']}  Errors: {stats['errors']}  "
        f"Dry-run: {stats['dry_run']}"
    )
    lines.append("")
    if summary["added_chars"]:
        lines.append(f"ADDED ({len(summary['added_chars'])}): {' '.join(summary['added_chars'])}")
    if summary["updated_chars"]:
        lines.append(f"UPDATED ({len(summary['updated_chars'])}): {' '.join(summary['updated_chars'])}")
    if summary["skipped_chars"]:
        lines.append(f"SKIPPED ({len(summary['skipped_chars'])}): {' '.join(summary['skipped_chars'][:50])}")
    if summary["error_chars"]:
        lines.append(f"ERRORS  ({len(summary['error_chars'])}): {' '.join(summary['error_chars'])}")
    if summary["dry_run_chars"]:
        lines.append(f"DRY-RUN ({len(summary['dry_run_chars'])}): {' '.join(summary['dry_run_chars'][:50])}")
    lines.append("=" * 60)
    return lines


def build_pipeline(wk_token: str, deepl: DeepLClient, data_dir: Path) -> TranslationPipeline:
    """`data_dir` trzyma applied.json (fingerprinty juz wyslanych elementow)."""
    data_dir.mkdir(parents=True, exist_ok=True)
    return TranslationPipeline(
        wk=WaniKaniClient(token=wk_token),
        deepl=deepl,
        applied_cache=JsonCache(data_dir / "applied.json"),
    )
