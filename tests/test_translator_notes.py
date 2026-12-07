"""Tłumacz WaniKani: zdania z zakładki "Context" w tłumaczeniu znaczeń i porządne notatki."""
import pytest
from fakes import FakeDeepL, FakeWaniKani

from japanese_app.translator.cache import JsonCache
from japanese_app.translator.pipeline import TranslationPipeline, fit_note, plain_mnemonic, tidy_note


@pytest.fixture
def pipeline(tmp_path):
    def make(deepl):
        return TranslationPipeline(FakeWaniKani(), deepl, JsonCache(tmp_path / "applied.json"))
    return make


HIKIWAKE = {"id": 3405, "object": "vocabulary", "data": {
    "characters": "引き分け", "level": 20, "parts_of_speech": ["noun"],
    "meanings": [{"meaning": "Draw"}, {"meaning": "Tie"}], "readings": [{"reading": "ひきわけ"}],
    "context_sentences": [
        {"en": "The game ended in a draw.", "ja": "試合は引き分けに終わった。"},
        {"en": "It was a tie.", "ja": "引き分けだった。"},
        {"en": "Third sentence.", "ja": "三つ目。"},
    ],
    "meaning_mnemonic": "When you <kanji>pull</kanji> and <kanji>divide</kanji>, it's a <vocabulary>draw</vocabulary>.",
}}


def test_gloss_context_has_wanikani_context_sentences(pipeline):
    """"Draw" przy 引き分け to remis - zdania z zakładki Context pokazują DeepL, o który sens chodzi."""
    deepl = FakeDeepL()
    pipeline(deepl).translate_subject(HIKIWAKE, meaning_note=False, reading_note=False)
    context = deepl.calls[0][1]
    assert "試合は引き分けに終わった。" in context and "The game ended in a draw." in context
    assert "三つ目" not in context  # dwa zdania wystarczą


def test_notes_context_names_the_polish_meanings(pipeline):
    """Mnemonika używa tych samych polskich słów co synonimy (draw -> remis, nie "rysunek")."""
    deepl = FakeDeepL()
    translated = pipeline(deepl).translate_subject(HIKIWAKE, reading_note=False)
    notes_context = deepl.calls[-1][1]
    assert translated.meaning_synonyms == ["PL:draw", "PL:tie"]
    assert "PL:draw, PL:tie" in notes_context


def test_html_from_mnemonic_does_not_reach_the_note(pipeline):
    deepl = FakeDeepL()
    kanji = {"id": 467, "object": "kanji", "data": {
        "characters": "丸", "level": 3, "meanings": [{"meaning": "Circle"}], "readings": [],
        "meaning_mnemonic": 'Meet <a href="http://www.youtube.com/watch?v=z" target="_blank">Maru</a>, '
                            "a <em>very</em> round <kanji>circle</kanji> &lt;3"}}
    translated = pipeline(deepl).translate_subject(kanji, synonyms=False, reading_note=False)
    sent = deepl.calls[-1][0][0]
    assert "<a" not in sent and "<em>" not in sent and "Maru" in sent and "<kanji>circle</kanji>" in sent
    assert translated.meaning_note == "PL:Meet Maru, a very round circle <3"


def test_plain_mnemonic_keeps_wanikani_tags_only():
    assert plain_mnemonic('<a href="x">see</a> <strong>this</strong> <radical>tree</radical>') == \
        "see this <radical>tree</radical>"


def test_plain_mnemonic_repairs_mismatched_wanikani_tags():
    """化 w WaniKani: "<reading>car</kanji>" - DeepL odrzucał całą notatkę (mismatched tag)."""
    assert plain_mnemonic("change it into a <reading>car</kanji> (か).") ==         "change it into a <reading>car</reading> (か)."


