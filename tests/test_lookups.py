"""Sprawdzone znaki: zapis kliknięć, znaczenia (Jisho / kanjiapi), fiszki na stronie głównej."""
import time

from fakes import FakeDeepL

from japanese_app.lookups import LookupResolver, LookupStore
from japanese_app.web.app import kanji_lookup


def test_store_records_counts_and_orders(tmp_path):
    store = LookupStore(tmp_path / "l.db")
    assert store.record("聞", "word", "キ")
    assert store.record("通", "kanji")
    assert store.record("聞", "word")  # drugi raz - licznik, czytanie zostaje
    assert not store.record("です", "word")  # bez kanji
    assert not store.record("通過", "kanji")  # "kanji" to jeden znak
    items = store.recent()
    assert [i["text"] for i in items] == ["聞", "通"]
    assert items[0]["count"] == 2 and items[0]["reading"] == "き"  # czytanie hiraganą
    store.remove("通")
    assert [i["text"] for i in store.recent()] == ["聞"]


class FakeKanji:
    def details(self, ch):
        return {"kanji": ch, "meanings": ["pass through", "commute"], "on_readings": ["ツウ", "ツ"],
                "kun_readings": ["とお.る", "かよ.う"]}


class FakeJisho:
    def search(self, keyword, limit=None):
        return [
            {"japanese": [{"word": "新聞", "reading": "しんぶん"}], "senses": [{"english_definitions": ["newspaper"]}]},
            {"japanese": [{"word": "聞く", "reading": "きく"}], "senses": [{"english_definitions": ["to hear", "to listen"]}]},
        ]


def test_resolver_finds_dictionary_form_of_word(tmp_path):
    store = LookupStore(tmp_path / "l.db")
    store.record("聞", "word", "き")
    resolver = LookupResolver(store, FakeKanji(), FakeJisho(), FakeDeepL())
    resolver._resolve("聞")
    item = store.get("聞")
    assert (item["lemma"], item["lemma_reading"]) == ("聞く", "きく")  # nie 新聞
    assert item["meaning"] == "PL:to hear; to listen"


def test_resolver_kanji_info(tmp_path):
    store = LookupStore(tmp_path / "l.db")
    store.record("通", "kanji")
    info = LookupResolver(store, FakeKanji(), FakeJisho()).kanji_info("通")
    assert info["on"] == ["ツウ", "ツ"] and info["kun"] == ["とおる", "かよう"]  # bez kropek KANJIDIC
    assert info["meaning"] == "pass through, commute"  # bez DeepL po angielsku
    assert store.get("通")["reading"] == "ツウ、ツ · とおる、かよう"


def test_kanji_lookup_filter_wraps_kanji_and_escapes():
    html = str(kanji_lookup("<b>通る</b>"))
    assert html == ('&lt;b&gt;<span class="kanji-lookup" role="button" tabindex="0">通</span>'
                    'る&lt;/b&gt;')


def test_api_records_lookups_and_home_shows_cards(app, client):
    resp = client.post("/api/sprawdzone", json={"kind": "kanji", "text": "通"})
    assert resp.status_code == 200 and resp.get_json()["on"] == ["テ"]  # KanjiService z conftest
    assert client.post("/api/sprawdzone", json={"kind": "word", "text": "聞", "reading": "き"}).get_json() == {"ok": True}
    assert client.post("/api/sprawdzone", json={"kind": "word", "text": "abc"}).status_code == 400

    time.sleep(0.2)  # znaczenie słowa uzupełnia się w tle (Jisho w testach zwraca pustą listę)
    home = client.get("/").get_data(as_text=True)
    assert "Sprawdzane znaki" in home and 'id="lookup-counter"' in home and "1/2" in home
    assert "Znam już" in home

    client.post("/sprawdzone/usun", data={"text": "聞", "next": "/"})
    assert [i["text"] for i in app.config["LOOKUPS"].store.recent()] == ["通"]


def test_home_without_lookups_has_no_cards(client):
    assert "Sprawdzane znaki" not in client.get("/").get_data(as_text=True)


def test_exam_and_examples_use_clickable_kanji(client):
    page = client.get("/jlpt/N5/grammar").get_data(as_text=True)
    assert "data-lookup-url=" in page
