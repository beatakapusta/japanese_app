"""Testy JLPT: dane OpenJLPT, generowanie pytań, zapis wyników i strony /testy (bez sieci)."""
import json
import random
import re

import pytest
import requests

from japanese_app.exam import (
    ExamStore,
    KanjiIndex,
    _too_close,
    answer_category,
    build_exam,
    context_question,
    grammar_questions,
    kanji_reading_question,
    locate,
    orthography_question,
    reading_distractors,
)
from japanese_app.grammar import GrammarService
from japanese_app.openjlpt import OPENJLPT_COMMIT, OpenJlpt, Sentence, Word, parse_furigana
from japanese_app.wk_progress import WaniKaniProgress


def entry(word, reading, meaning, pos, furigana):
    ja = re.sub(r"\{([^|}]+)\|[^}]+\}", r"\1", furigana)
    return {"word": word, "reading": reading, "meanings": [meaning], "level": "N5", "pos": pos,
            "examples": [{"ja": ja, "furigana": furigana, "en": f"({meaning})", "tatoeba_id": abs(hash(ja)) % 10**6}]}


VOCAB = [
    entry("先生", "せんせい", "teacher", ["n"], "{先生|せんせい}が{来|き}ました。"),
    entry("学生", "がくせい", "student", ["n"], "{学生|がくせい}が{来|き}ました。"),
    entry("川", "かわ", "river", ["n"], "{川|かわ}がきれいです。"),
    entry("山", "やま", "mountain", ["n"], "{山|やま}が{高|たか}いです。"),
    entry("本", "ほん", "book", ["n"], "この{本|ほん}をください。"),
    entry("会う", "あう", "to meet", ["v5u", "vi"], "{駅|えき}で{友達|ともだち}に{会|あ}う。"),
    entry("合う", "あう", "to fit", ["v5u", "vi"], "{色|いろ}がよく{合|あ}う。"),
    entry("買う", "かう", "to buy", ["v5u", "vt"], "パンを{買|か}う。"),
    entry("言う", "いう", "to say", ["v5u", "vt"], "{名前|なまえ}を{言|い}う。"),
    entry("高い", "たかい", "tall", ["adj-i"], "{山|やま}が{高|たか}い。"),
]


def kanji(ch, on=(), kun=()):
    return {"character": ch, "level": "N5", "onyomi": list(on), "kunyomi": list(kun)}


KANJI = [
    kanji("先", ["セン"], ["さき"]), kanji("生", ["セイ", "ショウ"], ["い.きる", "う.まれる"]),
    kanji("学", ["ガク"]), kanji("来", ["ライ"], ["く.る", "き.たる"]), kanji("川", ["セン"], ["かわ"]),
    kanji("山", ["サン"], ["やま"]), kanji("高", ["コウ"], ["たか.い"]), kanji("本", ["ホン"], ["もと"]),
    kanji("会", ["カイ", "エ"], ["あ.う"]), kanji("合", ["ゴウ", "ガッ"], ["あ.う"]),
    kanji("開", ["カイ"], ["あ.く"]), kanji("明", ["メイ"], ["あ.かり"]), kanji("駅", ["エキ"]),
    kanji("友", ["ユウ"], ["とも"]), kanji("達", ["タツ"], ["-たち"]), kanji("色", ["ショク"], ["いろ"]),
    kanji("買", ["バイ"], ["か.う"]), kanji("言", ["ゲン"], ["い.う"]), kanji("名", ["メイ"], ["な"]),
    kanji("前", ["ゼン"], ["まえ"]),
]


@pytest.fixture
def openjlpt_files(data_dir):
    """Sztuczne pliki OpenJLPT w cache aplikacji - tak, jakby już były pobrane."""
    root = data_dir / "cache" / "openjlpt" / OPENJLPT_COMMIT[:10]
    for kind, level, content in (("vocab", "n5", VOCAB), ("kanji", "n5", KANJI), ("kanji", "n4", [])):
        path = root / kind / f"{level}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
    return data_dir / "cache"


