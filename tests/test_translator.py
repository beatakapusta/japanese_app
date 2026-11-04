"""Translator WaniKani: co tłumaczymy, równoległe tłumaczenie, wyniki na żywo, DeepL."""
import threading
import time

import pytest
import requests
from fakes import FakeDeepL, FakeWaniKani, kanji_subject

import japanese_app.translator.deepl_client as deepl_module
from japanese_app.translator.cache import JsonCache, NotCached
from japanese_app.translator.pipeline import TranslationPipeline, _strip_wk_markup


@pytest.fixture
def pipeline_factory(tmp_path):
    def make(wk, deepl):
        return TranslationPipeline(wk, deepl, JsonCache(tmp_path / "applied.json"))
    return make


def test_strip_wanikani_markup():
    assert _strip_wk_markup("<kanji>Duży</kanji> to <reading>だい</reading>") == "Duży to だい"


def test_only_needed_parts_are_translated():
    existing = {"data": {"meaning_synonyms": ["a"], "meaning_note": "moja", "reading_note": ""}}
    parts = TranslationPipeline._parts_to_translate(
        existing, "kanji", update_synonyms=True, update_meaning_note=True, update_reading_note=True,
        synonym_strategy="merge", note_strategy="only_if_empty")
    assert parts == (True, False, True)  # wypełniona notatka zostaje, za nią nie płacimy
    parts = TranslationPipeline._parts_to_translate(
        None, "radical", update_synonyms=True, update_meaning_note=True, update_reading_note=True,
        synonym_strategy="merge", note_strategy="only_if_empty")
    assert parts == (True, True, False)  # klucze nie mają czytań


def test_run_skips_hidden_and_filled_and_shows_results(pipeline_factory):
    wk = FakeWaniKani(
        subjects=[kanji_subject(1, "大"), kanji_subject(2, "旧", hidden_at="2020"), kanji_subject(3, "小")],
        materials=[{"id": 9, "data": {"subject_id": 3, "meaning_synonyms": ["mały"],
                                      "meaning_note": "moja", "reading_note": "moja"}}],
    )
    deepl = FakeDeepL()
    seen = []
    result = pipeline_factory(wk, deepl).run(
        types=("kanji",), levels=[1], ids=None, synonym_strategy="only_if_empty",
        on_result=lambda r, done, total: seen.append((r.characters, r.action, done, total, r.synonyms)),
    )
    assert result["stats"]["created"] == 1 and result["stats"]["skipped"] == 1
    assert [s[0] for s in seen] == ["大", "小"]  # ukryty element pominięty całkowicie
    assert seen[0][4] == ["PL:meaning-1"]
    assert seen[1][4] == ["mały"]  # pominięty pokazuje to, co już masz
    assert all("小" not in text for texts, _ in deepl.calls for text in texts)
    assert deepl.flushed
    assert wk.material_requests[0] is not None  # notatki pobierane tylko dla wybranych elementów


def test_notes_go_in_one_request_without_markup(pipeline_factory):
    deepl = FakeDeepL()
    translated = pipeline_factory(FakeWaniKani(), deepl).translate_subject(kanji_subject(1, "大"))
    assert len(deepl.calls) == 2  # znaczenie + obie notatki razem
    assert "<" not in translated.meaning_note + translated.reading_note


def test_translations_run_in_parallel_and_rerun_skips_everything(pipeline_factory):
    wk = FakeWaniKani(subjects=[kanji_subject(i, chr(0x4E00 + i)) for i in range(12)])
    deepl = FakeDeepL(delay=0.1)
    pipe = pipeline_factory(wk, deepl)
    start = time.monotonic()
    pipe.run(types=("kanji",), levels=[1], ids=None)
    sequential = len(deepl.calls) * 0.1
    assert time.monotonic() - start < sequential / 2

    wk.writes.clear()
    rerun = pipe.run(types=("kanji",), levels=[1], ids=None)
    assert not wk.writes and rerun["stats"]["skipped"] == 12


# --- DeepL: ponawianie, wspólna przerwa, limit znaków ---

class Resp:
    def __init__(self, code, texts=(), retry_after=None):
        self.status_code = code
        self.headers = {"Retry-After": str(retry_after)} if retry_after is not None else {}
        self.text = ""
        self._texts = texts

    def json(self):
        return {"translations": [{"text": "PL:" + t} for t in self._texts]}


@pytest.fixture
def deepl_with_script(tmp_path, monkeypatch):
    """Klient DeepL, który dostaje kolejno odpowiedzi ze `script`, potem 200."""
    monkeypatch.setattr(deepl_module, "MAX_BACKOFF_S", 0.2)

    def make(script):
        client = deepl_module.DeepLClient("key", "http://deepl.test", "PL", JsonCache(tmp_path / "c.json"))
        calls = []
        lock = threading.Lock()

        def post(url, data, timeout):
            with lock:
                calls.append(time.monotonic())
                step = script.pop(0) if script else None
            if isinstance(step, Exception):
                raise step
            return step or Resp(200, [v for k, v in data if k == "text"])

        client._session.post = post
        return client, calls

    return make