@pytest.mark.parametrize("raw, tidy", [
    ("Samo kanji oznacza powyżej , a ten czasownik", "Samo kanji oznacza powyżej, a ten czasownik"),
    ("otwiera swoje ogromne usta .", "otwiera swoje ogromne usta."),
    ("W grze byłaby to remis lub remis.", "W grze byłaby to remis."),
    ("Rok rok koniec to koniec roku.", "Rok koniec to koniec roku."),
    ("Gdy kanji kanji jest używane", "Gdy kanji jest używane"),
    ("Uderzasz i uderzasz, ale nic.", "Uderzasz i uderzasz, ale nic."),
    ("Śmieje się, haha haha haha!", "Śmieje się, haha haha haha!"),
    ("To to samo co wcześniej.", "To to samo co wcześniej."),
    ("Dzień piąty lub piąty dzień.", "Dzień piąty lub piąty dzień."),
    ("klucz, który sprawia,wszystkie klucze", "klucz, który sprawia, wszystkie klucze"),
    ("ok. 1,5 dnia", "ok. 1,5 dnia"),
    ("powiedz „ cześć ” głośno", "powiedz „cześć” głośno"),
    ("Obiecuję! &lt;3", "Obiecuję! <3"),
    ("Akapit.\n\n\n\nDrugi  akapit. ", "Akapit.\n\nDrugi akapit."),
])
def test_tidy_note(raw, tidy):
    assert tidy_note(raw) == tidy


def test_fit_note_cuts_at_sentence_end():
    text = "To jest zdanie numer jeden. " * 30
    fitted = fit_note(text, 500)
    assert len(fitted) <= 500 and fitted.endswith("jeden.") and "…" not in fitted
    assert fit_note("krótko.", 500) == "krótko."


def test_fit_note_without_sentence_end_cuts_at_word():
    fitted = fit_note("słowo " * 200, 500)
    assert len(fitted) <= 500 and fitted.endswith("słowo…")


# --- porównanie z Jisho (JMdict) ---

JISHO_HIKIWAKE = [
    {"japanese": [{"word": "引き分け", "reading": "ひきわけ"}],
     "senses": [{"english_definitions": ["draw (in competition)", "tie"], "parts_of_speech": ["Noun"]},
                {"english_definitions": ["Hikiwake"], "parts_of_speech": ["Wikipedia definition"]}]},
    {"japanese": [{"word": "引く", "reading": "ひく"}],
     "senses": [{"english_definitions": ["to pull", "to draw"], "parts_of_speech": ["Godan verb"]}]},
]


def test_dictionary_senses_pick_the_entry_for_the_word():
    from japanese_app.jisho import dictionary_senses
    assert dictionary_senses(JISHO_HIKIWAKE, "引き分け", ["ひきわけ"]) == ["draw (in competition); tie"]
    assert dictionary_senses(JISHO_HIKIWAKE, "無い", ["ない"]) == []


def test_matching_sense_finds_the_gloss():
    from japanese_app.jisho import matching_sense
    senses = ["to pull; to tug", "to draw (a line); to sketch", "draw (in competition); tie"]
    assert matching_sense(senses, "Tie") == "draw (in competition); tie"
    assert matching_sense(senses, "draw") == "to draw (a line); to sketch"  # pierwszy pasujący
    assert matching_sense(senses, "to pull") == "to pull; to tug"
    assert matching_sense(senses, "banana") == ""


def test_gloss_context_has_the_dictionary_sense(tmp_path):
    """Porównanie z Jisho: DeepL dostaje sens ze słownika, który odpowiada glossowi WaniKani."""
    deepl = FakeDeepL()
    asked = []

    def dictionary(word, readings):
        asked.append((word, readings))
        return ["draw (in competition); tie"]

    pipe = TranslationPipeline(FakeWaniKani(), deepl, JsonCache(tmp_path / "a.json"), dictionary=dictionary)
    pipe.translate_subject(HIKIWAKE, meaning_note=False, reading_note=False)
    assert asked == [("引き分け", ["ひきわけ"])]  # raz na słówko
    assert "draw (in competition); tie" in deepl.calls[0][1]


def test_dictionary_errors_do_not_stop_translation(tmp_path):
    def broken(word, readings):
        raise RuntimeError("Jisho 503")

    pipe = TranslationPipeline(FakeWaniKani(), FakeDeepL(), JsonCache(tmp_path / "a.json"), dictionary=broken)
    translated = pipe.translate_subject(HIKIWAKE, meaning_note=False, reading_note=False)
    assert translated.meaning_synonyms == ["PL:draw", "PL:tie"]


