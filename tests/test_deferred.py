"""Strony bez czekania na sieć: najpierw to, co jest w cache, resztę doładowuje deferred.js."""
import pytest
from fakes import FakeDeepL
from test_grammar import bunpro_point
from test_translation_quality import GLOSSARY, scripted_client

from japanese_app.grammar_importer import merge_into_grammar_files
from japanese_app.jisho import JishoClient
from japanese_app.kanji import KanjiService
from japanese_app.translator.cache import NotCached


def test_deepl_cached_only_never_calls_api(tmp_path):
    client, log = scripted_client(tmp_path)
    with pytest.raises(NotCached):
        client.translate_one("the topic", glossary=GLOSSARY, cached_only=True)
    assert log == {"glossaries": [], "translate": [], "deleted": []}  # ani glosariusza, ani tłumaczenia
    client.translate_one("the topic", glossary=GLOSSARY)
    assert client.translate_one("the topic", glossary=GLOSSARY, cached_only=True) == "PL:the topic"
    assert len(log["translate"]) == 1


@pytest.fixture
def bunpro_app(app, data_dir):
    merge_into_grammar_files([bunpro_point("だ")], data_dir / "grammar")
    app.config["GRAMMAR"].reload()
    app.config["DEEPL"] = FakeDeepL()
    return app


def test_grammar_page_shows_english_first_and_polish_after_full_load(bunpro_app, client):
    deepl = bunpro_app.config["DEEPL"]
    first = client.get("/jlpt/N5/grammar/だ").get_data(as_text=True)
    assert deepl.calls == []  # strona nie czekała na DeepL
    assert 'data-deferred="/jlpt/N5/grammar/%E3%81%A0?pelne=1"' in first
    assert "An explanation." in first and "Tłumaczę na polski" in first

    full = client.get("/jlpt/N5/grammar/だ?pelne=1").get_data(as_text=True)
    assert "PL:An explanation." in full and "PL:It is me." in full
    assert "data-deferred=" not in full  # pełna wersja nie doładowuje się w kółko
    assert 'id="point-main"' in full  # fragment, który podmienia deferred.js

    again = client.get("/jlpt/N5/grammar/だ").get_data(as_text=True)
    assert "PL:An explanation." in again and "data-deferred=" not in again  # z cache od razu


def test_review_translation_loads_in_background(bunpro_app, client):
    client.post("/powtorki/dodaj", data={"level": "N5", "point_id": "だ", "next": "/"})
    for item in bunpro_app.config["SRS"].due():
        if item.point_id != "だ":
            bunpro_app.config["SRS"].remove(item.level, item.point_id)
    page = client.get("/powtorki/sesja").get_data(as_text=True)
    assert bunpro_app.config["DEEPL"].calls == []
    assert "/api/gramatyka/N5/" in page and "Tłumaczę…" in page
    data = client.get("/api/gramatyka/N5/だ/tlumaczenie").get_json()
    assert data == {"translations": ["PL:It is me."], "error": ""}


def test_kanji_page_waits_for_nothing_and_survives_jisho_errors(app, client, monkeypatch):
    def details(self, ch, cached_only=False):
        if cached_only:
            raise NotCached(ch)
        return {"kanji": ch, "meanings": ["book"], "on_readings": ["ホン"], "kun_readings": []}

    def search(self, keyword, limit=None, cached_only=False):
        raise NotCached(keyword) if cached_only else RuntimeError("Jisho 503")

    monkeypatch.setattr(KanjiService, "details", details)
    monkeypatch.setattr(JishoClient, "search", search)
    first = client.get("/kanji/本").get_data(as_text=True)
    assert 'id="kanji-main"' in first and "Pobieram dane o znaku" in first
    assert 'data-deferred="/kanji/%E6%9C%AC?pelne=1"' in first
    full = client.get("/kanji/本?pelne=1")
    assert full.status_code == 200  # Jisho padło - strona bez przykładów, nie błąd 500
    body = full.get_data(as_text=True)
    assert "ホン" in body and "Brak przykładów" in body and "data-deferred=" not in body
