"""Wyszukiwarka: romaji, ranking gramatyki, krótkie zapytania, Jisho i DeepL."""
import re

import pytest
from fakes import FakeDeepL

from japanese_app.grammar import TIER_EXACT, TIER_EXAMPLES, TIER_MEANING, GrammarService
from japanese_app.jisho import JishoClient, polish_jisho_search_entries
from japanese_app.romaji import kana_variants, to_hiragana


@pytest.mark.parametrize("romaji, kana", [
    ("temo", "ても"), ("taberu", "たべる"), ("kitte", "きって"), ("shinbun", "しんぶん"),
    ("kin'en", "きんえん"), ("ryokou", "りょこう"), ("nakereba", "なければ"),
])
def test_romaji_to_hiragana(romaji, kana):
    assert to_hiragana(romaji) == kana


def test_polish_words_are_not_romaji_and_particles_have_variants():
    assert to_hiragana("jeśli") is None and to_hiragana("nawet") is None
    assert kana_variants("wa") == ["わ", "は"]


@pytest.fixture
def grammar(data_dir):
    return GrammarService(data_dir / "grammar")


def top(results, n=1):
    return [p.id for _, p in results[:n]]


def test_exact_pattern_ranks_first_for_kana_and_romaji(grammar):
    assert top(grammar.search("ても")) == ["n3-005"]
    assert top(grammar.search("temo")) == ["n3-005"]
    assert grammar.search("ても")[0][0] == TIER_EXACT
    assert top(grammar.search("wa")) == ["n5-001"]


def test_polish_meaning_ignores_diacritics_and_matches_word_start(grammar):
    with_accents = {p.id for _, p in grammar.search("nawet jeśli")}
    without = {p.id for _, p in grammar.search("nawet jesli")}
    assert "n3-005" in with_accents and with_accents == without
    assert all(tier == TIER_MEANING for tier, _ in grammar.search("nawet jesli"))


def test_short_queries_do_not_flood_results(grammar):
    # "te" nie dopasowuje polskich słów (tego, temat...), tylko wzorce z て
    assert all(tier < TIER_MEANING for tier, _ in grammar.search("te"))
    # pojedynczy znak nie przeszukuje zdań przykładowych
    assert all(tier < TIER_EXAMPLES for tier, _ in grammar.search("は"))


def test_words_from_examples_rank_last(grammar):
    results = grammar.search("学生")
    assert results and all(tier >= TIER_MEANING for tier, _ in results)


def test_level_filter(grammar):
    assert all(p.level == "N3" for _, p in grammar.search("ても", level="N3"))
    assert not grammar.search("ても", level="N1")


# --- strona wyszukiwania i Jisho ---

@pytest.fixture
def jisho_calls(monkeypatch):
    calls = []
    monkeypatch.setattr(JishoClient, "search", lambda self, keyword, limit=None, cached_only=False: calls.append(keyword) or [])
    return calls


def test_search_page_lists_best_match_first(client, jisho_calls):
    body = client.get("/search?q=temo").data.decode()
    patterns = re.findall(r'min-w-\[6rem\]">([^<]+)</span>', body)
    assert patterns[:2] == ["~ても", "~てもいい"] and "Gramatyka (2)" in body
    assert jisho_calls == ["temo"]  # romaji idzie do Jisho bez zmian


def test_search_page_hides_example_matches_in_details(client, jisho_calls):
    body = client.get("/search?q=学生").data.decode()
    assert "Gramatyka (0)" in body and "Wspomniane w objaśnieniach i przykładach" in body


def test_polish_query_is_translated_for_jisho(app, client, jisho_calls):
    class EnglishDeepL(FakeDeepL):
        def translate_many(self, texts, **kwargs):
            self.calls.append((list(texts), kwargs.get("target_lang")))
            return ["despite" if kwargs.get("target_lang") == "EN-US" else "PL:" + t for t in texts]

    deepl = EnglishDeepL()
    app.config["DEEPL"] = deepl
    body = client.get("/search?q=mimo").data.decode()
    assert jisho_calls == ["despite"]
    assert "szukam „despite”" in body
    assert deepl.calls[0][1] == "EN-US"