def test_kanji_are_not_looked_up_in_dictionary(tmp_path):
    from fakes import kanji_subject
    asked = []
    pipe = TranslationPipeline(FakeWaniKani(), FakeDeepL(), JsonCache(tmp_path / "a.json"),
                               dictionary=lambda w, r: asked.append(w) or [])
    pipe.translate_subject(kanji_subject(1, "大"), meaning_note=False, reading_note=False)
    assert asked == []


# --- brakujące notatki: kontekst z Twoich synonimów ---

def test_notes_context_uses_your_synonyms_when_meanings_are_not_translated(pipeline):
    deepl = FakeDeepL()
    pipeline(deepl).translate_subject(HIKIWAKE, synonyms=False, reading_note=False, known_synonyms=["remis"])
    assert "remis" in deepl.calls[-1][1]


def test_run_fills_missing_notes_with_your_synonyms_in_context(tmp_path):
    wk = FakeWaniKani(subjects=[HIKIWAKE], materials=[
        {"id": 1, "data": {"subject_id": 3405, "meaning_synonyms": ["remis"], "meaning_note": "", "reading_note": ""}}])
    deepl = FakeDeepL()
    TranslationPipeline(wk, deepl, JsonCache(tmp_path / "a.json")).run(
        types=("vocabulary",), levels=[20], ids=None, update_synonyms=False)
    assert "remis" in deepl.calls[-1][1]
    assert wk.writes and wk.writes[-1][1]["meaning_note"].startswith("PL:When you pull")


def test_matching_sense_accepts_a_longer_dictionary_phrase():
    from japanese_app.jisho import matching_sense
    senses = ["draw (in competition); tie game"]
    assert matching_sense(senses, "Tie") == "draw (in competition); tie game"
    assert matching_sense(["tied up; busy"], "Tie") == ""  # inne słowo, nie dłuższa fraza


def test_dictionary_senses_for_kana_words_written_with_rare_kanji():
    """ここ w WaniKani to w JMdict 此処 ze znacznikiem "zwykle pisane kaną" - Jisho daje wyżej 個々."""
    from japanese_app.jisho import dictionary_senses
    kokoko = {"japanese": [{"word": "個々", "reading": "ここ"}],
              "senses": [{"english_definitions": ["individual", "one by one"], "parts_of_speech": ["Noun"],
                          "tags": []}]}
    koko = {"japanese": [{"word": "此処", "reading": "ここ"}],
            "senses": [{"english_definitions": ["here", "this place"], "parts_of_speech": ["Pronoun"],
                        "tags": ["Usually written using kana alone"]}]}
    assert dictionary_senses([kokoko, koko], "ここ", ["ここ"]) == ["here; this place"]
    assert dictionary_senses([kokoko], "ここ", ["ここ"]) == ["individual; one by one"]  # bez znacznika - pierwszy


class _Response:
    def __init__(self, status, data=None, headers=None):
        self.status_code, self._data, self.headers, self.text = status, data, headers or {}, "Too Many Requests"

    def json(self):
        return {"data": self._data}


def test_jisho_waits_and_retries_when_it_gets_too_many_requests(tmp_path, monkeypatch):
    """Przy sprawdzaniu setek słówek Jisho odpowiada 429 - klient czeka i pyta jeszcze raz."""
    from types import SimpleNamespace

    from japanese_app import jisho
    client = jisho.JishoClient(tmp_path)
    responses = [_Response(429), _Response(429, headers={"Retry-After": "7"}), _Response(200, [{"slug": "x"}])]
    client._session = SimpleNamespace(get=lambda *a, **k: responses.pop(0))
    client._throttle = SimpleNamespace(wait=lambda: None)  # liczymy tylko czekanie po 429
    waits = []
    monkeypatch.setattr(jisho.time, "sleep", waits.append)
    assert client.search("x") == [{"slug": "x"}]
    assert len(waits) == 2 and waits[1] == 7


