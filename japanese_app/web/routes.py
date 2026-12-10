"""Wszystkie HTTP routy aplikacji."""
from __future__ import annotations

from datetime import date, datetime, timezone
from urllib.parse import quote

from flask import (
    Flask,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)

from ..config import JLPT_LEVELS
from ..exam import EXAM_COUNTS, SECTIONS, SHORT_COUNT, TEXT_SECTIONS, ExamStore, build_exam
from ..jlptsuccess import ATTRIBUTIONS as JLPTSUCCESS_ATTRIBUTIONS
from ..jlptsuccess import LEVELS as JLPTSUCCESS_LEVELS
from ..official_jlpt import BOOKLETS, SOURCE_PAGE, VOLUMES, OfficialWorkbooks, Workbook, parts, score
from ..official_jlpt import LEVELS as OFFICIAL_LEVELS
from ..jlptsuccess import JlptSuccess, JlptSuccessUnavailable
from ..furigana import has_japanese
from ..goal import CONFIDENCE_LEVELS, DEFAULT_CONFIDENCE, Goal, GoalPlan, GoalStore, build_goal_plan, exam_dates
from ..grammar import TIER_EXACT, TIER_MEANING, TIER_PATTERN, GrammarService, end_sentence
from ..grammar_importer import (
    BUNPRO_DETAIL_URL_TPL,
    EXAMPLE_CONTEXT,
    GRAMMAR_GLOSSARY,
    SPEAKER_HINTS,
    translate_extras_for_view,
    translate_for_view,
)
from ..grammar_runner import GrammarRunner
from ..jisho import JishoClient, polish_jisho_search_entries, polish_kanjiapi_meanings
from ..kanji import KanjiService
from ..lookups import LookupResolver
from ..openjlpt import ATTRIBUTION as OPENJLPT_ATTRIBUTION
from ..openjlpt import OpenJlpt, OpenJlptUnavailable
from ..progress.collector import FRESH_FOR, SnapshotCollector
from ..progress.dashboard import build_dashboard, daily_reviews
from ..recommend import (
    MODE_SENTENCES,
    READABILITY_MODES,
    Recommendations,
    readability_by_id,
    recommend,
)
from ..reviews import (
    build_question,
    cloze_for,
    explain_answer,
    grammar_span,
    kanji_answer,
    mark_grammar,
    normalize_answer,
    other_forms_hints,
)
from ..romaji import ROMAJI_TABLE, to_hiragana
from ..srs import STAGE_GROUPS, GrammarSrs
from ..translator import parse_levels
from ..translator.cache import NotCached
from ..translator.deepl_client import DeepLQuotaExceeded, next_quota_reset
from ..translator.pipeline import DEEPL_RESERVE
from ..vocab import english_terms, kanji_known, matches as vocab_matches, normalize_query, paginate, pos_labels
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


def _exams() -> ExamStore:
    return current_app.config["EXAMS"]


def _lookups() -> LookupResolver:
    return current_app.config["LOOKUPS"]


def _snapshots() -> SnapshotCollector:
    return current_app.config["SNAPSHOTS"]


def _goal() -> GoalStore:
    return current_app.config["GOAL"]


def _goal_plan(now: datetime) -> tuple[Goal | None, GoalPlan | None]:
    """Cel JLPT i plan dnia ("Mój plan", "Plan na teraz" na stronie głównej); bez celu - (None, None)."""
    goal = _goal().load()
    if not goal:
        return None, None
    store = _snapshots().store
    return goal, build_goal_plan(
        goal, _grammar(), _kanji(), _wk(), _srs(), store.levels_history(), now,
        readability_mode(), store.latest_snapshot(), daily_reviews(store, now),
    )


def _plan() -> Recommendations | None:
    return recommend(_grammar(), _kanji(), _wk(), readability_mode(), _srs().learned_ids())


def _point_translations(point, cached_only: bool = False) -> tuple[str, list[str], str, bool]:
    """(objaśnienie, tłumaczenia zdań, błąd, czeka) - punkty Bunpro tłumaczone przy otwarciu.

    `cached_only` - tylko z cache DeepL; gdy czegoś brakuje, "czeka" = True i strona
    doładowuje tłumaczenie w tle (pełna wersja: ?pelne=1 albo API dla powtórek).
    """
    explanation = point.explanation
    translations = [ex.pl for ex in point.examples]
    deepl = current_app.config.get("DEEPL")
    needs = (not explanation and point.explanation_en) or any(not ex.pl and ex.en for ex in point.examples)
    if deepl and needs:
        try:
            explanation, translations = translate_for_view(
                point, deepl, current_app.config["CFG"].speaker_gender, cached_only=cached_only
            )
        except NotCached:
            return explanation, [end_sentence(t) for t in translations], "", True
        except DeepLQuotaExceeded:
            return explanation, [end_sentence(t) for t in translations], QUOTA_ERROR, False
        except Exception as exc:  # noqa: BLE001
            return explanation, [end_sentence(t) for t in translations], str(exc), False
    return explanation, [end_sentence(t) for t in translations], "", False


def _point_extras(point, cached_only: bool = False) -> tuple[str, list[str], bool]:
    """(uwaga PL, [opisy różnic z podobnymi punktami PL], czeka) - bez DeepL zostają angielskie."""
    empty = ("", ["" for _ in point.related])
    deepl = current_app.config.get("DEEPL")
    if deepl is None or not (point.caution_en or point.related):
        return (*empty, False)
    try:
        caution, notes = translate_extras_for_view(point, deepl, cached_only=cached_only)
    except NotCached:
        return (*empty, True)
    except Exception:  # noqa: BLE001
        return (*empty, False)
    return caution, notes, False


