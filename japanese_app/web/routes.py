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
    session,
    url_for,
)

from ..config import JLPT_LEVELS
from ..furigana import has_japanese
from ..grammar import TIER_EXACT, TIER_MEANING, TIER_PATTERN, GrammarService
from ..grammar_importer import GRAMMAR_GLOSSARY, translate_for_view
from ..grammar_runner import GrammarRunner
from ..jisho import JishoClient, polish_jisho_search_entries, polish_kanjiapi_meanings
from ..kanji import KanjiService
from ..progress.collector import SnapshotCollector
from ..progress.dashboard import build_dashboard
from ..recommend import (
    MODE_SENTENCES,
    READABILITY_MODES,
    Recommendations,
    readability_by_id,
    recommend,
)
from ..reviews import build_question, kanji_answer
from ..romaji import ROMAJI_TABLE, to_hiragana
from ..srs import GrammarSrs
from ..translator import parse_levels
from ..translator_runner import TranslatorRunner
from ..wk_progress import WaniKaniProgress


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


def _wk() -> WaniKaniProgress:
    return current_app.config["WK_PROGRESS"]


def _srs() -> GrammarSrs:
    return current_app.config["SRS"]


def _snapshots() -> SnapshotCollector:
    return current_app.config["SNAPSHOTS"]


def _plan() -> Recommendations | None:
    return recommend(_grammar(), _kanji(), _wk(), readability_mode(), _srs().learned_ids())


def _point_translations(point) -> tuple[str, list[str], str]:
    """(objaśnienie, tłumaczenia zdań, błąd) - punkty Bunpro tłumaczone przy otwarciu (cache DeepL)."""
    explanation = point.explanation
    translations = [ex.pl for ex in point.examples]
    deepl = current_app.config.get("DEEPL")
    needs = (not explanation and point.explanation_en) or any(not ex.pl and ex.en for ex in point.examples)
    if deepl and needs:
        try:
            explanation, translations = translate_for_view(
                point, deepl, current_app.config["CFG"].speaker_gender
            )
        except Exception as exc:  # noqa: BLE001
            return explanation, translations, str(exc)
    return explanation, translations, ""


READABILITY_COOKIE = "czytelnosc"


def readability_mode() -> str:
    """Tryb czytelności gramatyki wybrany w "Moim planie" (ciasteczko)."""
    mode = request.cookies.get(READABILITY_COOKIE, MODE_SENTENCES)
    return mode if mode in READABILITY_MODES else MODE_SENTENCES


def _safe_next(default_endpoint: str = "home") -> str:
    """Adres powrotu z formularza - tylko ścieżki lokalne, bez przekierowań na inne domeny."""
    next_url = request.form.get("next", "")
    if not next_url.startswith("/") or next_url.startswith("//"):
        return url_for(default_endpoint)
    return next_url


def _validate_level(level: str) -> str:
    upper = level.upper()
    if upper not in JLPT_LEVELS:
        abort(404)
    return upper