def test_deepl_retries_429_respecting_retry_after(deepl_with_script):
    client, calls = deepl_with_script([Resp(429, retry_after=0.1), Resp(429, retry_after=0.1)])
    assert client.translate_one("cat") == "PL:cat"
    assert len(calls) == 3
    assert calls[1] - calls[0] >= 0.09 and calls[2] - calls[1] >= 0.09


def test_deepl_retries_connection_errors_and_5xx(deepl_with_script):
    client, calls = deepl_with_script([requests.ConnectionError("x"), Resp(503)])
    assert client.translate_one("dog") == "PL:dog" and len(calls) == 3


def test_deepl_gives_clear_error_after_all_attempts(deepl_with_script):
    client, calls = deepl_with_script([Resp(429)] * deepl_module.MAX_ATTEMPTS)
    with pytest.raises(deepl_module.DeepLError, match="za dużo zapytań"):
        client.translate_one("fish")
    assert len(calls) == deepl_module.MAX_ATTEMPTS


def test_deepl_quota_exceeded_is_not_retried(deepl_with_script):
    client, calls = deepl_with_script([Resp(456)])
    with pytest.raises(deepl_module.DeepLQuotaExceeded):
        client.translate_one("x")
    assert len(calls) == 1


def test_deepl_429_pauses_all_threads(deepl_with_script):
    client, calls = deepl_with_script([Resp(429, retry_after=0.2)])
    start = time.monotonic()
    threads = [threading.Thread(target=client.translate_one, args=(f"w{i}",)) for i in range(3)]
    threads[0].start()
    time.sleep(0.02)
    for t in threads[1:]:
        t.start()
    for t in threads:
        t.join()
    assert all(t - start >= 0.18 for t in calls[1:])


def test_mnemonics_use_radical_glossary():
    """Mnemoniki tłumaczymy z glosariuszem: "radical" -> "klucz" (nie "radykal")."""
    from fakes import FakeDeepL

    from japanese_app.translator.pipeline import WANIKANI_GLOSSARY, TranslationPipeline

    assert dict(WANIKANI_GLOSSARY.entries)["radical"] == "klucz"
    deepl = FakeDeepL()
    pipeline = TranslationPipeline.__new__(TranslationPipeline)
    pipeline.deepl = deepl
    pipeline.translate_subject({"id": 1, "object": "kanji", "data": {
        "characters": "大", "level": 1, "meanings": [], "meaning_mnemonic": "The radical big.",
    }}, synonyms=False)
    assert deepl.glossaries == [WANIKANI_GLOSSARY]


def test_polish_part_of_speech_follows_japanese_word():
    from japanese_app.translator.pipeline import part_of_speech_problem, polish_part_of_speech

    assert polish_part_of_speech("vocabulary", ["godan verb", "transitive verb"]) == "verb"
    assert polish_part_of_speech("vocabulary", ["noun"]) == "noun"
    assert polish_part_of_speech("vocabulary", ["い adjective"]) == "adjective"
    assert polish_part_of_speech("vocabulary", ["noun", "する verb"]) is None  # mieszane - decyduje gloss
    assert polish_part_of_speech("kanji", []) is None
    assert part_of_speech_problem("Do zastąpienia", "verb", "To Substitute For")
    assert part_of_speech_problem("Do Miss", "verb", "To Miss")
    assert part_of_speech_problem("Mountain Stream", "noun", "Mountain Stream") == "zostało angielskie słowo"
    assert part_of_speech_problem("Część „With”", "verb", "To Part With")
    assert part_of_speech_problem("wstępować do szkoły", "noun", "School Admission")
    for ok, target in (("zastąpić", "verb"), ("nie lubić", "verb"), ("przypomnieć sobie", "verb"),
                       ("przyjęcie do szkoły", "noun"), ("sześć dni", "noun"), ("część", "noun"),
                       ("okrągły", "adjective"), ("weekend", "noun"), ("ojciec", "noun"),
                       ("były partner", "noun"), ("echo w górach", "noun")):  # zapożyczenia, nie angielski
        assert part_of_speech_problem(ok, target, "x") == "", ok