QUOTA_ERROR = "quota"  # _point_translations: skończył się limit DeepL (komunikat: _deepl_quota_note)


def _deepl_quota_note() -> str:
    """Skończył się limit DeepL - kiedy się odnowi (DEEPL_RESET_DAY z .env; API tej daty nie podaje)."""
    when = _deepl_reset_text()
    if when:
        return f"Limit DeepL na ten miesiąc się skończył - odnowi się {when} i wtedy polskie tłumaczenie pojawi się samo."
    return (f"Limit DeepL na ten miesiąc się skończył - polskie tłumaczenie pojawi się samo po jego odnowieniu "
            f"({DEEPL_RESET_HINT}).")


DEEPL_RESET_HINT = ("co miesiąc, w dniu podanym na deepl.com → Usage; wpisz ten dzień w .env jako "
                    "DEEPL_RESET_DAY, a pokażę tu datę")


def _deepl_reset_text() -> str:
    """"15.11 (za 13 dni)" - albo "", gdy nie wiemy, którego dnia (brak DEEPL_RESET_DAY)."""
    day = current_app.config["CFG"].deepl_reset_day
    if not day:
        return ""
    reset = next_quota_reset(day, date.today())
    days = (reset - date.today()).days
    return f"{reset:%d.%m}" + (" (jutro)" if days == 1 else f" (za {days} dni)")


def _deepl_usage() -> dict | None:
    """Zużycie DeepL dla strony tłumacza; None - bez klucza albo DeepL nie odpowiada."""
    deepl = current_app.config.get("DEEPL")
    if deepl is None:
        return None
    try:
        usage = deepl.usage(timeout=5)
    except Exception:  # noqa: BLE001
        return None
    used, limit = usage.get("character_count", 0), usage.get("character_limit", 0)
    if not limit:
        return None
    return {"used": used, "limit": limit, "left": max(0, limit - used), "reserve": DEEPL_RESERVE,
            "pct": min(100, round(100 * used / limit)), "reset": _deepl_reset_text() or DEEPL_RESET_HINT}


def _full_render() -> bool:
    """?pelne=1 - doładowanie w tle (static/js/deferred.js): czekamy na DeepL/Jisho/kanjiapi.

    Bez tego strona bierze tylko to, co jest w cache, i pokazuje się od razu.
    """
    return request.args.get("pelne") == "1"


READABILITY_COOKIE = "czytelnosc"


def readability_mode() -> str:
    """Tryb czytelności gramatyki wybrany w "Moim planie" (ciasteczko)."""
    mode = request.cookies.get(READABILITY_COOKIE, MODE_SENTENCES)
    return mode if mode in READABILITY_MODES else MODE_SENTENCES


