"""Uruchamia TranslationPipeline w tle, wystawia status i logi do UI."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import Config
from .jobs import BackgroundJob, JobRunner
from .translator import DeepLClient, build_pipeline
from .translator.pipeline import SubjectResult


@dataclass(kw_only=True)
class TranslationJob(BackgroundJob):
    levels: list[int] | None
    types: tuple[str, ...]
    update_synonyms: bool
    update_meaning_note: bool
    update_reading_note: bool
    dry_run: bool
    force: bool
    limit: int | None
    mode: str = "replace"
    synonym_strategy: str = "merge"
    note_strategy: str = "only_if_empty"
    stats: dict[str, int] = field(default_factory=dict)
    added_chars: list[str] = field(default_factory=list)
    updated_chars: list[str] = field(default_factory=list)
    skipped_chars: list[str] = field(default_factory=list)
    error_chars: list[str] = field(default_factory=list)
    dry_run_chars: list[str] = field(default_factory=list)
    progress_done: int = 0
    progress_total: int = 0
    # Wyniki per element na żywo (znak, polskie znaczenia, notatki, status).
    items: list[dict[str, Any]] = field(default_factory=list)

    def add_item(self, result: SubjectResult, done: int, total: int) -> None:
        self.items.append(
            {
                "chars": result.characters,
                "type": result.object_type,
                "level": result.level,
                "action": result.action,
                "reason": result.reason,
                "synonyms": result.synonyms,
                "meaning_note": result.meaning_note,
                "reading_note": result.reading_note,
            }
        )
        self.progress_done, self.progress_total = done, total

    def public_state(self, items_since: int = 0) -> dict[str, Any]:
        """`items_since` - UI dociąga tylko nowe wiersze tabeli wyników."""
        return {
            **super().public_state(),
            "progress": {"done": self.progress_done, "total": self.progress_total},
            "items_since": items_since,
            "items": self.items[items_since:],
            "levels": self.levels,
            "types": list(self.types),
            "dry_run": self.dry_run,
            "force": self.force,
            "mode": self.mode,
            "synonym_strategy": self.synonym_strategy,
            "note_strategy": self.note_strategy,
            "stats": self.stats,
            "added_chars": self.added_chars,
            "updated_chars": self.updated_chars,
            "skipped_chars": self.skipped_chars[:200],
            "error_chars": self.error_chars,
            "dry_run_chars": self.dry_run_chars[:200],
        }


class TranslatorRunner(JobRunner[TranslationJob]):
    busy_message = "Translator już pracuje. Poczekaj na zakończenie bieżącego zadania."
    logger_names = ("japanese_app.translator",)

    def __init__(self, cfg: Config, data_dir: Path, deepl: DeepLClient | None):
        super().__init__()
        self._cfg = cfg
        self._data_dir = data_dir
        self._deepl = deepl

    def submit(self, **options: Any) -> TranslationJob:
        return self._start(TranslationJob(**options))

    def _execute(self, job: TranslationJob) -> None:
        job.add_log(
            "INFO",
            f"Start zadania {job.id} (mode={job.mode}, syn={job.synonym_strategy}, "
            f"note={job.note_strategy})",
        )
        if not self._cfg.translator_enabled or self._deepl is None:
            raise RuntimeError("Brakuje WANIKANI_API_TOKEN lub DEEPL_API_KEY w .env")

        pipeline = build_pipeline(self._cfg.wanikani_token, self._deepl, self._data_dir)
        result = pipeline.run(
            types=job.types,
            levels=job.levels,
            ids=None,
            skip_unchanged=not job.force,
            dry_run=job.dry_run,
            update_synonyms=job.update_synonyms,
            update_meaning_note=job.update_meaning_note,
            update_reading_note=job.update_reading_note,
            limit=job.limit,
            mode=job.mode,  # type: ignore[arg-type]
            synonym_strategy=job.synonym_strategy,  # type: ignore[arg-type]
            note_strategy=job.note_strategy,  # type: ignore[arg-type]
            on_result=job.add_item,
        )
        job.stats = result.get("stats", {})
        job.added_chars = result.get("added_chars", [])
        job.updated_chars = result.get("updated_chars", [])
        job.skipped_chars = result.get("skipped_chars", [])
        job.error_chars = result.get("error_chars", [])
        job.dry_run_chars = result.get("dry_run_chars", [])
        job.add_log("INFO", f"Zakończono. {job.stats}")