@pytest.fixture
def data(openjlpt_files):
    return OpenJlpt(openjlpt_files)


def by_word(data, word):
    return next(w for w in data.vocab("N5") if w.word == word)


# --- dane ---


def test_parse_furigana():
    assert parse_furigana("{信号|しんごう}が{青|あお}に", "信号が青に") == (
        ("信号", "しんごう"), ("が", ""), ("青", "あお"), ("に", ""))
    assert parse_furigana("", "本だ") == (("本だ", ""),)
    assert parse_furigana("{本|ほん}だ", "別の文") == (("別の文", ""),)  # niezgodne ze zdaniem


def test_locate_checks_reading_and_word_boundaries():
    today = Word("今日", "きょう", ("today",), "N5", ("n",), ())
    other_reading = Sentence("今日は。", "", parse_furigana("{今日|こんにち}は。", "今日は。"))
    assert locate(other_reading, today) is None  # w tym zdaniu czyta się inaczej
    ok = Sentence("今日は雨です。", "", parse_furigana("{今日|きょう}は{雨|あめ}です。", "今日は雨です。"))
    before, target, after = locate(ok, today)
    assert [t["t"] for t in target] == ["今日"] and after[0]["t"] == "は"

    gaku = Word("学", "がく", ("study",), "N5", ("n",), ())
    compound = Sentence("学生です。", "", parse_furigana("{学生|がくせい}です。", "学生です。"))
    assert locate(compound, gaku) is None  # tylko część słowa 学生


def test_reading_distractors_are_typical_mistakes():
    wrong = reading_distractors("せんせい", random.Random(1), count=50)
    assert "せんせい" not in wrong
    assert {"ぜんせい", "せんせ", "せんぜい"} <= set(wrong)  # dźwięczność, długa samogłoska
    assert len(reading_distractors("せんせい", random.Random(1))) == 3


def test_kanji_index_segments_and_swaps(data):
    index = KanjiIndex(data.kanji("N5"))
    assert index.segment("会う", "あう") == [("会", "あ"), ("う", "う")]
    assert index.segment("先生", "せんせい") == [("先", "せん"), ("生", "せい")]
    assert {"合う", "開う", "明う"} <= set(index.swaps("会う", "あう"))
    assert "川生" in index.swaps("先生", "せんせい")


# --- pytania ---


def test_kanji_reading_question(data):
    q = kanji_reading_question(by_word(data, "先生"), random.Random(2))
    assert q.options[q.correct] == "せんせい" and len(set(q.options)) == 4
    assert [t["t"] for t in q.tokens if t["m"] == "u"] == ["先生"]
    assert all(not t["r"] for t in q.tokens if t["m"] == "u")  # czytanie słowa ukryte


def test_orthography_question_uses_same_reading_kanji(data):
    index = KanjiIndex(data.kanji("N5"))
    q = orthography_question(by_word(data, "会う"), random.Random(3), index, {"あう": ["会う", "合う"]})
    assert q.options[q.correct] == "会う"
    assert set(q.options) - {"会う"} <= {"合う", "開う", "明う"}
    assert [t["t"] for t in q.tokens if t["m"] == "u"] == ["あう"]  # słowo podane kaną


def test_context_question_uses_same_part_of_speech(data):
    q = context_question(by_word(data, "買う"), random.Random(4), data.vocab("N5"))
    assert q.options[q.correct] == "買う"
    assert set(q.options) <= {"会う", "合う", "買う", "言う"}  # tylko czasowniki
    assert [t["m"] for t in q.tokens].count("b") == 1


def test_answer_category_and_close_answers():
    assert answer_category("を") == "particle"
    assert answer_category("のほうが") == "expression"
    assert answer_category("座ります") is None  # odmiana konkretnego słowa
    assert answer_category("どこ") is None and answer_category("それ") is None
    assert _too_close("に", "へ") and _too_close("じゃない", "じゃなかった") and not _too_close("を", "で")


