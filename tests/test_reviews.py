"""Powtórki gramatyki: SRS, pytania z luką, import danych ćwiczeń, strony."""
import random
import re
from datetime import datetime, timedelta, timezone

import pytest

from japanese_app.grammar import CLOZE_BLANK, GrammarExample, GrammarPoint, GrammarService
from japanese_app.grammar_importer import _cloze_fields
from japanese_app.reviews import build_question, cloze_for, cloze_tokens, tense_pl
from japanese_app.srs import DONE_STAGE, GrammarSrs
from japanese_app.wk_progress import WaniKaniProgress

NOW = datetime.now(timezone.utc)


@pytest.fixture
def srs(tmp_path):
    return GrammarSrs(tmp_path / "srs.db")


@pytest.fixture
def no_progress(tmp_path):
    return WaniKaniProgress("", tmp_path / "wk.json")


# --- SRS ---

def test_new_item_is_due_now_and_climbs_stages(srs):
    srs.add("N5", "n5-001")
    srs.add("N5", "n5-001")  # drugi raz nic nie zmienia
    assert [i.point_id for i in srs.due()] == ["n5-001"]
    item = srs.record("N5", "n5-001", correct=True, now=NOW)
    assert item.stage == 1 and item.next_review_at == NOW + timedelta(hours=4)
    assert not srs.due(NOW) and srs.due(NOW + timedelta(hours=4))
    assert item.next_review_text(NOW) == "za 4 h"


def test_wrong_answer_drops_two_stages_and_last_stage_finishes(srs):
    srs.add("N4", "x")
    for _ in range(5):
        srs.record("N4", "x", correct=True, now=NOW)
    assert srs.record("N4", "x", correct=False, now=NOW).stage == 3
    for _ in range(DONE_STAGE - 3):
        item = srs.record("N4", "x", correct=True, now=NOW)
    assert item.done and item.group[1] == "Zapamiętane"
    assert not srs.due(NOW + timedelta(days=999))
    assert (item.correct, item.incorrect) == (5 + DONE_STAGE - 3, 1)


def test_learned_ids_summary_and_remove(srs):
    srs.add("N5", "a")
    srs.add("N4", "b")
    srs.record("N4", "b", correct=True, now=NOW)
    assert srs.learned_ids() == {("N5", "a"), ("N4", "b")}
    summary = srs.summary()
    assert summary["total"] == 2 and summary["due"] == 1
    assert summary["groups"]["new"] == 1 and summary["groups"]["learning"] == 1
    srs.remove("N5", "a")
    assert srs.learned_ids() == {("N4", "b")}


# --- pytania ---

def point(pattern_title, *examples):
    return GrammarPoint(id="p", level="N5", title=pattern_title, examples=list(examples))


def test_pattern_variants_strip_noise_and_split_variants():
    assert point("~わりに(は) (jak na...)").pattern_variants == ["わりに"]
    assert sorted(GrammarPoint(id="x", level="N1", title="x", pattern="如く・如き・如し").pattern_variants) == [
        "如き", "如く", "如し"]


def test_cloze_prefers_bunpro_data_then_pattern():
    bunpro = GrammarExample(jp="鳥が飛んでいく。", cloze=f"鳥が{CLOZE_BLANK}。", answers=["飛んでいく", "とんでいく"])
    assert cloze_for(bunpro, point("ていく")) == (f"鳥が{CLOZE_BLANK}。", ["飛んでいく", "とんでいく"])
    own = GrammarExample(jp="私は学生です。", kana="わたしはがくせいです。")
    assert cloze_for(own, point("は (partykuła tematu)")) == (f"私{CLOZE_BLANK}学生です。", ["は"])
    assert cloze_for(GrammarExample(jp="猫がいる。"), point("ても")) is None