def _safe_next(default_endpoint: str = "home") -> str:
    """Adres powrotu z formularza - tylko ścieżki lokalne, bez przekierowań na inne domeny."""
    next_url = request.form.get("next", "")
    # Tabulator czy nowa linia znikają z adresu: "/\t/evil.example" staje się "//evil.example".
    if not next_url.startswith("/") or next_url.startswith(("//", "/\\")) or not next_url.isprintable():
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
        goal_plan = _goal_plan(datetime.now().astimezone())[1]
        if goal_plan:  # "Plan na teraz" pokazuje, ile WaniKani zrobione - pomiar starszy niż godzina: nowy w tle
            _snapshots().collect_if_due(FRESH_FOR)
        grammar_stats = _grammar().stats()
        kanji_by_level = {lvl: _kanji().list_for_level(lvl) for lvl in JLPT_LEVELS}
        return render_template(
            "index.html",
            lookups=_lookups().store.recent(50),
            grammar_stats=grammar_stats,
            kanji_counts={lvl: len(k) for lvl, k in kanji_by_level.items()},
            kanji_summaries={lvl: _wk().summary(k) for lvl, k in kanji_by_level.items()},
            recs=_plan(),
            goal_plan=goal_plan,
            wk_state=_wk().public_state(),
            known_kanji=_wk().known_total(),
        )

    @app.route("/plan")
    def plan():
        now = datetime.now().astimezone()  # granice dni w czasie lokalnym
        today = now.date()
        goal, goal_plan = _goal_plan(now)
        collector = _snapshots()
        if goal_plan:  # jak w Postępie: pomiar ma ponad godzinę - nowy w tle (rozpisanie WaniKani)
            collector.collect_if_due(FRESH_FOR)
        return render_template(
            "plan.html",
            recs=_plan(),
            goal=goal,
            goal_plan=goal_plan,
            wk_measuring=collector.running,
            today=today,
            exam_dates=exam_dates(today, 4),
            calendar_dates=exam_dates(today, 10),
        )

    @app.route("/plan/cel", methods=["POST"])
    def save_goal():
        target = request.form.get("target", "")
        raw_date = request.form.get("exam_date", "").strip()
        if target not in JLPT_LEVELS:
            flash("Wybierz poziom JLPT, do którego się przygotowujesz.", "error")
            return redirect(url_for("plan"))
        exam = None
        if raw_date:
            try:
                exam = date.fromisoformat(raw_date)
            except ValueError:
                exam = None
            if exam is None or exam < date.today():
                flash("Wybierz termin egzaminu od dziś w przód.", "error")
                return redirect(url_for("plan"))
        # Poziom celu nie może być już zaliczony.
        done = [lv for lv in request.form.getlist("done") if lv in JLPT_LEVELS and lv != target]
        old = _goal().load()  # wybór progu 80/90% zostaje
        _goal().save(Goal(target, exam, done, old.confidence if old else DEFAULT_CONFIDENCE))
        flash("Zapisano cel.", "success")
        return redirect(url_for("plan"))

    @app.route("/plan/pewnosc", methods=["POST"])
    def save_goal_confidence():
        """Pod który próg (80 albo 90% kanji) liczy się plan: lekcje WaniKani i część gramatyki."""
        goal = _goal().load()
        try:
            confidence = int(request.form.get("confidence", ""))
        except ValueError:
            confidence = 0
        if goal and confidence in CONFIDENCE_LEVELS:
            goal.confidence = confidence
            _goal().save(goal)
        return redirect(url_for("plan") + "#moj-cel")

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
            learned=_srs().learned_ids(),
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
        cached_only = not _full_render()
        pending = False
        try:
            details = _kanji().details(character, cached_only=cached_only)
        except NotCached:
            details, pending = None, True
        deepl = current_app.config.get("DEEPL")
        if details and deepl:
            en = details.get("meanings")
            if isinstance(en, list) and en:
                try:
                    details = {
                        **details,
                        "meanings_pl": polish_kanjiapi_meanings(en, character, deepl, cached_only=cached_only),
                    }
                except NotCached:
                    pending = True
                except Exception:  # noqa: BLE001 - bez DeepL zostają angielskie znaczenia
                    pass
        examples: list[dict] = []
        try:
            examples = _jisho().example_words_with(character, limit=8, deepl=deepl, cached_only=cached_only)
        except NotCached:
            pending = True
            try:  # słowa z Jisho już są, brakuje tylko polskich znaczeń - na razie po angielsku
                examples = _jisho().example_words_with(character, limit=8, cached_only=True)
            except NotCached:
                pass
        except Exception:  # noqa: BLE001 - Jisho niedostępne: strona bez przykładów
            pass
        return render_template(
            "kanji_detail.html",
            character=character,
            details=details,
            examples=examples,
            pending=pending,
            wk_kanji=_wk().get(character),
            jlpt_level=_kanji().jlpt_level(character),
        )

    @app.route("/jlpt/<level>/slowka")
    def vocab_list(level: str):
        """Słówka poziomu (OpenJLPT) stronami; polskie znaczenia z DeepL doładowują się w tle."""
        level = _validate_level(level)
        query = normalize_query(request.args.get("q", ""))
        error = ""
        try:
            words = current_app.config["OPENJLPT"].vocab(level)
        except OpenJlptUnavailable as exc:
            words, error = [], str(exc)
        english, query_note = _vocab_english(query, words)
        found = [(i, w) for i, w in enumerate(words) if vocab_matches(w, query, english)]
        page = paginate(found, _parse_int(request.args.get("strona", "")) or 1)
        other_levels = _vocab_other_levels(query, english, level) if query else {}
        meanings, pending = _vocab_meanings([w for _, w in page.items], cached_only=not _full_render())
        wk = _wk()
        return render_template(
            "vocab_list.html",
            level=level,
            query=query,
            error=error,
            total=len(words),
            page=page,
            rows=[
                {"index": i, "word": w, "meaning": meanings[n], "pos": pos_labels(w.pos),
                 "known": wk.loaded and kanji_known(w, wk), "example": w.examples[0] if w.examples else None}
                for n, (i, w) in enumerate(page.items)
            ],
            pending=pending,
            query_note=query_note,
            other_levels=other_levels,
            attribution=OPENJLPT_ATTRIBUTION,
        )

    @app.route("/api/jlpt/<level>/lekcje")
    def lesson_names_api(level: str):
        """Polskie nazwy lekcji poziomu (DeepL, raz - potem z cache) - doładowanie listy gramatyki."""
        level = _validate_level(level)
        return jsonify(_lesson_names(p.lesson for p in _grammar().by_level(level))[0])

    @app.route("/api/jlpt/<level>/grammar/szukaj")
    def grammar_filter(level: str):
        """Filtr na liście gramatyki - ta sama wyszukiwarka co w nagłówku (romaji, ogonki...)."""
        level = _validate_level(level)
        query = request.args.get("q", "")
        ids = [p.id for tier, p in _grammar().search(query, level=level) if tier <= TIER_MEANING]
        return jsonify({"ids": ids})

    @app.route("/api/jlpt/<level>/slowka/<int:index>/przyklad")
    def vocab_example_translation(level: str, index: int):
        """Polskie tłumaczenie zdania przykładowego słowa (na kliknięcie - oszczędza limit DeepL)."""
        level = _validate_level(level)
        try:
            words = current_app.config["OPENJLPT"].vocab(level)
        except OpenJlptUnavailable:
            abort(503)
        if not 0 <= index < len(words) or not words[index].examples:
            abort(404)
        sentence = words[index].examples[0]
        deepl = current_app.config.get("DEEPL")
        if deepl is None:
            return jsonify({"text": sentence.en, "lang": "en"})
        try:
            text = deepl.translate_one(
                sentence.en, source_lang="EN", glossary=GRAMMAR_GLOSSARY,
                context=f"Japanese original: {sentence.ja} Translate the English example sentence to natural Polish.",
            ).strip()
        except Exception:  # noqa: BLE001
            return jsonify({"text": sentence.en, "lang": "en"})
        return jsonify({"text": text, "lang": "pl"})

    @app.route("/jlpt/<level>/grammar")
    def grammar_list(level: str):
        level = _validate_level(level)
        grammar = _grammar().by_level(level)
        # nazwy lekcji z cache; brakujące tłumaczy w tle /api/.../lekcje (skrypt na stronie)
        lesson_names, lessons_pending = _lesson_names((p.lesson for p in grammar), cached_only=True)
        return render_template(
            "grammar_list.html",
            level=level,
            grammar=grammar,
            groups=_grammar().grouped(level),
            lesson_names=lesson_names,
            lessons_pending=lessons_pending,
            readability=readability_by_id(grammar, _wk(), readability_mode()),
            learned=_srs().learned_ids(),
        )

    @app.route("/jlpt/bunpro/<path:slug>")
    def grammar_by_bunpro(slug: str):
        """Odnośnik z konstrukcji (<a gp>) - punkt w aplikacji, a gdy go nie ma - strona Bunpro."""
        point = _grammar().find_by_bunpro_slug(slug)
        if point is None:
            return redirect(BUNPRO_DETAIL_URL_TPL.format(slug=quote(slug)))
        return redirect(url_for("grammar_detail", level=point.level, point_id=point.id))

    @app.route("/jlpt/<level>/grammar/<path:point_id>")
    def grammar_detail(level: str, point_id: str):
        level = _validate_level(level)
        point = _grammar().get(level, point_id)
        if not point:
            abort(404)
        explanation, translations, translation_error, pending = _point_translations(
            point, cached_only=not _full_render()
        )
        caution, notes, extras_pending = _point_extras(point, cached_only=not _full_render())
        related = [
            {"item": r, "point": _grammar().find_by_bunpro_slug(r["slug"], r.get("level", "")),
             "note": note or r.get("note_en", "")}
            for r, note in zip(point.related, notes)
        ]
        wk = _wk()
        examples = []
        for i, ex in enumerate(point.examples):
            aligned = wk.annotate(ex.jp, ex.kana)
            examples.append((
                ex,
                mark_grammar(ex.jp, aligned, grammar_span(ex, point)),
                translations[i] or end_sentence(ex.en),
                bool(translations[i]),
                aligned is not None,
                [(v_jp, wk.annotate(v_jp, v_kana)) for v_jp, v_kana in ex.variants],
            ))
        prev_point, next_point, position, total = _grammar().neighbors(level, point_id)
        return render_template(
            "grammar_detail.html",
            level=level,
            point=point,
            prev_point=prev_point,
            next_point=next_point,
            lesson_names=_lesson_names([point.lesson], cached_only=not _full_render())[0],
            srs_item=_srs().get(level, point.id),
            position=position,
            total=total,
            explanation=explanation or point.explanation_en,
            explanation_is_english=not explanation and bool(point.explanation_en),
            translation_error=translation_error if translation_error != QUOTA_ERROR else "",
            deepl_quota=_deepl_quota_note() if translation_error == QUOTA_ERROR else "",
            pending=pending or extras_pending,
            caution=caution or point.caution_en,
            related=related,
            examples=examples,
            kanji_summary=wk.summary_for_texts([t for ex in point.examples for t in ex.texts]),
        )

    @app.route("/search")
    def search():
        query = request.args.get("q", "").strip()
        level = request.args.get("level", "").strip().upper() or None
        if level and level not in JLPT_LEVELS:
            level = None
        query = normalize_query(query)
        # Bez ?pelne=1 tylko to, co jest w cache (Jisho, DeepL) - strona pokazuje się od razu,
        # resztę (sekcja #search-words) doładowuje deferred.js.
        cached_only = not _full_render()
        ranked = _grammar().search(query, level=level) if query else []
        jisho_query, jisho_note, pending = _jisho_query(query, {tier for tier, _ in ranked}, cached_only)
        # Słowa z list JLPT (OpenJLPT, bez internetu); polskie zapytanie - przez angielskie
        # tłumaczenie, które i tak idzie do Jisho.
        english = english_terms(jisho_query) if jisho_note else None
        vocab_hits = _vocab_search(query, english, [level] if level else JLPT_LEVELS) if query else []
        vocab_meanings, vocab_pending = _vocab_meanings([w for _, _, w in vocab_hits[:VOCAB_SEARCH_SHOWN]],
                                                        cached_only=cached_only)
        jisho_results: list = []
        if jisho_query and not pending:
            try:
                jisho_results = _jisho().search(jisho_query, limit=15, cached_only=cached_only)
                deepl = current_app.config.get("DEEPL")
                if deepl and jisho_results:
                    polish_jisho_search_entries(jisho_results, deepl, cached_only=cached_only)
            except NotCached:
                pending = True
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
            vocab_hits=[(lvl, i, w, m) for (lvl, i, w), m in zip(vocab_hits, vocab_meanings)],
            vocab_total=len(vocab_hits),
            words_pending=vocab_pending or pending,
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
            syn_strategy = request.form.get("synonym_strategy", "fix")
            if syn_strategy not in ("merge", "fix", "replace", "only_if_empty"):
                syn_strategy = "fix"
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
            deepl_usage=_deepl_usage(),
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

    # --- sprawdzone znaki ---

    @app.route("/api/sprawdzone", methods=["POST"])
    def lookup_record():
        """Kliknięte kanji (kind=kanji - zwraca czytania i znaczenie) albo czytanie słowa (kind=word)."""
        data = request.get_json(silent=True) or {}
        text, kind = str(data.get("text", "")), str(data.get("kind", ""))
        lookups = _lookups()
        if not lookups.store.record(text, kind, str(data.get("reading", ""))):
            return jsonify({"error": "not_kanji"}), 400
        if kind == "kanji":
            try:
                return jsonify(lookups.kanji_info(text))
            except Exception:  # noqa: BLE001 - bez sieci okienko pokaże tylko znak
                return jsonify({"text": text, "on": [], "kun": [], "meaning": ""})
        lookups.resolve_async(text)
        return jsonify({"ok": True})

    @app.route("/sprawdzone/usun", methods=["POST"])
    def lookup_remove():
        _lookups().store.remove(request.form.get("text", ""))
        return redirect(_safe_next())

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
        collector.collect_if_due(FRESH_FOR)  # w tle; strona odświeży się sama po pomiarze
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

    # --- testy JLPT ---

    @app.route("/testy", methods=["GET", "POST"])
    def exams():
        if request.method == "POST":
            level = request.form.get("level", "")
            if level not in JLPT_LEVELS:
                abort(400)
            full = request.form.get("tryb") == "egzamin"
            counts = {
                key: (EXAM_COUNTS[level][key] if full else SHORT_COUNT)
                for key in request.form.getlist("sekcje")
                if key in SECTIONS and EXAM_COUNTS[level][key]
            }
            if not counts:
                flash("Zaznacz przynajmniej jeden rodzaj zadań.", "error")
                return redirect(url_for("exams", level=level))
            data: OpenJlpt = current_app.config["OPENJLPT"]
            texts: JlptSuccess = current_app.config["JLPTSUCCESS"]
            try:
                questions = build_exam(level, counts, data, _grammar(), _wk(),
                                       blocked=_exams().reported(), texts=texts)
            except (OpenJlptUnavailable, JlptSuccessUnavailable) as exc:
                flash(f"{exc}. Bez internetu zrobisz test z samej gramatyki.", "error")
                return redirect(url_for("exams", level=level))
            if not questions:
                flash("Nie udało się ułożyć pytań dla tego wyboru - spróbuj innych rodzajów zadań.", "error")
                return redirect(url_for("exams", level=level))
            return redirect(url_for("exam_take", exam_id=_exams().create(level, questions)))

        plan = _plan()
        level = request.args.get("level") or (plan.level if plan else "") or JLPT_LEVELS[0]
        if level not in JLPT_LEVELS:
            level = JLPT_LEVELS[0]
        return render_template(
            "exams.html", level=level, sections=SECTIONS, exam_counts=EXAM_COUNTS,
            short_count=SHORT_COUNT, history=_exams().history(), attribution=OPENJLPT_ATTRIBUTION,
            text_sections=TEXT_SECTIONS, text_levels=JLPTSUCCESS_LEVELS,
        )

    @app.route("/testy/<exam_id>", methods=["GET", "POST"])
    def exam_take(exam_id: str):
        exam = _exams().get(exam_id) or abort(404)
        if exam.finished:
            return redirect(url_for("exam_result", exam_id=exam_id))
        if request.method == "POST":
            answers = [_choice(request.form.get(f"q{i}", "")) for i in range(len(exam.questions))]
            _exams().finish(exam_id, answers)
            return redirect(url_for("exam_result", exam_id=exam_id))
        return render_template("exam_take.html", exam=exam, sections=SECTIONS,
                               attribution=OPENJLPT_ATTRIBUTION, credits=_exam_credits(exam))

    @app.route("/testy/<exam_id>/wynik")
    def exam_result(exam_id: str):
        exam = _exams().get(exam_id) or abort(404)
        if not exam.finished:
            return redirect(url_for("exam_take", exam_id=exam_id))
        return render_template(
            "exam_result.html", exam=exam, sections=SECTIONS, translations=_exam_translations(exam),
            meanings=_exam_meanings(exam), passages=_exam_passages(exam), credits=_exam_credits(exam),
            learned=_srs().learned_ids(), attribution=OPENJLPT_ATTRIBUTION,
        )

    # --- oficjalne arkusze JLPT ---

    @app.route("/testy/oficjalne")
    def official_list():
        books: OfficialWorkbooks = current_app.config["OFFICIAL"]
        rows = []
        for level in OFFICIAL_LEVELS:
            for volume in VOLUMES:
                wb = Workbook(volume, level)
                rows.append({"wb": wb, "ready": books.ready(wb), "downloading": books.downloading(wb),
                             "error": books.errors.get((volume, level), "")})
        return render_template("official_list.html", rows=rows, volumes=VOLUMES, levels=OFFICIAL_LEVELS,
                               history=_exams().official_history(), source_page=SOURCE_PAGE)

    @app.route("/testy/oficjalne/<volume>/<level>/pobierz", methods=["POST"])
    def official_download(volume: str, level: str):
        current_app.config["OFFICIAL"].download_async(_workbook(volume, level))
        return redirect(url_for("official_list") + f"#{volume}-{level}")

    @app.route("/api/testy/oficjalne/<volume>/<level>")
    def official_status_api(volume: str, level: str):
        books: OfficialWorkbooks = current_app.config["OFFICIAL"]
        wb = _workbook(volume, level)
        return jsonify({"ready": books.ready(wb), "downloading": books.downloading(wb),
                        "error": books.errors.get((volume, level), "")})

    @app.route("/testy/oficjalne/<volume>/<level>", methods=["GET", "POST"])
    def official_sheet(volume: str, level: str):
        books: OfficialWorkbooks = current_app.config["OFFICIAL"]
        wb = _workbook(volume, level)
        key = books.answer_key(wb) if books.ready(wb) else None
        if key is None:
            flash("Najpierw pobierz ten arkusz.", "error")
            return redirect(url_for("official_list"))
        sheet = parts(key, level)
        if request.method == "POST":
            answers = {f: _choice_1_4(request.form.get(f, "")) for part in sheet for f, _, _ in part.fields()}
            try:
                started = datetime.fromisoformat(request.form.get("started_at", ""))
            except ValueError:
                started = datetime.now(timezone.utc)
            result_id = _exams().save_official(volume, level, started, answers, score(sheet, answers))
            return redirect(url_for("official_result", result_id=result_id))
        return render_template("official_sheet.html", wb=wb, sheet=sheet, booklets=BOOKLETS,
                               started_at=datetime.now(timezone.utc).isoformat())

    @app.route("/testy/oficjalne/wynik/<result_id>")
    def official_result(result_id: str):
        result = _exams().get_official(result_id) or abort(404)
        wb = _workbook(result["volume"], result["level"])
        key = current_app.config["OFFICIAL"].answer_key(wb)
        return render_template("official_result.html", r=result, wb=wb,
                               sheet=parts(key, wb.level) if key else [])

    @app.route("/testy/oficjalne/<volume>/<level>/plik/<name>")
    def official_file(volume: str, level: str, name: str):
        path = current_app.config["OFFICIAL"].file(_workbook(volume, level), name)
        if path is None:
            abort(404)
        mimetype = "audio/mpeg" if name.endswith(".mp3") else "application/pdf"
        return send_file(path, mimetype=mimetype, conditional=True)

    @app.route("/testy/nagranie/<item_id>")
    def exam_audio(item_id: str):
        """Nagranie do 聴解 - pobierane z JLPTSuccess przy pierwszym odsłuchu, potem z dysku."""
        texts: JlptSuccess = current_app.config["JLPTSUCCESS"]
        try:
            path = texts.audio_file(item_id)
        except JlptSuccessUnavailable:
            abort(503)
        if path is None:
            abort(404)
        return send_file(path, mimetype="audio/mpeg", conditional=True)

    @app.route("/testy/<exam_id>/zglos", methods=["POST"])
    def exam_report(exam_id: str):
        exam = _exams().get(exam_id) or abort(404)
        n = _parse_int(request.form.get("n", ""))
        if n is not None and 1 <= n <= len(exam.questions):
            key = exam.questions[n - 1].source.get("key")
            if key:
                _exams().report(key)
                flash(f"Dzięki - pytanie {n} nie pojawi się już w kolejnych testach.", "info")
        return redirect(url_for("exam_result", exam_id=exam_id) + (f"#q{n}" if n else ""))

    # --- powtórki gramatyki ---

    @app.route("/powtorki")
    def reviews():
        srs = _srs()
        items = []
        for item in srs.all_items():
            point = _grammar().get(item.level, item.point_id)
            if point:
                items.append((item, point))
        return render_template("reviews.html", summary=srs.summary(), items=items, stage_groups=STAGE_GROUPS)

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
            _, translations, _, pending = _point_translations(point, cached_only=True)
            example_index = point.examples.index(question.example) if question.example else -1
            # podpowiedzi Bunpro mają pierwszeństwo przed "to też forma tego punktu"
            hints = {**other_forms_hints(question), **_near_miss_hints(question.example)}
            written, kanji_known = kanji_answer(question, _wk())
            return render_template(
                "review_session.html",
                item=item,
                question=question,
                romaji_table=ROMAJI_TABLE,
                answer_kanji=written,
                answer_kanji_known=kanji_known,
                translation=translations[example_index] if example_index >= 0 else "",
                translation_url=(url_for("point_translations", level=item.level, point_id=point.id)
                                 if pending and example_index >= 0 else ""),
                example_index=example_index,
                near_misses=hints,
                remaining=len(due),
                stats=_session_stats(),
            )
        return render_template("review_session.html", item=None, stats=_session_stats(),
                               summary=_srs().summary())

    @app.route("/api/gramatyka/<level>/<path:point_id>/tlumaczenie")
    def point_translations(level: str, point_id: str):
        """Tłumaczenia zdań punktu (DeepL, czeka na odpowiedź) - doładowanie w powtórkach."""
        point = _grammar().get(_validate_level(level), point_id)
        if not point:
            abort(404)
        _, translations, error, _ = _point_translations(point)
        return jsonify({"translations": translations, "error": error})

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

    @app.route("/api/powtorki/wyjasnienie")
    def review_explanation():
        """Po złej odpowiedzi (albo "Nie wiem"): dlaczego Twoja odpowiedź nie pasuje i dlaczego
        poprawna jest ta - z punktu, podobnych punktów i podpowiedzi Bunpro. Strona pobiera to
        w tle po odpowiedzi, więc może poczekać na DeepL (potem z cache)."""
        point = _grammar().get(_validate_level(request.args.get("level", "")), request.args.get("point_id", ""))
        if not point:
            abort(404)
        index = request.args.get("ex", type=int)  # 0 = pierwsze zdanie (_parse_int odrzuca 0)
        example = point.examples[index] if index is not None and 0 <= index < len(point.examples) else None
        found = cloze_for(example, point) if example else None
        answer = request.args.get("odp", "").strip()
        given = normalize_answer(answer)
        own_forms = {normalize_answer(v) for v in point.pattern_variants}
        other = next((p for tier, p in _grammar().search(answer) if tier <= TIER_PATTERN and p is not point
                      and given in {normalize_answer(v) for v in p.pattern_variants}),
                     None) if given and given not in own_forms else None
        difference = ""
        if other is not None:
            _, notes, _ = _point_extras(point)
            for rel, note in zip(point.related, notes):
                if rel.get("slug") in (other.bunpro_slug, other.id):
                    difference = note or rel.get("note_en", "")
        near = {normalize_answer(a): hint for a, hint in _near_miss_hints(example).items()}
        explanation = point.explanation or _point_translations(point)[0]
        result = explain_answer(point, example, answer, found[1] if found else [], other=other,
                                difference=difference, near_miss_hint=near.get(given, ""),
                                explanation=explanation)
        return jsonify({"wrong": result.wrong, "right": result.right})

    @app.route("/grammar/reload", methods=["POST"])
    def grammar_reload():
        """Po imporcie - czyści cache GrammarService żeby zobaczyć nowe wpisy."""
        gs: GrammarService = current_app.config["GRAMMAR"]
        gs.reload()
        flash("Gramatyka przeładowana z dysku.", "info")
        return redirect(url_for("grammar_import"))