def test_jisho_gives_up_after_repeated_too_many_requests(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from japanese_app import jisho
    client = jisho.JishoClient(tmp_path)
    client._session = SimpleNamespace(get=lambda *a, **k: _Response(429))
    monkeypatch.setattr(jisho.time, "sleep", lambda s: None)
    with pytest.raises(RuntimeError, match="429"):
        client.search("x")


# --- "radical" to po polsku klucz (zamiast glosariusza DeepL, którego darmowe konto nie przyjmuje) ---

@pytest.mark.parametrize("raw, fixed", [
    ("To jest radikal „krowa”.", "To jest klucz „krowa”."),
    ("Radykal wygląda jak usta.", "Klucz wygląda jak usta."),
    ("faceta z dużego radikalu", "faceta z dużego klucza"),
    ("Nie myl tego z radykałem księżyca", "Nie myl tego z kluczem księżyca"),
    ("Zobacz flagę w tym radykale?", "Zobacz flagę w tym kluczu?"),
    ("skupić się tutaj na radykale oznaczającym osobę", "skupić się tutaj na kluczu oznaczającym osobę"),
    ("Czasami radykale i kanji zawierają", "Czasami klucze i kanji zawierają"),
    ("Poznaj swoje radikale, kolego.", "Poznaj swoje klucze, kolego."),
    ("Ucz się tych radykali!", "Ucz się tych kluczy!"),
    ("Znaj swoje radykały, yo!", "Znaj swoje klucze, yo!"),
    ("wiedzy o radykalach", "wiedzy o kluczach"),
    ("z tymi radykalami", "z tymi kluczami"),
    ("dzięki radykałowi", "dzięki kluczowi"),
    ("ten rodnik i rodniki", "ten klucz i klucze"),
    ("WaniKani nie jest wystarczająco radykalne.", "WaniKani nie jest wystarczająco radykalne."),
])
def test_radicals_become_keys(raw, fixed):
    from japanese_app.translator.pipeline import radicals_as_keys
    assert radicals_as_keys(raw) == fixed


class _RadicalDeepL(FakeDeepL):
    def translate_many(self, texts, cached_only=False, **kwargs):
        super().translate_many(texts, cached_only=cached_only, **kwargs)
        return ["Ten radykał to „duży” ."]


def test_mnemonic_notes_say_klucz_without_a_glossary(tmp_path):
    deepl = _RadicalDeepL()
    pipe = TranslationPipeline(FakeWaniKani(), deepl, JsonCache(tmp_path / "a.json"))
    translated = pipe.translate_subject({"id": 1, "object": "kanji", "data": {
        "characters": "大", "level": 1, "meanings": [], "meaning_mnemonic": "The radical big."}},
        synonyms=False, reading_note=False)
    assert translated.meaning_note == "Ten klucz to „duży”."
    assert deepl.glossaries == [None]  # glosariusz WaniKani nigdy nie powstał (limit konta) - nie pytamy o niego


# --- notatki ucięte dawniej w połowie zdania ---

def test_finish_cut_note_ends_at_the_last_full_sentence():
    from japanese_app.translator.pipeline import finish_cut_note
    cut = ("Zdanie numer jeden. " * 30)[:499].rstrip() + "…"
    assert finish_cut_note(cut) == ("Zdanie numer jeden. " * 24).rstrip()


def test_finish_cut_note_leaves_other_notes_alone():
    from japanese_app.translator.pipeline import finish_cut_note
    assert finish_cut_note("Krótka notatka… w pewnym sensie…") == "Krótka notatka… w pewnym sensie…"
    no_sentence = "słowo " * 82 + "słowo…"
    assert finish_cut_note(no_sentence) == no_sentence  # nie ma gdzie uciąć - zostaje


def test_finish_cut_note_keeps_short_notes_that_end_with_an_ellipsis():
    """Notatka 41 ("...byłaby to dłoń… w pewnym sensie…") nie była ucięta - jest krótsza niż limit."""
    from japanese_app.translator.pipeline import finish_cut_note
    note = "To jest ręka. Linie na dłoni przypominają ten znak. Dałoby to dłoń… w pewnym sensie…"
    assert finish_cut_note(note) == note