def test_cloze_tokens_keep_readings_outside_blank(no_progress):
    example = GrammarExample(jp="私は学生です。", kana="わたしはがくせいです。")
    tokens = cloze_tokens(example, f"私{CLOZE_BLANK}学生です。", no_progress)
    assert [(t.text, t.reading, t.blank) for t in tokens] == [
        ("私", "わたし", False), ("", "", True), ("学生", "がくせい", False), ("です。", "", False)]
    # luka nachodzi na blok kanji -> ten blok traci czytanie, reszta zostaje
    example = GrammarExample(jp="鳥が飛んでいく。", kana="とりがとんでいく。")
    tokens = cloze_tokens(example, f"鳥が{CLOZE_BLANK}。", no_progress)
    assert [(t.text, t.blank) for t in tokens] == [("鳥", False), ("が", False), ("", True), ("。", False)]
    assert tokens[0].reading == "とり"


def test_question_prefers_readable_sentence_and_falls_back_to_meaning(tmp_path):
    wk = WaniKaniProgress("", tmp_path / "wk.json")
    from japanese_app.wk_progress import KanjiProgress
    wk._kanji = {"私": KanjiProgress("私", 1, "known", 5), "鬱": KanjiProgress("鬱", 60, "locked", None)}
    wk._updated_at = NOW
    p = point("は (x)", GrammarExample(jp="鬱はいやだ。"), GrammarExample(jp="私はげんき。"))
    for seed in range(5):
        assert build_question(p, wk, random.Random(seed)).example.jp == "私はげんき。"
    meaning = build_question(point("ても (x)", GrammarExample(jp="猫だ。")), wk)
    assert meaning.kind == "meaning" and meaning.example.jp == "猫だ。"


def test_tense_labels_in_polish():
    assert tense_pl("Non-past, Standard") == "czas nieprzeszły, forma zwykła"
    assert tense_pl("Request") == "prośba"
    assert tense_pl("[casual], Emphatic") == "potocznie, z naciskiem"


def test_importer_keeps_cloze_answers_prompt_and_near_misses():
    question = {
        "question_type": "cloze", "answer": "もっていく", "kanji_answer": "持（も）っていく",
        "word_prompt": "持（も）つ", "tense": "Standard",
        "alternate_answers": {"もちにいく": {"en": "Try a different grammar structure.", "es": "..."}},
    }
    fields = _cloze_fields(question, "お弁当（べんとう）を____から。")
    assert fields["cloze"] == f"お弁当を{CLOZE_BLANK}から。"
    assert fields["answers"] == ["持っていく", "もっていく"]
    assert (fields["prompt"], fields["prompt_kana"], fields["tense"]) == ("持つ", "もつ", "Standard")
    assert fields["near_misses"] == {"もちにいく": "Try a different grammar structure."}


# --- strony ---

def test_add_review_from_point_page_and_answer(app, client):
    page = client.get("/jlpt/N5/grammar/n5-001").data.decode()
    assert "Nauczone - dodaj do powtórek" in page
    client.post("/powtorki/dodaj", data={"level": "N5", "point_id": "n5-001", "next": "/jlpt/N5/grammar/n5-001"})
    assert "Powtórki <span" in client.get("/").data.decode()  # licznik w menu
    assert "Nowe</strong> · następna teraz" in client.get("/jlpt/N5/grammar/n5-001").data.decode()

    session_page = client.get("/powtorki/sesja").data.decode()
    assert 'class="cloze-blank"' in session_page and "const ANSWERS" in session_page
    answers = re.search(r"const ANSWERS = (\[.*?\]);", session_page).group(1)
    assert '"は"' in answers or "\\u306f" in answers

    client.post("/powtorki/odpowiedz", data={"level": "N5", "point_id": "n5-001", "correct": "1"})
    item = app.config["SRS"].get("N5", "n5-001")
    assert item.stage == 1 and item.correct == 1
    done = client.get("/powtorki/sesja").data.decode()
    assert "Wszystkie powtórki zrobione" in done and "✓ 1" in done


def test_learned_point_leaves_plan_and_gets_badge(app, client, set_progress):
    set_progress({ch: "known" for ch in "私学生今日寒山田先猫雨降語本水"})
    plan_before = client.get("/plan").data.decode()
    client.post("/powtorki/dodaj", data={"level": "N5", "point_id": "n5-001"})
    plan_after = client.get("/plan").data.decode()
    assert "już w powtórkach" in plan_after and "już w powtórkach" not in plan_before
    assert "w powtórkach</span>" in client.get("/jlpt/N5/grammar").data.decode()
    dashboard = client.get("/powtorki").data.decode()
    assert "Zacznij powtórki (1)" in dashboard
    client.post("/powtorki/usun", data={"level": "N5", "point_id": "n5-001"})
    assert not app.config["SRS"].learned_ids()