def _workbook(volume: str, level: str) -> Workbook:
    if volume not in VOLUMES or level not in OFFICIAL_LEVELS:
        abort(404)
    return Workbook(volume, level)


def _choice_1_4(value: str) -> int | None:
    """Odpowiedź z karty oficjalnego arkusza (1-4, jak w kluczu); None - bez odpowiedzi."""
    return int(value) if value in ("1", "2", "3", "4") else None


def _choice(value: str) -> int | None:
    """Numer wybranej odpowiedzi (0-3) z formularza testu; None - bez odpowiedzi."""
    return int(value) if value in ("0", "1", "2", "3") else None


def _exam_translations(exam) -> list[str]:
    """Tłumaczenia zdań testu po polsku (DeepL z cache); bez DeepL - angielskie."""
    texts = [q.pl or q.en for q in exam.questions]
    deepl = current_app.config.get("DEEPL")
    missing = [i for i, q in enumerate(exam.questions) if not q.pl and q.en]
    if deepl is None or not missing:
        return texts
    originals = " ".join(f"{n}. {exam.questions[i].sentence}" for n, i in enumerate(missing, 1))
    context = (f"{EXAMPLE_CONTEXT} {SPEAKER_HINTS.get(current_app.config['CFG'].speaker_gender, '')} "
               f"Japanese originals (blanks shown as （　　）), in order: {originals}")
    try:
        polish = deepl.translate_many([exam.questions[i].en for i in missing], source_lang="EN",
                                      context=context, glossary=GRAMMAR_GLOSSARY)
    except Exception:  # noqa: BLE001
        return texts
    for i, text in zip(missing, polish):
        texts[i] = text.strip()
    return texts


