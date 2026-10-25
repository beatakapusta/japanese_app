"""Listy słówek per poziom (OpenJLPT): części mowy, szukanie, strony, polskie znaczenia w tle."""
import re

from fakes import FakeDeepL
from test_exam import VOCAB, by_word, data, openjlpt_files  # noqa: F401 - fixtury

from japanese_app.furigana import has_japanese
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


class PolishDeepL(FakeDeepL):
    """Polskie zapytania -> angielskie (jak DeepL z target_lang=EN-US); reszta jak FakeDeepL."""
    WORDS = {"kupić": "to buy", "rzeka": "river", "dom": "house"}

    def translate_many(self, texts, cached_only=False, **kwargs):
        if kwargs.get("target_lang") == "EN-US":
            self.calls.append((list(texts), "EN-US"))
            return [self.WORDS.get(t, t) for t in texts]
        return super().translate_many(texts, cached_only=cached_only, **kwargs)


def test_vocab_search_in_polish_full_width_and_other_levels(app, client, openjlpt_files):
    app.config["DEEPL"] = PolishDeepL()
    body = client.get("/jlpt/N5/slowka?q=kupić").get_data(as_text=True)
    assert "Znaleziono 1" in body and "パンを" in body and "Szukam po angielsku: „to buy”" in body
    assert "Znaleziono 1" in client.get("/jlpt/N5/slowka?q=rzeka").get_data(as_text=True)
    assert "Znaleziono 1" in client.get("/jlpt/N5/slowka?q=ｋａｕ").get_data(as_text=True)  # pełna szerokość
    # "dom" po polsku = house; nie łapie angielskich słów zaczynających się na "dom"
    assert "nic nie pasuje do „dom”" in client.get("/jlpt/N5/slowka?q=dom").get_data(as_text=True)


def test_polish_vocab_search_without_deepl_explains(client, openjlpt_files):
    body = client.get("/jlpt/N5/slowka?q=kupić").get_data(as_text=True)
    assert "Szukanie po polsku działa z kluczem DeepL" in body


def test_header_search_shows_jlpt_words_from_downloaded_lists(app, client, openjlpt_files):
    body = client.get("/search?q=yama").get_data(as_text=True)
    assert "Słownictwo JLPT (1)" in body and 'href="/jlpt/N5/slowka?q=%E5%B1%B1"' in body
    app.config["DEEPL"] = PolishDeepL()
    assert "Słownictwo JLPT (1)" in client.get("/search?q=rzeka").get_data(as_text=True)


def test_header_search_box_only_keeps_its_own_query(client, openjlpt_files):
    assert 'name="q" value="yama"' in client.get("/search?q=yama").get_data(as_text=True)
    page = client.get("/jlpt/N5/slowka?q=yama").get_data(as_text=True)
    assert page.count('value="yama"') == 1  # tylko pole listy słówek, nie wyszukiwarka w nagłówku


def test_grammar_list_filter_uses_full_search(client):
    ids = client.get("/api/jlpt/N5/grammar/szukaj?q=ｗａ").get_json()["ids"]
    assert "n5-001" in ids  # は przez romaji pełnej szerokości
    assert client.get("/api/jlpt/N5/grammar/szukaj?q=").get_json() == {"ids": []}


def test_search_fields_have_no_examples(client, openjlpt_files):
    for url in ("/", "/jlpt/N5/grammar", "/jlpt/N5/slowka"):
        page = client.get(url).get_data(as_text=True)
        placeholders = re.findall(r'placeholder="([^"]*)"', page)
        assert placeholders and not [p for p in placeholders if "np." in p or "„" in p or has_japanese(p)]
