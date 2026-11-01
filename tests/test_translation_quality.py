"""Jakość tłumaczeń gramatyki: glosariusz DeepL, resztki angielskiego, struktury, nazwy lekcji."""
import json

from fakes import FakeDeepL

import japanese_app.translator.deepl_client as deepl_module
from japanese_app.grammar import GrammarExample, GrammarPoint, polish_structure
from japanese_app.grammar_importer import (
    GRAMMAR_GLOSSARY,
    BunproImporter,
    BunproPoint,
    english_leftovers,
    english_lines,
    merge_into_grammar_files,
    translate_for_view,
)
from japanese_app.translator.cache import JsonCache
from japanese_app.translator.deepl_client import Glossary

GLOSSARY = Glossary.from_dict("test", {"topic": "temat", "particle": "partykuła"})


class Resp:
    def __init__(self, code, payload=None):
        self.status_code = code
        self.headers = {}
        self.text = json.dumps(payload or {})
        self._payload = payload or {}

    def json(self):
        return self._payload


def scripted_client(tmp_path, glossary_reply=None):
    """Klient DeepL z podstawionym HTTP: zapisuje zapytania, tłumaczy na 'PL:' + tekst."""
    client = deepl_module.DeepLClient(
        "key", "http://deepl.test", "PL", JsonCache(tmp_path / "c.json"),
        glossary_path=tmp_path / "glossaries.json",
    )
    log = {"glossaries": [], "translate": [], "deleted": []}

    def post(url, data, timeout):
        if url.endswith("/glossaries"):
            log["glossaries"].append(data)
            return glossary_reply or Resp(201, {"glossary_id": f"g{len(log['glossaries'])}"})
        log["translate"].append(data)
        return Resp(200, {"translations": [{"text": "PL:" + v} for k, v in data if k == "text"]})

    client._session.post = post
    client._session.delete = lambda url, timeout: log["deleted"].append(url)
    return client, log


# --- glosariusz w kliencie DeepL ---


def test_glossary_is_created_once_and_sent_with_translations(tmp_path):
    client, log = scripted_client(tmp_path)
    assert client.translate_one("the topic", glossary=GLOSSARY) == "PL:the topic"
    client.translate_one("a particle", glossary=GLOSSARY)
    assert len(log["glossaries"]) == 1
    assert log["glossaries"][0]["entries"] == "particle\tpartykuła\ntopic\ttemat"
    assert all(("glossary_id", "g1") in call for call in log["translate"])

    # nowy proces: ID z pliku, bez tworzenia od nowa; cache z glosariuszem osobno
    again, log2 = scripted_client(tmp_path)
    again.translate_one("other text", glossary=GLOSSARY)
    assert log2["glossaries"] == [] and ("glossary_id", "g1") in log2["translate"][0]


def test_translation_without_glossary_keeps_old_cache_keys(tmp_path):
    client, log = scripted_client(tmp_path)
    client.translate_one("the topic")
    client.translate_one("the topic", glossary=GLOSSARY)
    assert len(log["translate"]) == 2  # z glosariuszem to inny wpis cache
    assert not any(k == "glossary_id" for k, _ in log["translate"][0])


def test_changed_glossary_replaces_old_one(tmp_path):
    client, log = scripted_client(tmp_path)
    client.translate_one("x", glossary=GLOSSARY)
    changed = Glossary.from_dict("test", {"topic": "temat zdania"})
    client.translate_one("y", glossary=changed)
    assert len(log["glossaries"]) == 2
    assert log["deleted"] == ["http://deepl.test/glossaries/g1"]


def test_rejected_glossary_falls_back_to_plain_translation(tmp_path):
    client, log = scripted_client(tmp_path, glossary_reply=Resp(400, {"message": "unsupported"}))
    assert client.translate_one("a", glossary=GLOSSARY) == "PL:a"
    client.translate_one("b", glossary=GLOSSARY)
    assert len(log["glossaries"]) == 1  # nie próbuje przy każdym tekście
    assert not any(k == "glossary_id" for call in log["translate"] for k, _ in call)


# --- wykrywanie resztek angielskiego ---


def test_english_leftovers():
    assert english_leftovers("Will/Does/Do (not)", "Will/Does/Do (nie)") == ["Will", "Does"]
    assert english_leftovers("Will/Does/Do (not)", "Nie robi, Nie zrobi (przeczenie)") == []
    assert english_leftovers("Tendency, trend", "Tendencja, trend") == []  # to samo słowo po polsku


def test_structure_phrases_and_slot_names_in_polish():
    raw = "Potocznie:\nExamples:\nGiver(*)は + Recipient(*)に + Object(*)をあげる\n\n(*) The same verb has to be repeated"
    polish = polish_structure(raw)
    assert polish == (
        "Potocznie:\nPrzykłady:\nDający(*)は + Odbiorca(*)に + Dopełnienie(*)をあげる\n\n"
        "(*) Ten sam czasownik musi się powtórzyć"
    )
    assert english_lines(polish) == []
    assert english_lines("遅かれ早かれ - sooner or later\nRzeczownik + の") == ["遅かれ早かれ - sooner or later"]


# --- importer ---


def test_meaning_with_english_left_is_retried_with_explanation():
    class StubbornDeepL(FakeDeepL):
        """Za pierwszym razem zostawia angielski, za drugim tłumaczy."""

        def translate_many(self, texts, **kwargs):
            super().translate_many(texts, **kwargs)
            first = len(self.calls) == 1
            return ["Will/Does/Do (nie)" if first else "Nie robi (przeczenie)" for _ in texts]

    deepl = StubbornDeepL()
    point = BunproPoint(slug="x", level="N5", lesson="", japanese="る-Verb (Negative)",
                        english_meaning="Will/Does/Do (not)", explanation_en="The negative form.\nMore.",
                        examples=[{"jp": "食べない。", "en": "I don't eat."}])
    leftovers = BunproImporter(deepl).translate_meanings([point])
    assert point.polish_meaning == "nie robi (przeczenie)" and leftovers == []  # małą literą (tidy_meaning)
    retry_context = deepl.calls[1][1]
    assert "The negative form." in retry_context and "食べない。" in retry_context
    assert all(g is GRAMMAR_GLOSSARY for g in deepl.glossaries)