def _exam_credits(exam) -> list[str]:
    """Przypisanie autorstwa czytanek i nagrań (JLPTSuccess + postacie VOICEVOX)."""
    if not any(q.section in TEXT_SECTIONS for q in exam.questions):
        return []
    voices = sorted({v for q in exam.questions for v in q.voices})
    credits = [JLPTSUCCESS_ATTRIBUTIONS[exam.level]]
    if voices:
        credits.append("Głosy nagrań: " + ", ".join(f"VOICEVOX:{v}" for v in voices) + ".")
    return credits


def _exam_passages(exam) -> dict[str, str]:
    """Tłumaczenia czytanek po polsku {id czytanki: tekst} (DeepL z cache; bez DeepL - angielskie).

    Czytanki N5 mają angielskie tłumaczenie autorów; N4 - nie, te tłumaczymy z japońskiego.
    """
    passages = {q.passage["id"]: q.passage.get("en", "") for q in exam.questions if q.passage}
    originals = {q.passage["id"]: q.passage.get("text", "") for q in exam.questions if q.passage}
    deepl = current_app.config.get("DEEPL")
    if deepl is None:
        return passages
    context = (f"Short reading passages for JLPT {exam.level} learners (diary entries, notices, schedules). "
               "Translate to natural, simple Polish; keep line breaks.")
    for source_lang, ids in (("EN", [pid for pid, en in passages.items() if en]),
                             ("JA", [pid for pid, en in passages.items() if not en and originals[pid]])):
        if not ids:
            continue
        texts = [passages[pid] if source_lang == "EN" else originals[pid] for pid in ids]
        try:
            polish = deepl.translate_many(texts, source_lang=source_lang, context=context,
                                          glossary=GRAMMAR_GLOSSARY if source_lang == "EN" else None)
        except Exception:  # noqa: BLE001
            continue
        passages.update({pid: text.strip() for pid, text in zip(ids, polish)})
    return passages