def test_vocabulary_gloss_is_lowercased_and_retried_on_wrong_part_of_speech(pipeline_factory):
    from fakes import FakeDeepL, FakeWaniKani

    class TitleDeepL(FakeDeepL):
        """Pierwsza próba jak dawny DeepL ("Do zastąpienia"), druga - poprawny bezokolicznik."""
        def translate_many(self, texts, **kwargs):
            if kwargs.get("cached_only"):  # stare tłumaczenia (strategia "fix") - brak w cache
                raise NotCached("brak")
            self.calls.append((list(texts), kwargs.get("context") or ""))
            word = "zastąpić" if "previous attempt" in kwargs.get("context", "") else "Do zastąpienia"
            return [f"代わる: „{word}”"]

    deepl = TitleDeepL()
    verb = {"id": 7, "object": "vocabulary", "data": {
        "characters": "代わる", "level": 9, "parts_of_speech": ["godan verb", "intransitive verb"],
        "meanings": [{"meaning": "To Substitute For"}], "readings": [{"reading": "かわる"}]}}
    translated = pipeline_factory(FakeWaniKani(), deepl).translate_subject(verb, meaning_note=False, reading_note=False)
    assert translated.meaning_synonyms == ["zastąpić"]
    assert deepl.calls[0][0] == ['代わる: "to substitute for"']  # z japońskim, małymi literami
    assert "VERB in the infinitive" in deepl.calls[0][1]


def test_gloss_goes_with_japanese_so_deepl_picks_the_right_sense(pipeline_factory):
    """"ship" przy 船 to statek, nie "wysyłać" - DeepL widzi japoński zapis obok glossu."""
    class ShipDeepL(FakeDeepL):
        def translate_many(self, texts, **kwargs):
            if kwargs.get("cached_only"):  # stare tłumaczenia (strategia "fix") - brak w cache
                raise NotCached("brak")
            self.calls.append((list(texts), kwargs.get("context") or ""))
            return ["船: „statek”" if "船" in texts[0] else "wysyłać"]

    deepl = ShipDeepL()
    ship = kanji_subject(5, "船", meanings=[{"meaning": "Ship"}, {"meaning": "Boat"}])
    translated = pipeline_factory(FakeWaniKani(), deepl).translate_subject(ship, meaning_note=False, reading_note=False)
    assert translated.meaning_synonyms == ["statek"]  # "Boat" też dał "statek" - bez powtórek
    assert deepl.calls[0][0] == ['船: "ship"']
    assert "kanji 船" in deepl.calls[0][1] and "other meanings: boat" in deepl.calls[0][1]


def test_radical_without_character_is_translated_as_plain_gloss(pipeline_factory):
    deepl = FakeDeepL()
    radical = {"id": 8, "object": "radical", "data": {"characters": None, "slug": "gun", "level": 1,
                                                      "meanings": [{"meaning": "Gun"}]}}
    translated = pipeline_factory(FakeWaniKani(), deepl).translate_subject(radical, meaning_note=False)
    assert translated.meaning_synonyms == ["PL:gun"]


def test_fix_strategy_removes_english_leftovers_and_keeps_every_polish_synonym(pipeline_factory):
    """Automatyczne tłumaczenie nie różni się od wpisanego ręcznie - znika tylko angielski "Ship"."""
    wk = FakeWaniKani(
        subjects=[kanji_subject(5, "船", meanings=[{"meaning": "Ship"}])],
        materials=[{"id": 9, "data": {"subject_id": 5, "meaning_synonyms": ["Łódź", "moja łódka", "Ship"],
                                      "meaning_note": "x", "reading_note": "x"}}],
    )
    seen = []
    pipeline_factory(wk, FakeDeepL()).run(types=("kanji",), levels=[1], ids=None, synonym_strategy="fix",
                                          on_result=lambda r, *_: seen.append(r.synonyms))
    assert seen == [["Łódź", "moja łódka", "PL:ship"]]


class EnglishEchoDeepL(FakeDeepL):
    """Jak prawdziwy DeepL dla 行 i 時: przepisuje angielskie słowo do cudzysłowu."""

    fixed_on_retry = ""

    def translate_many(self, texts, **kwargs):
        self.calls.append((list(texts), kwargs.get("context") or ""))
        if self.fixed_on_retry and "previous attempt" in kwargs.get("context", ""):
            return [texts[0].replace(f'"{texts[0].split(chr(34))[1]}"', f"„{self.fixed_on_retry}”")]
        return [texts[0].replace('"', "„", 1).replace('"', "”", 1)]


def test_gloss_copied_by_deepl_counts_as_english():
    from japanese_app.translator.pipeline import part_of_speech_problem

    assert part_of_speech_problem("go", None, "Go") == "zostało angielskie słowo"
    assert part_of_speech_problem("o'clock", None, "O'Clock") == "zostało angielskie słowo"


def test_english_copied_by_deepl_is_retried(pipeline_factory):
    deepl = EnglishEchoDeepL()
    deepl.fixed_on_retry = "godzina"
    clock = kanji_subject(6, "時", meanings=[{"meaning": "O'Clock"}])
    translated = pipeline_factory(FakeWaniKani(), deepl).translate_subject(clock, meaning_note=False, reading_note=False)
    assert translated.meaning_synonyms == ["godzina"]
    assert len(deepl.calls) == 2