def register_routes(app: Flask) -> None:
    @app.route("/")
    def home():
        grammar_stats = _grammar().stats()
        kanji_by_level = {lvl: _kanji().list_for_level(lvl) for lvl in JLPT_LEVELS}
        return render_template(
            "index.html",
            grammar_stats=grammar_stats,
            kanji_counts={lvl: len(k) for lvl, k in kanji_by_level.items()},
            kanji_summaries={lvl: _wk().summary(k) for lvl, k in kanji_by_level.items()},
            recs=_plan(),
            wk_state=_wk().public_state(),
            known_kanji=_wk().known_total(),
        )

    @app.route("/plan")
    def plan():
        return render_template(
            "plan.html", recs=_plan()
        )

    @app.route("/plan/tryb/<mode>", methods=["POST"])
    def set_readability_mode(mode: str):
        response = redirect(_safe_next("plan"))
        if mode in READABILITY_MODES:
            response.set_cookie(READABILITY_COOKIE, mode, max_age=365 * 86400, samesite="Lax")
        return response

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
            kanji_summary=_wk().summary(kanji_list),
        )

    @app.route("/jlpt/<level>/kanji")
    def kanji_list(level: str):
        level = _validate_level(level)
        kanji = _kanji().list_for_level(level)
        return render_template(
            "kanji_list.html",
            level=level,
            kanji=kanji,
            kanji_summary=_wk().summary(kanji),
        )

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
            wk_kanji=_wk().get(character),
            jlpt_level=_kanji().jlpt_level(character),
        )

    @app.route("/jlpt/<level>/grammar")
    def grammar_list(level: str):
        level = _validate_level(level)
        grammar = _grammar().by_level(level)
        return render_template(
            "grammar_list.html",
            level=level,
            grammar=grammar,
            groups=_grammar().grouped(level),
            lesson_names=_lesson_names(p.lesson for p in grammar),
            readability=readability_by_id(grammar, _wk(), readability_mode()),
            learned=_srs().learned_ids(),
        )

    @app.route("/jlpt/<level>/grammar/<path:point_id>")
    def grammar_detail(level: str, point_id: str):
        level = _validate_level(level)
        point = _grammar().get(level, point_id)
        if not point:
            abort(404)
        explanation, translations, translation_error = _point_translations(point)
        wk = _wk()
        examples = [
            (
                ex,
                wk.annotate(ex.jp, ex.kana),
                translations[i] or ex.en,
                bool(translations[i]),
            )
            for i, ex in enumerate(point.examples)
        ]
        prev_point, next_point, position, total = _grammar().neighbors(level, point_id)
        return render_template(
            "grammar_detail.html",
            level=level,
            point=point,
            prev_point=prev_point,
            next_point=next_point,
            lesson_names=_lesson_names([point.lesson]),
            srs_item=_srs().get(level, point.id),
            position=position,
            total=total,
            explanation=explanation or point.explanation_en,
            explanation_is_english=not explanation and bool(point.explanation_en),
            translation_error=translation_error,
            examples=examples,
            kanji_summary=wk.summary_for_texts([ex.jp for ex in point.examples]),
        )

    @app.route("/search")
    def search():
        query = request.args.get("q", "").strip()
        level = request.args.get("level", "").strip().upper() or None
        if level and level not in JLPT_LEVELS:
            level = None
        ranked = _grammar().search(query, level=level) if query else []
        jisho_query, jisho_note = _jisho_query(query, {tier for tier, _ in ranked})
        jisho_results: list = []
        if jisho_query:
            try:
                jisho_results = _jisho().search(jisho_query, limit=15)
                deepl = current_app.config.get("DEEPL")
                if deepl and jisho_results:
                    polish_jisho_search_entries(jisho_results, deepl)
            except Exception:  # noqa: BLE001
                jisho_results = []
        return render_template(
            "search.html",
            query=query,
            level=level,
            grammar_results=[p for tier, p in ranked if tier <= TIER_MEANING],
            grammar_more=[(tier, p) for tier, p in ranked if tier > TIER_MEANING],
            jisho_results=jisho_results,
            jisho_note=jisho_note,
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
                flash(f"Błędny zapis poziomów: {exc}", "error")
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
            current_level=_wk().public_state()["user_level"],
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
        since = _parse_int(request.args.get("since", "")) or 0
        return jsonify(job.public_state(items_since=since))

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

    @app.route("/wanikani/refresh", methods=["POST"])
    def wanikani_refresh():
        if _wk().refresh_async():
            flash("Pobieram Twój postęp z WaniKani - strona odświeży się sama.", "info")
        elif not _wk().enabled:
            flash("Brakuje WANIKANI_API_TOKEN w .env", "error")
        return redirect(_safe_next())

    @app.route("/api/wanikani/status")
    def wanikani_status_api():
        return jsonify(_wk().public_state())

    # --- panel postępu ---

    @app.route("/postep")
    def progress():
        collector = _snapshots()
        data = build_dashboard(
            collector.store, _srs(), _parse_int(request.args.get("zakres", "")) or 0
        )
        return render_template("progress.html", d=data, collector=collector)

    @app.route("/postep/zmierz", methods=["POST"])
    def progress_collect():
        if _snapshots().collect_async():
            flash("Mierzę Twój postęp w WaniKani - strona odświeży się sama.", "info")
        elif not _snapshots().enabled:
            flash("Brakuje WANIKANI_API_TOKEN w .env", "error")
        return redirect(_safe_next("progress"))

    @app.route("/api/postep/status")
    def progress_status_api():
        return jsonify({"running": _snapshots().running, "error": _snapshots().error})

    # --- powtórki gramatyki ---

    @app.route("/powtorki")
    def reviews():
        srs = _srs()
        items = []
        for item in srs.all_items():
            point = _grammar().get(item.level, item.point_id)
            if point:
                items.append((item, point))
        return render_template("reviews.html", summary=srs.summary(), items=items)

    @app.route("/powtorki/dodaj", methods=["POST"])
    def review_add():
        level, point_id = request.form.get("level", ""), request.form.get("point_id", "")
        if level in JLPT_LEVELS and _grammar().get(level, point_id):
            _srs().add(level, point_id)
            flash("Dodano do powtórek - pierwsza czeka już teraz.", "info")
        return redirect(_safe_next("reviews"))

    @app.route("/powtorki/usun", methods=["POST"])
    def review_remove():
        _srs().remove(request.form.get("level", ""), request.form.get("point_id", ""))
        flash("Usunięto z powtórek.", "info")
        return redirect(_safe_next("reviews"))

    @app.route("/powtorki/sesja")
    def review_session():
        due = _srs().due()
        for item in due:
            point = _grammar().get(item.level, item.point_id)
            if point is None:  # punkt zniknął z danych (np. usunięty import)
                _srs().remove(item.level, item.point_id)
                continue
            question = build_question(point, _wk())
            _, translations, _ = _point_translations(point)
            example_index = point.examples.index(question.example) if question.example else -1
            hints = _near_miss_hints(question)
            written, kanji_known = kanji_answer(question, _wk())
            return render_template(
                "review_session.html",
                item=item,
                question=question,
                romaji_table=ROMAJI_TABLE,
                answer_kanji=written,
                answer_kanji_known=kanji_known,
                translation=translations[example_index] if example_index >= 0 else "",
                near_misses=hints,
                remaining=len(due),
                stats=_session_stats(),
            )
        return render_template("review_session.html", item=None, stats=_session_stats(),
                               summary=_srs().summary())

    @app.route("/powtorki/odpowiedz", methods=["POST"])
    def review_answer():
        level, point_id = request.form.get("level", ""), request.form.get("point_id", "")
        correct = request.form.get("correct") == "1"
        try:
            _srs().record(level, point_id, correct)
        except KeyError:
            pass
        stats = _session_stats()
        stats["correct" if correct else "wrong"] += 1
        session["reviews"] = stats
        return redirect(url_for("review_session"))

    @app.route("/grammar/reload", methods=["POST"])
    def grammar_reload():
        """Po imporcie - czyści cache GrammarService żeby zobaczyć nowe wpisy."""
        gs: GrammarService = current_app.config["GRAMMAR"]
        gs.reload()
        flash("Gramatyka przeładowana z dysku.", "info")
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


def _session_stats() -> dict[str, int]:
    """Wyniki bieżącej sesji powtórek (ciasteczko sesji, znika po zamknięciu przeglądarki)."""
    stats = session.get("reviews") or {}
    return {"correct": int(stats.get("correct", 0)), "wrong": int(stats.get("wrong", 0))}


def _near_miss_hints(question) -> dict[str, str]:
    """Prawie dobre odpowiedzi -> podpowiedź po polsku (DeepL z cache; inaczej po angielsku)."""
    misses = question.example.near_misses if question.example else {}
    if not misses:
        return {}
    deepl = current_app.config.get("DEEPL")
    hints_en = list(dict.fromkeys(misses.values()))
    hints = dict(zip(hints_en, hints_en))
    if deepl:
        try:
            polish = deepl.translate_many(
                hints_en, source_lang="EN", glossary=GRAMMAR_GLOSSARY,
                context="Short hints for a Japanese grammar quiz answer; speak to the learner informally (ty).",
            )
            hints = dict(zip(hints_en, polish))
        except Exception:  # noqa: BLE001
            pass
    return {answer: hints.get(hint, hint) for answer, hint in misses.items()}


def _jisho_query(query: str, grammar_tiers: set[int]) -> tuple[str, str]:
    """(zapytanie do Jisho, notka dla UI). Jisho to słownik japońsko-angielski.

    Japoński i romaji ("taberu") idzie bez zmian. Polskie zapytanie ("mimo",
    "nawet jeśli") tłumaczymy na angielski - jedno zapytanie DeepL, z cache.
    Romaji, które pasuje tylko do polskich znaczeń gramatyki, traktujemy jak polskie.
    """
    if not query or has_japanese(query):
        return query, ""
    looks_polish = to_hiragana(query) is None or (
        TIER_MEANING in grammar_tiers and not grammar_tiers & {TIER_EXACT, TIER_PATTERN}
    )
    deepl = current_app.config.get("DEEPL")
    if not looks_polish or deepl is None:
        return query, ""
    try:
        english = deepl.translate_one(
            query, source_lang=None, target_lang="EN-US",
            context="A search query for a Japanese-English dictionary. Translate to English keywords only.",
        ).strip()
    except Exception:  # noqa: BLE001
        return query, ""
    if not english or english.lower() == query.lower():
        return query, ""
    return english, f"Jisho jest słownikiem angielskim - szukam „{english}” (z polskiego „{query}”)."


def _lesson_names(lessons) -> dict[str, str]:
    """Polskie nazwy lekcji Bunpro: "Lekcja 15: Amounts/Counting" -> "Lekcja 15: Ilości...".

    Najpierw ręczne tłumaczenia z imported/lekcje.json; pozostałe - jedno zapytanie
    DeepL na wszystkie nazwy na stronie, potem z cache.
    """
    lessons = list(dict.fromkeys(lessons))
    known = _grammar().lesson_names()
    names = {lesson: known[lesson] for lesson in lessons if lesson in known}
    deepl = current_app.config.get("DEEPL")
    titles = {
        lesson: lesson.split(": ", 1)[1]
        for lesson in lessons
        if lesson and lesson not in names and lesson.startswith("Lekcja ") and ": " in lesson
    }
    if deepl is None or not titles:
        return names
    try:
        polish = deepl.translate_many(
            list(titles.values()), source_lang="EN", glossary=GRAMMAR_GLOSSARY,
            context="Titles of lessons in a Japanese grammar course. Short, natural Polish titles.",
        )
    except Exception:  # noqa: BLE001
        return names
    names.update({lesson: f"{lesson.split(': ', 1)[0]}: {pl}" for lesson, pl in zip(titles, polish)})
    return names