# Ten sam kontekst w testach i na liście słówek - wspólny cache DeepL.
GLOSS_CONTEXT = ("Short English dictionary glosses of Japanese words (comma-separated senses). "
                 "Translate to short Polish dictionary glosses: verbs as infinitives, "
                 "adjectives in masculine singular, nouns in nominative.")


def _vocab_meanings(words, cached_only: bool = False) -> tuple[list[str], bool]:
    """(znaczenia po polsku, czeka) - bez DeepL albo przy błędzie zostają angielskie.

    `cached_only` - tylko z cache; gdy czegoś brakuje, "czeka" = True i strona
    doładowuje polskie znaczenia w tle (deferred.js).
    """
    english = [w.meaning for w in words]
    deepl = current_app.config.get("DEEPL")
    if deepl is None or not english:
        return english, False
    try:
        polish = deepl.translate_many(english, source_lang="EN", glossary=GRAMMAR_GLOSSARY,
                                      context=GLOSS_CONTEXT, cached_only=cached_only)
    except NotCached:
        return english, True
    except Exception:  # noqa: BLE001
        return english, False
    return [p.strip() for p in polish], False


def _exam_meanings(exam) -> list[str]:
    """Znaczenia słów z pytań po polsku (angielskie glosy JMdict przez DeepL, z cache)."""
    meanings = [q.source.get("meaning", "") for q in exam.questions]
    deepl = current_app.config.get("DEEPL")
    todo = [i for i, m in enumerate(meanings) if m]
    if deepl is None or not todo:
        return meanings
    try:
        polish = deepl.translate_many(
            [meanings[i] for i in todo], source_lang="EN", glossary=GRAMMAR_GLOSSARY,
            context=GLOSS_CONTEXT,
        )
    except Exception:  # noqa: BLE001
        return meanings
    for i, text in zip(todo, polish):
        meanings[i] = text.strip()
    return meanings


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


