"""Listy słówek per poziom (OpenJLPT): części mowy, szukanie, strony, polskie znaczenia w tle."""
from fakes import FakeDeepL
from test_exam import VOCAB, by_word, data, openjlpt_files  # noqa: F401 - fixtury

from japanese_app.vocab import kanji_known, matches, paginate, pos_labels


def test_pos_labels_in_polish():
    assert pos_labels(("v5u", "vi")) == ["czasownik -u"]
    assert pos_labels(("n", "vs")) == ["rzeczownik", "czasownik z する"]
    assert pos_labels(("n-suf",)) == ["przyrostek"] and pos_labels(("num",)) == ["liczebnik"]
    assert pos_labels(("adj-i",)) == ["przymiotnik -i"] and pos_labels(("adv-to",)) == ["przysłówek"]


def test_search_by_writing_reading_romaji_and_english(data):
    meet = by_word(data, "会う")
    assert all(matches(meet, q) for q in ("会", "あう", "au", "meet", ""))
    assert not matches(by_word(data, "高い"), "all")  # "tall" - angielskie od początku słowa


def test_pagination_window():
    page = paginate(list(range(1000)), 9, per_page=60)
    assert (page.number, page.pages, page.first, page.last) == (9, 17, 481, 540)
    assert page.window() == [1, None, 7, 8, 9, 10, 11, None, 17]
    assert paginate([], 3).pages == 1 and paginate([], 3).first == 0


def test_kanji_known_needs_all_kanji(data, set_progress):
    wk = set_progress({"先": "known", "生": "apprentice", "本": "known"})
    assert kanji_known(by_word(data, "本"), wk)
    assert not kanji_known(by_word(data, "先生"), wk)


def test_vocab_page_english_first_then_polish(app, client, openjlpt_files):
    deepl = FakeDeepL()
    app.config["DEEPL"] = deepl
    first = client.get("/jlpt/N5/slowka").get_data(as_text=True)
    assert deepl.calls == [] and "teacher" in first and 'data-deferred="/jlpt/N5/slowka?strona=1&amp;pelne=1"' in first
    assert "rzeczownik" in first and "czasownik -u" in first
    full = client.get("/jlpt/N5/slowka?pelne=1").get_data(as_text=True)
    assert "PL:teacher" in full and "data-deferred=" not in full
    assert len(deepl.calls) == 1  # cała strona jednym zapytaniem


def test_vocab_search_and_example_translation(app, client, openjlpt_files):
    body = client.get("/jlpt/N5/slowka?q=kau").get_data(as_text=True)
    assert "Znaleziono 1" in body and "パンを" in body
    app.config["DEEPL"] = FakeDeepL()
    index = [e["word"] for e in VOCAB].index("買う")
    assert client.get(f"/api/jlpt/N5/slowka/{index}/przyklad").get_json() == {"text": "PL:(to buy)", "lang": "pl"}
    assert client.get("/api/jlpt/N5/slowka/999/przyklad").status_code == 404


def test_level_page_links_to_vocab(client):
    assert 'href="/jlpt/N4/slowka"' in client.get("/jlpt/N4").get_data(as_text=True)
