"""Wszystkie HTTP routy aplikacji."""
from __future__ import annotations

from flask import (
    Flask,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

from ..config import JLPT_LEVELS
from ..grammar import GrammarService
from ..grammar_runner import GrammarRunner
from ..jisho import JishoClient, polish_jisho_search_entries, polish_kanjiapi_meanings
from ..kanji import KanjiService
from ..translator import parse_levels
from ..translator_runner import TranslatorRunner


def _grammar() -> GrammarService:
    return current_app.config["GRAMMAR"]


def _kanji() -> KanjiService:
    return current_app.config["KANJI"]


def _jisho() -> JishoClient:
    return current_app.config["JISHO"]


def _runner() -> TranslatorRunner:
    return current_app.config["TRANSLATOR"]


def _grammar_runner() -> GrammarRunner:
    return current_app.config["GRAMMAR_RUNNER"]


def _validate_level(level: str) -> str:
    upper = level.upper()
    if upper not in JLPT_LEVELS:
        abort(404)
    return upper


def register_routes(app: Flask) -> None:
    @app.route("/")
    def home():
        grammar_stats = _grammar().stats()
        kanji_counts = {lvl: len(_kanji().list_for_level(lvl)) for lvl in JLPT_LEVELS}
        return render_template(
            "index.html",
            grammar_stats=grammar_stats,
            kanji_counts=kanji_counts,
        )

    @app.route("/jlpt/<level>")
    def jlpt_overview(level: str):
        level = _validate_level(level)
        grammar = _grammar().by_level(level)
        kanji_list = _kanji().list_for_level(level)
        return render_template(
            "jlpt_overview.html",
            level=level,
            grammar=grammar,
            kanji_list=kanji_list,
        )

    @app.route("/jlpt/<level>/kanji")
    def kanji_list(level: str):
        level = _validate_level(level)
        kanji = _kanji().list_for_level(level)
        return render_template("kanji_list.html", level=level, kanji=kanji)

    @app.route("/kanji/<path:character>")
    def kanji_detail(character: str):
        details = _kanji().details(character)
        deepl = current_app.config.get("DEEPL")
        if details and deepl:
            en = details.get("meanings")
            if isinstance(en, list) and en:
                details = {
                    **details,
                    "meanings_pl": polish_kanjiapi_meanings(en, character, deepl),
                }
        examples = _jisho().example_words_with(character, limit=8, deepl=deepl)
        return render_template(
            "kanji_detail.html",
            character=character,
            details=details,
            examples=examples,
        )

    @app.route("/jlpt/<level>/grammar")
    def grammar_list(level: str):
        level = _validate_level(level)
        grammar = _grammar().by_level(level)
        return render_template("grammar_list.html", level=level, grammar=grammar)

    @app.route("/jlpt/<level>/grammar/<path:point_id>")
    def grammar_detail(level: str, point_id: str):
        level = _validate_level(level)
        point = _grammar().get(level, point_id)
        if not point:
            abort(404)
        return render_template("grammar_detail.html", level=level, point=point)

    @app.route("/search")
    def search():
        query = request.args.get("q", "").strip()
        level = request.args.get("level", "").strip().upper() or None
        if level and level not in JLPT_LEVELS:
            level = None
        grammar_results = _grammar().search(query, level=level) if query else []
        jisho_results: list = []
        if query:
            try:
                jisho_results = _jisho().search(query, limit=15)
                deepl = current_app.config.get("DEEPL")
                if deepl and jisho_results:
                    polish_jisho_search_entries(jisho_results, deepl)
            except Exception:  # noqa: BLE001
                jisho_results = []
        return render_template(
            "search.html",
            query=query,
            level=level,
            grammar_results=grammar_results,
            jisho_results=jisho_results,
        )

    @app.route("/translator", methods=["GET", "POST"])
    def translator():
        cfg = current_app.config["CFG"]
        runner = _runner()
        if request.method == "POST":
            if not cfg.translator_enabled:
                flash(
                    "Brakuje WANIKANI_API_TOKEN lub DEEPL_API_KEY w .env",
                    "error",
                )
                return redirect(url_for("translator"))
            try:
                levels = parse_levels(request.form.get("levels", ""))
            except ValueError as exc:
                flash(f"Bledny zapis poziomow: {exc}", "error")
                return redirect(url_for("translator"))

            types_raw = request.form.getlist("types") or [
                "radical",
                "kanji",
                "vocabulary",
                "kana_vocabulary",
            ]
            mode = request.form.get("mode", "replace")
            if mode not in ("replace", "add", "update", "check"):
                mode = "replace"
            syn_strategy = request.form.get("synonym_strategy", "merge")
            if syn_strategy not in ("merge", "replace", "only_if_empty"):
                syn_strategy = "merge"
            note_strategy = request.form.get("note_strategy", "only_if_empty")
            if note_strategy not in ("replace", "only_if_empty", "append"):
                note_strategy = "only_if_empty"

            try:
                job = runner.submit(
                    levels=levels,
                    types=tuple(types_raw),
                    update_synonyms=request.form.get("synonyms") == "on",
                    update_meaning_note=request.form.get("meaning_note") == "on",
                    update_reading_note=request.form.get("reading_note") == "on",
                    dry_run=request.form.get("dry_run") == "on",
                    force=request.form.get("force") == "on",
                    limit=_parse_int(request.form.get("limit", "")),
                    mode=mode,
                    synonym_strategy=syn_strategy,
                    note_strategy=note_strategy,
                )
            except RuntimeError as exc:
                flash(str(exc), "error")
                return redirect(url_for("translator"))
            return redirect(url_for("translator_job", job_id=job.id))

        last_job = runner.last_job
        return render_template(
            "translator.html",
            translator_enabled=cfg.translator_enabled,
            target_lang=cfg.target_lang,
            last_job=last_job,
        )

    @app.route("/translator/jobs/<job_id>")
    def translator_job(job_id: str):
        job = _runner().get(job_id)
        if not job:
            abort(404)
        return render_template("translator_job.html", job=job)

    @app.route("/api/translator/jobs/<job_id>")
    def translator_job_api(job_id: str):
        job = _runner().get(job_id)
        if not job:
            return jsonify({"error": "not_found"}), 404
        return jsonify(job.public_state())

    @app.route("/grammar/import", methods=["GET", "POST"])
    def grammar_import():
        cfg = current_app.config["CFG"]
        runner = _grammar_runner()
        if request.method == "POST":
            raw_levels = request.form.getlist("levels") or list(JLPT_LEVELS)
            levels = [l for l in raw_levels if l in JLPT_LEVELS] or list(JLPT_LEVELS)
            limit = _parse_int(request.form.get("limit", "")) or 0
            details = request.form.get("details") == "on"
            overwrite = request.form.get("overwrite") == "on"
            no_translate = request.form.get("no_translate") == "on"
            try:
                job = runner.submit(
                    levels=levels,
                    limit=limit,
                    details=details,
                    overwrite=overwrite,
                    no_translate=no_translate,
                )
            except RuntimeError as exc:
                flash(str(exc), "error")
                return redirect(url_for("grammar_import"))
            return redirect(url_for("grammar_import_job", job_id=job.id))

        last_job = runner.last_job
        return render_template(
            "grammar_import.html",
            deepl_enabled=bool(cfg.deepl_key),
            target_lang=cfg.target_lang,
            last_job=last_job,
            stats=_grammar().stats(),
        )

    @app.route("/grammar/import/jobs/<job_id>")
    def grammar_import_job(job_id: str):
        job = _grammar_runner().get(job_id)
        if not job:
            abort(404)
        return render_template("grammar_import_job.html", job=job)

    @app.route("/api/grammar/import/jobs/<job_id>")
    def grammar_import_job_api(job_id: str):
        job = _grammar_runner().get(job_id)
        if not job:
            return jsonify({"error": "not_found"}), 404
        return jsonify(job.public_state())

    @app.route("/grammar/reload", methods=["POST"])
    def grammar_reload():
        """Po imporcie - czysci cache GrammarService zeby zobaczyc nowe wpisy."""
        gs: GrammarService = current_app.config["GRAMMAR"]
        gs.reload()
        flash("Gramatyka przeladowana z dysku.", "info")
        return redirect(url_for("grammar_import"))


def _parse_int(value: str) -> int | None:
    value = value.strip()
    if not value:
        return None
    try:
        n = int(value)
    except ValueError:
        return None
    return n if n > 0 else None