def _near_miss_hints(example) -> dict[str, str]:
    """Prawie dobre odpowiedzi zdania -> podpowiedź po polsku (DeepL z cache; inaczej po angielsku)."""
    misses = example.near_misses if example else {}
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


VOCAB_SEARCH_SHOWN = 30


def _vocab_english(query: str, words) -> tuple[list[str] | None, str]:
    """(angielskie słowa z polskiego zapytania albo None, notka) do szukania na liście słówek.

    Zapytanie z literami tłumaczy DeepL (jedno zapytanie na słowo, potem z cache): polskie
    ("jeść") daje angielskie słowa, angielskie i romaji wracają bez zmian -> None.
    Romaji ("taberu") i tak sprawdzamy w czytaniach.
    """
    if not query or has_japanese(query):
        return None, ""
    english = _english_query(query)
    if english:
        return english_terms(english), f"Szukam po angielsku: „{english}” (z polskiego „{query}”)."
    if current_app.config.get("DEEPL") is None and not any(vocab_matches(w, query) for w in words):
        return None, "Szukanie po polsku działa z kluczem DeepL - bez niego wpisz słowo po japońsku, w romaji albo po angielsku."
    return None, ""


def _vocab_other_levels(query: str, english: list[str] | None, current: str) -> dict[str, int]:
    """Ile słów pasuje na innych poziomach - linki, gdy szukanego słowa nie ma na tym."""
    counts = {}
    for lvl, _, _ in _vocab_search(query, english, [l for l in JLPT_LEVELS if l != current]):
        counts[lvl] = counts.get(lvl, 0) + 1
    return counts