def test_add_ignores_unknown_points(app, client):
    client.post("/powtorki/dodaj", data={"level": "N5", "point_id": "nie-ma"})
    client.post("/powtorki/dodaj", data={"level": "N9", "point_id": "n5-001"})
    assert not app.config["SRS"].learned_ids()


def test_meaning_question_for_point_without_cloze(app, client, data_dir):
    grammar = app.config["GRAMMAR"]
    target = next(p for lvl in ("N5", "N4", "N3", "N2", "N1") for p in grammar.by_level(lvl)
                  if not any(cloze_for(ex, p) for ex in p.examples))
    client.post("/powtorki/dodaj", data={"level": target.level, "point_id": target.id})
    page = client.get("/powtorki/sesja").data.decode()
    assert "Co znaczy ten wzorzec?" in page and "Pamiętam" in page


def test_own_grammar_mostly_has_cloze(data_dir):
    service = GrammarService(data_dir / "grammar")
    points = [p for lvl in ("N5", "N4", "N3", "N2", "N1") for p in service.by_level(lvl)]
    with_cloze = [p for p in points if any(cloze_for(ex, p) for ex in p.examples)]
    assert len(with_cloze) / len(points) > 0.7


# --- romaji w polu odpowiedzi ---

def test_kanji_answer_depends_on_known_kanji(tmp_path):
    from japanese_app.reviews import Question, kanji_answer
    from japanese_app.wk_progress import KanjiProgress

    wk = WaniKaniProgress("", tmp_path / "wk.json")
    question = Question("cloze", point("ていく"), None, answers=["持っていく", "もっていく"])
    assert kanji_answer(question, wk) == ("持っていく", False)  # bez danych WaniKani
    wk._kanji = {"持": KanjiProgress("持", 10, "known", 5)}
    wk._updated_at = NOW
    assert kanji_answer(question, wk) == ("持っていく", True)
    assert kanji_answer(Question("cloze", point("だ"), None, answers=["だ"]), wk) == ("", False)


def test_review_page_has_romaji_input(app, client):
    client.post("/powtorki/dodaj", data={"level": "N5", "point_id": "n5-001"})
    page = client.get("/powtorki/sesja").data.decode()
    assert "js/romaji-input.js" in page and "attachRomajiInput" in page
    assert r'"tsu": "\u3064"' in page  # tabela romaji z serwera (tojson koduje kanę jako \uXXXX)


@pytest.mark.skipif(not __import__("shutil").which("node"), reason="brak Node.js")
def test_romaji_input_js_matches_expected_kana(tmp_path):
    import json
    import subprocess
    from pathlib import Path

    from japanese_app.romaji import ROMAJI_TABLE

    script = Path(__file__).parent.parent / "japanese_app/web/static/js/romaji-input.js"
    runner = tmp_path / "run.js"
    runner.write_text(
        "const fs=require('fs');eval(fs.readFileSync(process.argv[2],'utf8')+';globalThis.r=romajiToKana;');"
        "const t=JSON.parse(fs.readFileSync(process.argv[3],'utf8'));"
        "let typed='';for(const ch of 'motteiku'){typed=r(typed+ch,t);}"
        "console.log(JSON.stringify({typed, words:['konnichiwa','onna','kinn','shinbun','ra-men'].map(w=>r(w,t,true)),"
        "pending:r('kon',t)}));",
        encoding="utf-8",
    )
    table = tmp_path / "table.json"
    table.write_text(json.dumps(ROMAJI_TABLE, ensure_ascii=False), encoding="utf-8")
    out = json.loads(subprocess.run(["node", str(runner), str(script), str(table)],
                                    capture_output=True, text=True, encoding="utf-8", check=True).stdout)
    assert out["typed"] == "もっていく"
    assert out["words"] == ["こんにちわ", "おんな", "きん", "しんぶん", "らーめん"]
    assert out["pending"] == "こn"  # n czeka na kolejną literę