def test_grammar_questions_from_own_points(data_dir, tmp_path):
    wk = WaniKaniProgress("", tmp_path / "wk.json")
    questions = grammar_questions(GrammarService(data_dir / "grammar"), "N5", wk, random.Random(5), 6)
    assert questions
    for q in questions:
        assert len(set(q.options)) == 4
        assert [t["m"] for t in q.tokens].count("b") == 1
        kinds = {answer_category(o) for o in q.options}
        assert len(kinds) == 1  # złe odpowiedzi tego samego rodzaju co dobra


def test_build_exam_skips_reported_sentences(data, data_dir, tmp_path):
    wk = WaniKaniProgress("", tmp_path / "wk.json")
    grammar = GrammarService(data_dir / "grammar")
    counts = {"kanji_reading": 3, "orthography": 1, "context": 2}
    questions = build_exam("N5", counts, data, grammar, wk, random.Random(6))
    assert [q.section for q in questions] == ["kanji_reading"] * 3 + ["orthography"] + ["context"] * 2
    assert len({q.source["word"] for q in questions}) == len(questions)  # słowa się nie powtarzają

    blocked = {q.source["key"] for q in questions if q.section == "kanji_reading"}
    again = build_exam("N5", {"kanji_reading": 10}, data, grammar, wk, random.Random(6), blocked=blocked)
    assert not {q.source["key"] for q in again} & blocked


def test_exam_store_roundtrip(data, data_dir, tmp_path):
    wk = WaniKaniProgress("", tmp_path / "wk.json")
    questions = build_exam("N5", {"kanji_reading": 2, "context": 1}, data,
                           GrammarService(data_dir / "grammar"), wk, random.Random(7))
    store = ExamStore(tmp_path / "exams.db")
    exam_id = store.create("N5", questions)
    exam = store.get(exam_id)
    assert not exam.finished and exam.questions[0].options == questions[0].options

    answers = [questions[0].correct, None, (questions[2].correct + 1) % 4]
    store.finish(exam_id, answers)
    exam = store.get(exam_id)
    assert exam.score == 1
    assert exam.by_section() == [("kanji_reading", 1, 2), ("context", 0, 1)]
    assert [e.id for e in store.history()] == [exam_id]

    store.report("context:123")
    assert store.reported() == {"context:123"}


# --- strony ---


def test_exam_flow_in_browser(app, client, openjlpt_files):
    page = client.get("/testy").get_data(as_text=True)
    assert "Testy JLPT" in page and "OpenJLPT" in page

    resp = client.post("/testy", data={"level": "N5", "tryb": "krotki",
                                       "sekcje": ["kanji_reading", "orthography", "context", "grammar"]})
    assert resp.status_code == 302
    take_url = resp.headers["Location"]
    sheet = client.get(take_url).get_data(as_text=True)
    assert "もんだい1" in sheet and 'type="radio"' in sheet

    exam_id = take_url.rstrip("/").split("/")[-1]
    exam = app.config["EXAMS"].get(exam_id)
    answers = {f"q{i}": str(q.correct) for i, q in enumerate(exam.questions)}
    answers["q0"] = str((exam.questions[0].correct + 1) % 4)  # jedna zła odpowiedź
    result = client.post(take_url, data=answers, follow_redirects=True).get_data(as_text=True)
    total = len(exam.questions)
    assert f"{total - 1}/{total}" in result and "Wynik testu N5" in result
    assert client.get(take_url).status_code == 302  # oddanego testu nie da się poprawić

    reported = client.post(f"/testy/{exam_id}/zglos", data={"n": "1"}, follow_redirects=True)
    assert "nie pojawi się już" in reported.get_data(as_text=True)
    assert exam.questions[0].source["key"] in app.config["EXAMS"].reported()

    assert "Twoje wyniki" in client.get("/testy").get_data(as_text=True)


