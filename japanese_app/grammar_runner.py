"""Uruchamia BunproImporter w tle, wystawia status i logi do UI."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import JLPT_LEVELS
from .grammar import GrammarService
from .grammar_importer import BunproImporter, collect_points, merge_into_grammar_files
from .jobs import BackgroundJob, JobRunner
from .translator.deepl_client import DeepLClient


@dataclass(kw_only=True)
class GrammarJob(BackgroundJob):
    levels: list[str]
    limit: int
    details: bool
    overwrite: bool
    no_translate: bool
    stats: dict[str, int] = field(default_factory=dict)
    counts_by_level: dict[str, int] = field(default_factory=dict)

    def public_state(self) -> dict[str, Any]:
        return {
            **super().public_state(),
            "levels": self.levels,
            "limit": self.limit,
            "details": self.details,
            "overwrite": self.overwrite,
            "no_translate": self.no_translate,
            "stats": self.stats,
            "counts_by_level": self.counts_by_level,
        }


class GrammarRunner(JobRunner[GrammarJob]):
    busy_message = "Importer już pracuje. Poczekaj na zakończenie bieżącego zadania."
    logger_names = ("japanese_app.grammar_importer",)

    def __init__(
        self,
        grammar_dir: Path,
        deepl: DeepLClient | None,
        grammar_service: GrammarService | None = None,
    ):
        super().__init__()
        self._grammar_dir = grammar_dir
        self._deepl = deepl
        self._grammar_service = grammar_service

    def submit(
        self,
        levels: list[str],
        limit: int = 0,
        details: bool = False,
        overwrite: bool = False,
        no_translate: bool = False,
    ) -> GrammarJob:
        job = GrammarJob(
            levels=[lvl for lvl in levels if lvl in JLPT_LEVELS] or list(JLPT_LEVELS),
            limit=max(0, int(limit or 0)),
            details=details,
            overwrite=overwrite,
            no_translate=no_translate,
        )
        return self._start(job)

    def _execute(self, job: GrammarJob) -> None:
        job.add_log(
            "INFO",
            f"Start importera Bunpro (levels={','.join(job.levels)}, "
            f"details={job.details}, no_translate={job.no_translate}, "
            f"overwrite={job.overwrite}, limit={job.limit})",
        )
        if not job.no_translate and self._deepl is None:
            raise RuntimeError(
                "Brak DEEPL_API_KEY w .env. Zaznacz 'bez tłumaczenia' albo uzupełnij klucz."
            )

        importer = BunproImporter(deepl=self._deepl, request_delay_s=1.0)
        points = collect_points(
            importer,
            job.levels,
            limit=job.limit,
            details=job.details,
            translate=not job.no_translate,
        )

        stats = merge_into_grammar_files(points, self._grammar_dir, overwrite=job.overwrite)
        job.stats = stats

        counts: dict[str, int] = {}
        for p in points:
            counts[p.level] = counts.get(p.level, 0) + 1
        job.counts_by_level = counts

        job.add_log(
            "INFO",
            f"Zakończono. Added: {stats['added']}, Updated: {stats['updated']}, "
            f"Kept: {stats['kept']}",
        )
        if self._grammar_service is not None:
            self._grammar_service.reload()
            job.add_log("INFO", "GrammarService: cache wyczyszczony, nowe wpisy widoczne.")