def test_english_copied_by_deepl_never_replaces_polish_synonym(pipeline_factory):
    wk = FakeWaniKani(
        subjects=[kanji_subject(5, "行", meanings=[{"meaning": "Go"}])],
        materials=[{"id": 9, "data": {"subject_id": 5, "meaning_synonyms": ["iść"],
                                      "meaning_note": "x", "reading_note": "x"}}],
    )
    seen = []
    pipeline_factory(wk, EnglishEchoDeepL()).run(types=("kanji",), levels=[1], ids=None, synonym_strategy="fix",
                                                 on_result=lambda r, *_: seen.append(r.synonyms))
    assert seen == [["iść"]]


def test_radical_translated_as_plain_gloss_starts_lowercase(pipeline_factory):
    class CapitalDeepL(FakeDeepL):
        def translate_many(self, texts, **kwargs):
            return ["Pistolet" for _ in texts]

    radical = {"id": 8, "object": "radical", "data": {"characters": None, "slug": "gun", "level": 1,
                                                      "meanings": [{"meaning": "Gun"}]}}
    translated = pipeline_factory(FakeWaniKani(), CapitalDeepL()).translate_subject(radical, meaning_note=False)
    assert translated.meaning_synonyms == ["pistolet"]


def test_next_quota_reset_date():
    from datetime import date

    from japanese_app.translator.deepl_client import next_quota_reset

    assert next_quota_reset(15, date(2026, 11, 2)) == date(2026, 11, 15)
    assert next_quota_reset(2, date(2026, 11, 2)) == date(2026, 12, 2)  # dziś już się odnowił
    assert next_quota_reset(31, date(2026, 2, 10)) == date(2026, 2, 28)  # krótszy miesiąc
    assert next_quota_reset(5, date(2026, 12, 20)) == date(2027, 1, 5)


def test_translator_keeps_a_reserve_for_grammar(pipeline_factory):
    """Tłumacz WaniKani nie zjada całego limitu - zostawia DEEPL_RESERVE na gramatykę."""
    from japanese_app.translator.deepl_client import DeepLQuotaExceeded
    from japanese_app.translator.pipeline import DEEPL_RESERVE

    wk = FakeWaniKani(subjects=[kanji_subject(1, "大")])
    almost_full = FakeDeepL(used=500_000 - DEEPL_RESERVE + 10)
    with pytest.raises(DeepLQuotaExceeded, match="rezerwa"):
        pipeline_factory(wk, almost_full).run(types=("kanji",), levels=[1], ids=None)

    class CountingDeepL(FakeDeepL):
        sent_chars = 0

        def translate_many(self, texts, **kwargs):
            if not kwargs.get("cached_only"):
                self.sent_chars += 30_000  # duże mnemoniki
            return super().translate_many(texts, **kwargs)

    deepl = CountingDeepL(used=500_000 - DEEPL_RESERVE - 40_000)  # na przebieg: 40 000
    wk = FakeWaniKani(subjects=[kanji_subject(i, ch) for i, ch in enumerate("大小中山川", 1)])
    with pytest.raises(DeepLQuotaExceeded, match="zatrzymuję"):
        pipeline_factory(wk, deepl).run(types=("kanji",), levels=[1], ids=None)
    assert len(wk.writes) < 5  # zatrzymał się w połowie, nie przetłumaczył wszystkiego


def test_grammar_page_says_when_deepl_limit_renews(app, client, data_dir):
    from dataclasses import replace

    from japanese_app.grammar_importer import BunproPoint, merge_into_grammar_files
    from japanese_app.translator.deepl_client import DeepLQuotaExceeded

    merge_into_grammar_files([BunproPoint(slug="ばかり", level="N5", lesson="Lekcja 1: Test", japanese="ばかり",
                                          english_meaning="only", order=1, explanation_en="Only this.")],
                             data_dir / "grammar")
    app.config["GRAMMAR"].reload()

    class FullDeepL(FakeDeepL):
        def translate_many(self, texts, cached_only=False, **kwargs):
            if cached_only:
                from japanese_app.translator.cache import NotCached
                raise NotCached("brak")
            raise DeepLQuotaExceeded("DeepL: wyczerpany miesięczny limit znaków (456 Quota exceeded)")

    app.config["DEEPL"] = FullDeepL()
    url = "/jlpt/N5/grammar/ばかり?pelne=1"
    body = client.get(url).data.decode()
    assert "Limit DeepL na ten miesiąc się skończył" in body and "DEEPL_RESET_DAY" in body
    assert "456" not in body  # bez technicznego błędu
    app.config["CFG"] = replace(app.config["CFG"], deepl_reset_day=15)
    assert "odnowi się 15." in client.get(url).data.decode()