def test_grammar_only_exam_works_offline(client):
    resp = client.post("/testy", data={"level": "N5", "tryb": "krotki", "sekcje": ["grammar"]})
    assert resp.status_code == 302 and "/testy/" in resp.headers["Location"]


def test_vocab_exam_without_data_shows_error(client, monkeypatch):
    def offline(*args, **kwargs):
        raise requests.ConnectionError("brak sieci")

    monkeypatch.setattr(requests, "get", offline)
    resp = client.post("/testy", data={"level": "N5", "tryb": "krotki", "sekcje": ["kanji_reading"]},
                       follow_redirects=True)
    assert "Nie udało się pobrać" in resp.get_data(as_text=True)


def test_nav_links_to_exams(client):
    assert 'href="/testy"' in client.get("/").get_data(as_text=True)


# --- czytanie i słuchanie (JLPTSuccess) ---

from japanese_app.exam import listening_questions, reading_questions  # noqa: E402
from japanese_app.jlptsuccess import JLPTSUCCESS_COMMIT, JlptSuccess  # noqa: E402


def passage(n, mondai, questions=1):
    return {
        "id": f"n5.read.{n:03}", "mondai": mondai, "title_ja": f"テキスト{n}", "ja": f"これは テキスト{n}です。",
        "translation_natural": f"This is text {n}.",
        "questions": [
            {"id": f"n5.read.{n:03}.q{k}", "prompt_ja": f"しつもん{k}", "choices": ["あ", "い", "う", "え"],
             "correctAnswer": "う", "explanation_en": "Because.", "format_role": "primary"}
            for k in range(1, questions + 1)
        ] + [{"id": f"n5.read.{n:03}.qx", "prompt_ja": "おまけ", "choices": ["あ", "い"], "correctAnswer": "あ",
              "format_role": "extra"}],
    }


def listening_item(n, mondai):
    choices = ["はい", "いいえ", "どうも"] if mondai in (3, 4) else ["えき", "カフェ", "がっこう", "うち"]
    return {
        "id": f"n5.listen.{n:03}", "mondai": mondai, "title_ja": f"きく{n}", "prompt_ja": "どこで 会いますか。",
        "script_ja": "男：えきで 会いましょう。", "choices": choices, "correctAnswer": choices[0],
        "explanation_en": "He said the station.", "audio": f"audio/listening/n5.listen.{n:03}.mp3",
        "audio_render_meta": {"voices_used": ["voicevox-speaker-8-春日部つむぎ-ノーマル"]},
    }


@pytest.fixture
def jlptsuccess_files(data_dir):
    root = data_dir / "cache" / "jlptsuccess" / JLPTSUCCESS_COMMIT[:10] / "N5"
    (root / "data").mkdir(parents=True)
    passages = [passage(n, 4) for n in range(1, 5)] + [passage(5, 5, questions=2), passage(6, 6)]
    items = [listening_item(n, 1 + (n - 1) % 4) for n in range(1, 13)]
    (root / "data" / "reading.json").write_text(json.dumps({"passages": passages}, ensure_ascii=False), encoding="utf-8")
    (root / "data" / "listening.json").write_text(json.dumps({"items": items}, ensure_ascii=False), encoding="utf-8")
    audio = root / "audio" / "listening"
    audio.mkdir(parents=True)
    (audio / "n5.listen.001.mp3").write_bytes(b"ID3fake-mp3")
    return data_dir / "cache"


def test_reading_follows_exam_plan(jlptsuccess_files):
    texts = JlptSuccess(jlptsuccess_files)
    questions = reading_questions(texts, "N5", True, random.Random(1), set())
    assert [q.mondai for q in questions] == [4, 4, 4, 5, 5, 6]  # 3 krótkie, 1 średnia (2 pytania), 1 informacja
    assert all(q.passage and q.options[q.correct] == "う" for q in questions)
    assert not any("おまけ" in q.tokens[0]["t"] for q in questions)  # bez pytań dodatkowych
    assert len({q.passage["id"] for q in questions}) == 5