def test_learned_points_are_tinted_on_level_page_and_list(client):
    assert "✓ w powtórkach" not in client.get("/jlpt/N5").data.decode()
    client.post("/powtorki/dodaj", data={"level": "N5", "point_id": "n5-001", "next": "/"})
    for url in ("/jlpt/N5", "/jlpt/N5/grammar"):
        body = client.get(url).data.decode()
        assert body.count("✓ w powtórkach") == 1 and "bg-violet-50" in body


def test_wrong_answer_is_explained():
    from japanese_app.grammar import GrammarExample, GrammarPoint
    from japanese_app.reviews import explain_answer

    sore = GrammarPoint(id="sore", level="N5", title="それ", pattern="それ", meaning="to (przy tobie)",
                        structure="Demonstrative noun", explanation="Wskazuje rzecz blisko słuchacza.\n\nDalej.")
    kore = GrammarPoint(id="kore", level="N5", title="これ", pattern="これ", meaning="to (przy mnie)")
    ex = GrammarExample(jp="それも本です。", cloze="＿＿も本です。", answers=["それ"], tense="Near the listener")

    result = explain_answer(sore, ex, "これ", ["それ"], other=kore, difference="これ - blisko mówiącego",
                            explanation=sore.explanation)
    assert result.wrong == ["„これ” to inny punkt gramatyki: これ – to (przy mnie).", "Różnica: これ - blisko mówiącego."]
    assert result.right == ["それ: to (przy tobie).", "Budowa: Zaimek wskazujący.",
                            "W tym zdaniu: blisko słuchacza.", "Wskazuje rzecz blisko słuchacza."]
    # "Nie wiem" - bez części o złej odpowiedzi
    assert explain_answer(sore, ex, "", ["それ"]).wrong == []
    # podpowiedź Bunpro do konkretnej odpowiedzi ma pierwszeństwo
    assert explain_answer(sore, ex, "あれ", ["それ"], near_miss_hint="Za daleko.").wrong == ["Za daleko."]


def test_review_question_has_no_hint_and_explains_wrong_answers(app, client):
    """Wskazówka (np. "blisko słuchacza") dublowała "Podpowiedź: jaka gramatyka?" - jest dopiero w wyjaśnieniu."""
    grammar = app.config["GRAMMAR"]
    target = next(p for p in grammar.by_level("N5") if any(cloze_for(ex, p) for ex in p.examples))
    for ex in target.examples:
        ex.tense = "Near the listener"
    client.post("/powtorki/dodaj", data={"level": "N5", "point_id": target.id})
    page = client.get("/powtorki/sesja").data.decode()
    assert "Wskazówka" not in page and "blisko słuchacza" not in page
    assert "/api/powtorki/wyjasnienie" in page
    index = next(i for i, ex in enumerate(target.examples) if cloze_for(ex, target))
    data = client.get("/api/powtorki/wyjasnienie",
                      query_string={"level": "N5", "point_id": target.id, "ex": index, "odp": "ぬ"}).get_json()
    assert data["wrong"] and "W tym zdaniu: blisko słuchacza." in data["right"]
    assert client.get("/api/powtorki/wyjasnienie", query_string={"level": "N5", "point_id": "nie-ma"}).status_code == 404


def test_other_form_of_the_same_point_is_almost_not_wrong():
    """"です / だ": zdanie z だ, odpowiedź です - to też ten punkt, więc "Prawie", nie błąd."""
    from japanese_app.grammar import GrammarExample, GrammarPoint
    from japanese_app.reviews import Question, other_forms_hints

    desu_da = GrammarPoint(id="desu-da", level="N5", title="です / だ (jest)")
    ex = GrammarExample(jp="これは本だ。")
    hints = other_forms_hints(Question("cloze", desu_da, ex, answers=["だ"]))
    assert list(hints) == ["です"] and "to też forma tego punktu" in hints["です"]
    assert other_forms_hints(Question("meaning", desu_da, ex)) == {}