def _vocab_search(query: str, english: list[str] | None, levels) -> list[tuple[str, int, object]]:
    """[(poziom, numer na liście, słowo)] z już pobranych list (poziom pobiera się, gdy
    pierwszy raz otworzysz jego słówka)."""
    hits = []
    for lvl in levels:
        try:
            words = current_app.config["OPENJLPT"].vocab(lvl, download=False)
        except OpenJlptUnavailable:
            continue
        hits += [(lvl, i, w) for i, w in enumerate(words) if vocab_matches(w, query, english)]
    return hits


def _english_query(query: str, cached_only: bool = False) -> str:
    """Polskie zapytanie po angielsku (DeepL, z cache); "" - bez DeepL, błąd albo bez zmian.
    `cached_only` - bez DeepL; NotCached, gdy tłumaczenia jeszcze nie ma."""
    deepl = current_app.config.get("DEEPL")
    if deepl is None:
        return ""
    try:
        english = deepl.translate_one(
            query, source_lang=None, target_lang="EN-US", cached_only=cached_only,
            context="A search query for a Japanese-English dictionary. Translate to English keywords only.",
        ).strip()
    except NotCached:
        raise
    except Exception:  # noqa: BLE001
        return ""
    return "" if english.lower() == query.lower() else english


def _jisho_query(query: str, grammar_tiers: set[int], cached_only: bool = False) -> tuple[str, str, bool]:
    """(zapytanie do Jisho, notka dla UI, czeka na DeepL). Jisho to słownik japońsko-angielski.

    Japoński i romaji ("taberu") idzie bez zmian. Polskie zapytanie ("mimo",
    "nawet jeśli") tłumaczymy na angielski - jedno zapytanie DeepL, z cache.
    Romaji, które pasuje tylko do polskich znaczeń gramatyki, traktujemy jak polskie.
    """
    if not query or has_japanese(query):
        return query, "", False
    looks_polish = to_hiragana(query) is None or (
        TIER_MEANING in grammar_tiers and not grammar_tiers & {TIER_EXACT, TIER_PATTERN}
    )
    try:
        english = _english_query(query, cached_only) if looks_polish else ""
    except NotCached:
        return query, "", True
    if not english:
        return query, "", False
    return english, f"Jisho jest słownikiem angielskim - szukam „{english}” (z polskiego „{query}”).", False


def _lesson_names(lessons, cached_only: bool = False) -> tuple[dict[str, str], bool]:
    """(polskie nazwy lekcji Bunpro, czeka na DeepL): "Lekcja 15: Amounts/Counting" -> "Lekcja 15: Ilości...".

    Najpierw ręczne tłumaczenia z imported/lekcje.json; pozostałe - jedno zapytanie
    DeepL na wszystkie nazwy na stronie, potem z cache (`cached_only` - bez DeepL;
    brakujące zostają po angielsku, a "czeka" = True).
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
        return names, False
    try:
        polish = deepl.translate_many(
            list(titles.values()), source_lang="EN", glossary=GRAMMAR_GLOSSARY,
            context="Titles of lessons in a Japanese grammar course. Short, natural Polish titles.",
            cached_only=cached_only,
        )
    except NotCached:
        return names, True
    except Exception:  # noqa: BLE001
        return names, False
    names.update({lesson: f"{lesson.split(': ', 1)[0]}: {pl}" for lesson, pl in zip(titles, polish)})
    return names, False