def test_listening_follows_exam_plan_and_keeps_spoken_order(jlptsuccess_files):
    texts = JlptSuccess(jlptsuccess_files)
    questions = listening_questions(texts, "N5", False, random.Random(2), set())
    assert [q.mondai for q in questions] == [1, 1, 2, 3, 4]
    spoken = [q for q in questions if q.spoken_choices]
    assert [q.mondai for q in spoken] == [3, 4]
    assert all(q.options == ["はい", "いいえ", "どうも"] for q in spoken)  # kolejność jak w nagraniu
    assert all(q.voices == ["春日部つむぎ"] and q.script for q in questions)


def test_reading_and_listening_only_for_n5_and_n4(jlptsuccess_files):
    texts = JlptSuccess(jlptsuccess_files)
    assert texts.reading("N3") == [] and texts.listening("N1") == []
    assert reading_questions(texts, "N3", True, random.Random(1), set()) == []


def n4_listening(n, title, choices, answer=None):
    return {"id": f"n4.listen.{n:03}", "format": "task", "title_ja": title, "prompt_ja": "なにを かいましたか。",
            "script_ja": "男：パンを ふたつ ください。", "choices": choices, "correctAnswer": answer or choices[0],
            "explanation_en": "Two.", "audio": f"audio/listening/n4.listen.{n:03}.mp3", "voice": "synthetic"}


@pytest.fixture
def n4_files(jlptsuccess_files):
    root = jlptsuccess_files / "jlptsuccess" / JLPTSUCCESS_COMMIT[:10] / "N4"
    (root / "data").mkdir(parents=True)
    passages = [
        {"id": f"n4.read.{n:03}", "level": level, "title_ja": f"よみもの{n}", "ja": f"きょうは 雨です。{n}",
         "questions": [
             {"id": f"n4.read.{n:03}.q1", "prompt_ja": "てんきは？", "choices": ["雨", "雪", "晴れ", "くもり"],
              "correctAnswer": "雨", "format_role": "primary"},
             {"id": f"n4.read.{n:03}.q2", "prompt_ja": "いつ？", "choices": ["きょう", "あした", "きのう", "あさって"],
              "correctAnswer": "きょう", "format_role": "extra"},
         ]}
        for n, level in enumerate(["easy", "easy", "medium", "hard", "medium"], start=1)
    ]
    good = ["パンを ひとつ", "パンを ふたつ", "パンを みっつ", "なにも かいませんでした"]
    items = ([n4_listening(n, "何を 買いましたか", good, good[1]) for n in range(1, 5)]
             + [n4_listening(n, "どこで 会いますか", ["えき", "カフェ", "ほんや", "ぎんこう"]) for n in range(5, 9)]
             + [n4_listening(9, "どこで 会いますか", ["えき", "えき", "カフェ", "ほんや"]),  # dwie takie same
                n4_listening(10, "なんと いいましたか", ["evening", "てんき", "りょこう", "しごと"])])  # angielski
    (root / "data" / "reading.json").write_text(json.dumps({"passages": passages}, ensure_ascii=False), encoding="utf-8")
    (root / "data" / "listening.json").write_text(json.dumps({"items": items}, ensure_ascii=False), encoding="utf-8")
    audio = root / "audio" / "listening"
    audio.mkdir(parents=True)
    (audio / "n4.listen.001.mp3").write_bytes(b"ID3-n4")
    return jlptsuccess_files