def test_japanese_query_goes_to_jisho_unchanged(client, jisho_calls):
    client.get("/search?q=食べる")
    assert jisho_calls == ["食べる"]


def test_jisho_translations_are_batched_and_limited():
    entries = [{"japanese": [{"word": f"w{i}"}],
                "senses": [{"english_definitions": ["a", "b"]}, {"english_definitions": ["c"]}]}
               for i in range(8)]
    deepl = FakeDeepL()
    polish_jisho_search_entries(entries, deepl)
    assert len(deepl.calls) == 5  # jedno zapytanie na wpis, tylko 5 pierwszych
    assert entries[0]["senses"][1]["polish_definitions"] == "PL:c"
    assert "polish_definitions" not in entries[7]["senses"][0]


# --- formy po romaji / angielsku: "te form", "nai form", "past form" ---

@pytest.fixture
def grammar_with_bunpro_forms(data_dir):
    from japanese_app.grammar_importer import BunproPoint, merge_into_grammar_files

    def bp(slug, japanese, level="N5"):
        return BunproPoint(slug=slug, level=level, lesson="Lekcja 1", japanese=japanese,
                           english_meaning="x", examples=[{"jp": "猫だ。", "kana": "ねこだ。", "en": "x"}])

    merge_into_grammar_files(
        [bp("ru-negative", "る-Verb (Negative)"), bp("ru-past", "る-Verb (Past)"),
         bp("verb-te", "Verb[て]", "N4"), bp("verb-you", "Verb[よう]", "N4")],
        data_dir / "grammar",
    )
    return GrammarService(data_dir / "grammar")


@pytest.mark.parametrize("query, expected", [
    ("te form", "n4-001"), ("te-form", "n4-001"), ("Te Form", "n4-001"), ("forma te", "n4-001"),
    ("masu form", "n5-010"),
    ("nai form", "ru-negative"), ("negative form", "ru-negative"),
    ("ta form", "ru-past"), ("past form", "ru-past"),
    ("you form", "verb-you"),
])
def test_form_queries(grammar_with_bunpro_forms, query, expected):
    results = grammar_with_bunpro_forms.search(query)
    exact = [p.id for tier, p in results if tier == TIER_EXACT]
    assert expected in exact


def test_bracket_patterns_split_into_variants():
    from japanese_app.grammar import GrammarPoint
    assert set(GrammarPoint(id="x", level="N4", title="x", pattern="Verb[て]").pattern_variants) == {"Verb", "て"}


def test_search_shows_at_once_and_loads_jisho_and_deepl_in_background(app, client, monkeypatch):
    """Bez cache: gramatyka od razu, słowa (Jisho + DeepL) doładowuje deferred.js z ?pelne=1."""
    from japanese_app.translator.cache import NotCached

    class EnglishDeepL(FakeDeepL):
        def translate_many(self, texts, cached_only=False, **kwargs):
            if cached_only and not set(texts) <= self.translated:
                raise NotCached("brak")
            self.translated.update(texts)
            return ["despite" if kwargs.get("target_lang") == "EN-US" else "PL:" + t for t in texts]

    jisho_cache: set[str] = set()

    def search(self, keyword, limit=None, cached_only=False):
        if cached_only and keyword not in jisho_cache:
            raise NotCached(keyword)
        jisho_cache.add(keyword)
        return [{"japanese": [{"word": "にも関わらず"}], "senses": [{"english_definitions": ["despite"]}]}]

    monkeypatch.setattr(JishoClient, "search", search)
    app.config["DEEPL"] = EnglishDeepL()
    body = client.get("/search?q=mimo").data.decode()
    assert 'data-deferred="/search?q=mimo&amp;pelne=1"' in body and "Gramatyka (" in body
    assert "にも関わらず" not in body
    body = client.get("/search?q=mimo&pelne=1").data.decode()
    assert "にも関わらず" in body and "data-deferred=" not in body
    assert "にも関わらず" in client.get("/search?q=mimo").data.decode()  # potem z cache, od razu