def test_meaning_still_english_is_reported():
    class EchoDeepL(FakeDeepL):
        def translate_many(self, texts, **kwargs):
            super().translate_many(texts, **kwargs)
            return list(texts)

    point = BunproPoint(slug="x", level="N5", lesson="", japanese="x", english_meaning="Once, Since")
    assert BunproImporter(EchoDeepL()).translate_meanings([point]) == [point]


def test_structures_translate_only_english_lines():
    deepl = FakeDeepL()
    point = BunproPoint(slug="x", level="N1", lesson="", japanese="x", english_meaning="",
                        structure="Rzeczownik + の\n遅かれ早かれ - sooner or later")
    BunproImporter(deepl).translate_structures([point])
    assert point.structure == "Rzeczownik + の\nPL:遅かれ早かれ - sooner or later"
    assert deepl.calls == [(["遅かれ早かれ - sooner or later"], deepl.calls[0][1])]


def test_example_translation_gets_japanese_originals_and_glossary():
    point = GrammarPoint(id="x", level="N5", title="に", pattern="に", examples=[
        GrammarExample(jp="この机の上に座る。", en="To sit on this desk."),
        GrammarExample(jp="駅に行く。\n[[駅へ行く。]]", en="To go to the station."),
    ])
    deepl = FakeDeepL()
    translate_for_view(point, deepl, "female")
    context = deepl.calls[0][1]
    assert "1. この机の上に座る。" in context and "2. 駅に行く。" in context
    assert "[[" not in context  # tylko pierwsza linijka zdania
    assert "Iść na stację" in context  # reguła dla bezokoliczników
    assert deepl.glossaries == [GRAMMAR_GLOSSARY]


def test_glossary_terms_are_consistent():
    entries = dict(GRAMMAR_GLOSSARY.entries)
    assert entries["topic"] == "temat" and entries["subject"] == "podmiot"
    assert entries["particle"] == "partykuła"
    assert all(k == k.strip() and v == v.strip() and "\t" not in k + v for k, v in entries.items())


# --- nazwy lekcji ---


def test_lesson_names_from_local_file_before_deepl(app, client, data_dir):
    merge_into_grammar_files([
        BunproPoint(slug="だ", level="N5", lesson="Lekcja 1: Test", japanese="だ", english_meaning="be", order=1),
        BunproPoint(slug="テスト形", level="N5", lesson="Lekcja 2: Other", japanese="テスト形",
                    english_meaning="test", order=2),
    ], data_dir / "grammar")
    (data_dir / "grammar" / "imported" / "lekcje.json").write_text(
        json.dumps({"Lekcja 1: Test": "Lekcja 1: Ręczne tłumaczenie"}), encoding="utf-8")
    app.config["GRAMMAR"].reload()
    deepl = FakeDeepL()
    app.config["DEEPL"] = deepl
    body = client.get("/jlpt/N5/grammar").data.decode()
    assert "Lekcja 1: Ręczne tłumaczenie" in body  # od razu, bez DeepL
    names = client.get("/api/jlpt/N5/lekcje").get_json()
    assert names["Lekcja 2: Other"] == "Lekcja 2: PL:Other"
    assert deepl.calls[0][0] == ["Other"]  # DeepL tylko dla brakujących


def test_tidy_meaning_reads_like_a_textbook():
    from japanese_app.grammar_importer import tidy_meaning

    assert tidy_meaning("Prawda?, Prawdopodobnie, Czyż nie?") == "prawda?, prawdopodobnie"
    assert tidy_meaning("Nie jest, Nie jest") == "nie jest"
    assert tidy_meaning("Czyż nie?, Prawda? (Cząstka kończąca zdanie)") == "prawda? (partykuła kończąca zdanie)"
    assert tidy_meaning("I, Następnie (Łączenie wydarzeń)") == "i, następnie (łączenie wydarzeń)"
    assert tidy_meaning("Albo coś,  Cokolwiek... (z pytającymi słowami).") == "albo coś, cokolwiek... (z pytającymi słowami)"
    assert tidy_meaning("Zamiana cząstek") == "zamiana partykuł"
    assert tidy_meaning("JLPT N5, Japonia") == "JLPT N5, Japonia"  # skróty i nazwy własne bez zmian


def test_imported_meanings_are_tidied(monkeypatch):
    from fakes import FakeDeepL

    from japanese_app.grammar_importer import BunproImporter, BunproPoint

    class TitleCaseDeepL(FakeDeepL):
        def translate_many(self, texts, **kwargs):
            return ["Prawda?, Prawdopodobnie, Czyż nie?" for _ in texts]

    point = BunproPoint(slug="でしょう", level="N5", lesson="", japanese="でしょう",
                        english_meaning="Right?, Probably, Isn't it?", order=1)
    BunproImporter(TitleCaseDeepL()).translate_meanings([point])
    assert point.polish_meaning == "prawda?, prawdopodobnie"


def test_own_grammar_titles_avoid_jargon(data_dir):
    from japanese_app.grammar import GrammarService

    labels = {p.label: p.short_meaning for p in GrammarService(data_dir / "grammar").by_level("N5")}
    assert labels["か"] == "pytanie – „czy…?”"
    assert not [m for m in labels.values() if "partykuła" in m or "nominalizacja" in m]