def test_n4_skips_broken_recordings_and_mixes_dialogue_types(n4_files):
    texts = JlptSuccess(n4_files)
    assert [i.id for i in texts.listening("N4")] == [f"n4.listen.{n:03}" for n in range(1, 9)]
    questions = listening_questions(texts, "N4", True, random.Random(3), set())
    assert len(questions) == 6 and {q.mondai for q in questions} == {1}
    shopping = [q.options[q.correct] == "パンを ふたつ" for q in questions]
    assert shopping.count(True) == 3  # po równo z obu rodzajów dialogów, nie 6 zakupów z rzędu


def test_n4_reading_uses_extra_questions_and_short_long_passages(n4_files):
    texts = JlptSuccess(n4_files)
    questions = reading_questions(texts, "N4", True, random.Random(1), set())
    assert [q.mondai for q in questions] == [4, 4, 4, 4, 5, 5, 5, 5]  # 2 krótkie + 2 dłuższe, po 2 pytania
    assert len({q.passage["id"] for q in questions}) == 4


def test_n4_exam_in_browser_with_audio_and_polish_passage(app, client, n4_files):
    from fakes import FakeDeepL

    deepl = FakeDeepL()
    app.config["DEEPL"] = deepl
    take = client.post("/testy", data={"level": "N4", "tryb": "krotki",
                                       "sekcje": ["reading", "listening"]}).headers["Location"]
    sheet = client.get(take).get_data(as_text=True)
    assert "<audio" in sheet and "JLPT N4 Tutor" in sheet and "VOICEVOX" not in sheet
    assert client.get("/testy/nagranie/n4.listen.001").data == b"ID3-n4"
    result = client.post(take, data={}, follow_redirects=True).get_data(as_text=True)
    assert "PL:きょうは 雨です。" in result  # czytanka N4 przetłumaczona z japońskiego
    assert any(texts and texts[0].startswith("きょうは") for texts, _ in deepl.calls)


def test_exam_with_reading_and_listening_in_browser(app, client, jlptsuccess_files):
    resp = client.post("/testy", data={"level": "N5", "tryb": "krotki", "sekcje": ["reading", "listening"]})
    take_url = resp.headers["Location"]
    sheet = client.get(take_url).get_data(as_text=True)
    assert "これは テキスト" in sheet and "<audio" in sheet and "Odsłuchaj odpowiedzi" in sheet
    assert "VOICEVOX:春日部つむぎ" in sheet

    exam = app.config["EXAMS"].get(take_url.rstrip("/").split("/")[-1])
    answers = {f"q{i}": str(q.correct) for i, q in enumerate(exam.questions)}
    result = client.post(take_url, data=answers, follow_redirects=True).get_data(as_text=True)
    text = re.sub(r"<[^>]+>", "", result)  # kanji są klikalnymi <span>
    assert "Transkrypcja" in result and "えきで 会いましょう" in text
    assert '<span class="kanji-lookup" role="button" tabindex="0">会</span>' in result
    assert f"{len(exam.questions)}/{len(exam.questions)}" in result


def test_exam_audio_route(client, jlptsuccess_files):
    resp = client.get("/testy/nagranie/n5.listen.001")
    assert resp.status_code == 200 and resp.data == b"ID3fake-mp3" and resp.mimetype == "audio/mpeg"
    assert client.get("/testy/nagranie/..%2F..%2Fsecret").status_code == 404
    assert client.get("/testy/nagranie/n5.listen.999").status_code == 404


def test_word_meanings_and_passages_translated_on_result(app, client, openjlpt_files, jlptsuccess_files):
    from fakes import FakeDeepL

    app.config["DEEPL"] = FakeDeepL()
    take = client.post("/testy", data={"level": "N5", "tryb": "krotki",
                                       "sekcje": ["kanji_reading", "reading"]}).headers["Location"]
    result = client.post(take, data={}, follow_redirects=True).get_data(as_text=True)
    assert any(f"– PL:{e['meanings'][0]}" in result for e in VOCAB)  # znaczenie słowa po polsku
    assert "PL:This is text" in result  # tłumaczenie czytanki
