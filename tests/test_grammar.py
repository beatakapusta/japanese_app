"""Gramatyka: dane w repo, furigana, łączenie z importem Bunpro, parser Bunpro, nawigacja."""
import json

import pytest
from fakes import FakeDeepL

from japanese_app.config import JLPT_LEVELS
from japanese_app.furigana import align
from japanese_app.grammar import GrammarExample, GrammarPoint, GrammarService
from japanese_app.grammar_importer import (
    BunproPoint,
    _page_props,
    _parse_detail,
    _parse_listing,
    merge_into_grammar_files,
    translate_for_view,
)

POLISH_LETTERS = set("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ")


# --- własne dane w data/grammar/ ---

@pytest.fixture
def own_points(data_dir):
    service = GrammarService(data_dir / "grammar")
    return [p for level in JLPT_LEVELS for p in service.by_level(level)]


def test_own_grammar_ids_unique_and_polish(own_points):
    ids = [p.id for p in own_points]
    assert len(ids) == len(set(ids)) == 52
    text = " ".join(p.meaning + p.explanation for p in own_points)
    assert sum(ch in POLISH_LETTERS for ch in text) > 500


def test_every_own_example_aligns_readings(own_points):
    failed = [ex.jp for p in own_points for ex in p.examples if align(ex.jp, ex.kana) is None]
    assert not failed


def test_align_splits_kanji_blocks():
    segments = align("大切な本を読みました。", "たいせつなほんをよみました。")
    assert [(s.text, s.reading) for s in segments if s.reading] == [
        ("大切", "たいせつ"), ("本", "ほん"), ("読", "よ")]
    assert align("お寺だ。", "まったくちがう") is None


# --- import Bunpro: osobny folder, duplikaty, tłumaczenie przy otwarciu ---

def bunpro_point(slug, level="N5", japanese=None, examples=None) -> BunproPoint:
    return BunproPoint(
        slug=slug, level=level, lesson="Lekcja 1: Test", japanese=japanese or slug,
        english_meaning=f"{slug} meaning", order=1, explanation_en="An explanation.",
        examples=examples or [{"jp": "私だ。", "kana": "わたしだ。", "en": "It is me."}],
    )


def test_import_goes_to_separate_folder_and_merges_duplicates(data_dir):
    grammar_dir = data_dir / "grammar"
    own_before = (grammar_dir / "n5.json").read_text(encoding="utf-8")
    stats = merge_into_grammar_files(
        [bunpro_point("だ"), bunpro_point("は", examples=[{"jp": "猫は可愛い。", "kana": "", "en": "Cats are cute."}])],
        grammar_dir,
    )
    assert stats == {"added": 2, "updated": 0, "kept": 0}
    assert (grammar_dir / "imported" / "n5.json").exists()
    assert (grammar_dir / "n5.json").read_text(encoding="utf-8") == own_before

    points = GrammarService(grammar_dir).by_level("N5")
    ids = [p.id for p in points]
    assert "だ" in ids and "は" not in ids  # は jest już we własnym zestawie
    own_wa = next(p for p in points if p.id == "n5-001")
    assert own_wa.title.startswith("は (temat zdania")
    assert "猫は可愛い。" in [e.jp for e in own_wa.examples]  # zdanie z Bunpro dołożone


def test_translate_for_view_uses_feminine_hint():
    point = GrammarPoint(id="x", level="N5", title="x", explanation_en="Explanation.",
                         examples=[GrammarExample(jp="私だ。", en="It is me."),
                                   GrammarExample(jp="本だ。", pl="To książka.")])
    deepl = FakeDeepL()
    explanation, translations = translate_for_view(point, deepl, "female")
    assert explanation == "PL:Explanation."
    assert translations == ["PL:It is me.", "To książka."]  # gotowe tłumaczenie bez zmian
    assert len(deepl.calls) == 2 and "feminine" in deepl.calls[1][1]


def test_bunpro_page_parsing():
    listing = {
        "grammarPoints": [
            {"slug": "だ", "title": "だ", "meaning": "To be", "level": "JLPT5", "lesson_id": 1, "grammar_order": 1},
            {"slug": "x", "title": "x", "meaning": "skip", "level": "Non-JLPT", "lesson_id": 1},
        ],
        "lessons": [{"id": 1, "description": "Basics"}],
    }
    html = f'<script id="__NEXT_DATA__" type="application/json">{json.dumps({"props": {"pageProps": listing}})}</script>'
    points = _parse_listing(_page_props(html))
    assert [(p.slug, p.level, p.lesson) for p in points] == [("だ", "N5", "Lekcja 1: Basics")]

    detail = {
        "reviewable": {"casual_structure": "Noun + <strong>だ</strong>", "nuance_translation": "A <b>casual</b> is."},
        "included": {
            "writeups": [{"body": "<p>First.</p><p>Second.</p>"}],
            "studyQuestions": [
                {"content": "私（わたし）____。", "answer": "だ", "translation": "It <strong>is</strong> me.",
                 "sentenceable_type": "GrammarPoint"},
            ],
        },
    }
    structure, explanation, examples = _parse_detail(detail)
    assert structure == "Rzeczownik + だ"
    assert explanation == "A casual is.\n\nFirst.\n\nSecond."
    assert examples == [{"jp": "私だ。", "kana": "わたしだ。", "en": "It is me."}]


# --- nawigacja i grupowanie ---

def test_neighbors_and_grouping(data_dir):
    service = GrammarService(data_dir / "grammar")
    points = service.by_level("N5")
    prev, nxt, position, total = service.neighbors("N5", points[1].id)
    assert (prev.id, nxt.id, position, total) == (points[0].id, points[2].id, 2, len(points))
    assert service.neighbors("N5", points[0].id)[0] is None
    assert service.neighbors("N5", points[-1].id)[1] is None
    groups = service.grouped("N5")
    assert groups[0][0] == "Twoje punkty" and groups[0][1][0][0] == 1


def test_display_pattern_and_short_meaning(data_dir):
    point = GrammarService(data_dir / "grammar").get("N5", "n5-001")
    assert (point.display_pattern, point.short_meaning) == ("は", "temat zdania – „jeśli chodzi o…”")


def test_lesson_names_translated_on_list(app, client, data_dir):
    merge_into_grammar_files([bunpro_point("だ")], data_dir / "grammar")
    app.config["GRAMMAR"].reload()
    deepl = FakeDeepL()
    app.config["DEEPL"] = deepl
    body = client.get("/jlpt/N5/grammar").data.decode()
    assert "Lekcja 1: PL:Test" in body
    assert len(deepl.calls) == 1  # wszystkie nazwy lekcji w jednym zapytaniu


@pytest.mark.parametrize("pattern, label", [
    ("る-Verb (Negative-Past)", "る-Czasownik (przeczenie, przeszły)"),
    ("Number/Amount + は", "Liczba/Ilość + は"),
    ("Verb[volitional]とする", "Czasownik[wolicjonalna]とする"),
    ("Verbs (Non-past)", "Czasowniki (nieprzeszły)"),
    ("Verb + て+ B", "Czasownik + て+ B"),  # symbole jak B zostają
])
def test_bunpro_pattern_labels_in_polish(pattern, label):
    point = GrammarPoint(id="x", level="N5", title=pattern, pattern=pattern)
    assert point.label == label
    assert point.display_pattern == pattern  # oryginał zostaje do wyszukiwania ("nai form")


def test_bunpro_links_point_to_real_pages(data_dir):
    """Bunpro adresuje punkty japońskim wzorcem (/grammar_points/は) - zmyślone "-wa" dawały 404."""
    from urllib.parse import unquote, urlparse

    for path in (data_dir / "grammar").glob("n*.json"):
        for entry in json.loads(path.read_text(encoding="utf-8"))["points"]:
            url = urlparse(entry["bunpro_url"])
            assert url.netloc == "bunpro.jp" and url.path.startswith("/grammar_points/"), entry["id"]
            assert not unquote(url.path).split("/")[-1].startswith("-"), (entry["id"], entry["bunpro_url"])


def test_imported_twin_brings_real_bunpro_link(data_dir):
    merge_into_grammar_files([bunpro_point("は")], data_dir / "grammar")
    own = json.loads((data_dir / "grammar" / "n5.json").read_text(encoding="utf-8"))
    own["points"][0]["bunpro_url"] = "https://bunpro.jp/grammar_points/-wa"  # stary, zmyślony adres
    (data_dir / "grammar" / "n5.json").write_text(json.dumps(own, ensure_ascii=False), encoding="utf-8")
    point = GrammarService(data_dir / "grammar").get("N5", "n5-001")
    assert point.bunpro_url == "https://bunpro.jp/grammar_points/%E3%81%AF"
