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


def test_align_keeps_spaces_and_line_breaks():
    """Przykłady Bunpro z wariantami w nowych liniach i "見る → 見ます": czytania zostają, a tekst
    się nie zmienia - inaczej strona punktu odrzucała czytania (うverb--ない: żadnej furigany)."""
    jp = "お金はない。\n\n[[\nお金はないです。]]"
    segments = align(jp, "おかねはない。\n\n[[\nおかねはないです。]]")
    assert "".join(s.text for s in segments) == jp
    assert [(s.text, s.reading) for s in segments if s.reading] == [("金", "かね"), ("金", "かね")]
    segments = align("見る → 見ます", "みる → みます")
    assert "".join(s.text for s in segments) == "見る → 見ます"
    assert [s.reading for s in segments if s.reading] == ["み", "み"]
    assert [s.text for s in align(" ありません\n", "ありません")] == [" ありません\n"]


def test_grammar_highlight_keeps_readings_in_multiline_examples():
    from japanese_app.reviews import mark_grammar
    from japanese_app.wk_progress import AnnotatedSegment

    jp = "木は歩かない。\n\n[[\n木は歩かないです。]]"
    segments = [AnnotatedSegment(s.text, s.reading) for s in align(jp, "きはあるかない。\n\n[[\nきはあるかないです。]]")]
    marked = mark_grammar(jp, segments, (jp.index("ない"), jp.index("ない") + 2))
    assert [s.reading for s in marked if s.reading] == ["き", "ある", "き", "ある"]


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
    # lista nie czeka na DeepL: najpierw angielska nazwa, polską dociąga skrypt z /api/.../lekcje
    assert "Lekcja 1: Test" in body and "/api/jlpt/N5/lekcje" in body and not deepl.calls
    assert client.get("/api/jlpt/N5/lekcje").get_json()["Lekcja 1: Test"] == "Lekcja 1: PL:Test"
    assert len(deepl.calls) == 1  # wszystkie nazwy lekcji w jednym zapytaniu
    body = client.get("/jlpt/N5/grammar").data.decode()
    assert "Lekcja 1: PL:Test" in body and "/api/jlpt/N5/lekcje" not in body  # potem z cache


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


# --- dane z Bunpro obok struktury: szczegóły, uwaga, podobne punkty, materiały, nagrania ---

BUNPRO_KA = {
    "reviewable": {
        "slug": "か-or", "part_of_speech_translation": "Particle", "word_type_translation": "Adverbial Particle",
        "register_translation": "Standard", "caution": "<p>Not after <strong>だ</strong>.</p>",
        "casual_structure": "Noun (A) + <strong>か</strong> + Noun (B)",
    },
    "included": {
        "relatedContents": [{
            "relationship_type": "synonym", "body": "Both present alternatives.",
            "first_relatable": {"slug": "か-or", "type_snake": "grammar_point", "level": "JLPT5"},
            "second_relatable": {"slug": "それとも", "title": "それとも", "meaning": "Or", "level": "JLPT2",
                                 "type_snake": "grammar_point"},
        }],
        "supplementalLinks": [{"site": "Wasabi", "description": "Parallel Markers", "link": "https://wasabi-jpn.com/x"},
                              {"site": "Zła", "description": "bez https", "link": "javascript:alert(1)"}],
        "offlineResources": [{"source": "Tobira", "location": "Page 45"}],
        "studyQuestions": [{"content": "パンかごはん____。", "answer": "です", "translation": "Bread or rice.",
                            "female_audio_url": "https://cdn.example/ka.mp3", "sentenceable_type": "GrammarPoint"}],
    },
}


def test_bunpro_extras_are_parsed():
    from japanese_app.grammar_importer import _parse_extras

    extras = _parse_extras(BUNPRO_KA)
    assert extras["details"] == {"part_of_speech": "Particle", "word_type": "Adverbial Particle", "register": "Standard"}
    assert extras["caution_en"] == "Not after だ."
    assert extras["related"] == [{"slug": "それとも", "title": "それとも", "meaning_en": "Or", "level": "N2",
                                  "relation": "synonym", "note_en": "Both present alternatives."}]
    assert extras["links"] == [{"site": "Wasabi", "description": "Parallel Markers", "url": "https://wasabi-jpn.com/x"}]
    assert extras["books"] == [{"source": "Tobira", "location": "Page 45"}]
    assert _parse_detail(BUNPRO_KA)[2][0]["audio"] == "https://cdn.example/ka.mp3"


def test_enrich_keeps_translations_and_adds_extras(monkeypatch):
    from japanese_app.grammar_importer import BunproImporter

    entry = {"id": "か-or", "meaning": "lub, albo", "explanation": "Moje wyjaśnienie.",
             "bunpro_url": "https://bunpro.jp/grammar_points/x", "examples": [{"jp": "パンかごはんです。", "pl": "Chleb lub ryż."}]}
    importer = BunproImporter(deepl=None)
    monkeypatch.setattr(importer, "_get_props", lambda url: BUNPRO_KA)
    assert importer.enrich_entry(entry)
    assert entry["meaning"] == "lub, albo" and entry["explanation"] == "Moje wyjaśnienie."  # bez zmian
    assert entry["details"]["register"] == "Standard" and entry["related"][0]["slug"] == "それとも"
    assert entry["examples"][0] == {"jp": "パンかごはんです。", "pl": "Chleb lub ryż.", "audio": "https://cdn.example/ka.mp3"}


def test_grammar_page_shows_details_related_materials_and_audio(app, client, data_dir):
    from fakes import FakeDeepL
    from japanese_app.grammar_importer import BunproImporter

    point = bunpro_point("か-or", japanese="か", examples=[{"jp": "パンかごはんです。", "en": "Bread or rice."}])
    other = bunpro_point("それとも", japanese="それとも")
    merge_into_grammar_files([point, other], data_dir / "grammar")
    path = data_dir / "grammar" / "imported" / "n5.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    importer = BunproImporter(deepl=None)
    importer._get_props = lambda url: BUNPRO_KA
    for entry in data["points"]:
        if entry["id"] == "か-or":
            importer.enrich_entry(entry)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    app.config["GRAMMAR"].reload()
    app.config["DEEPL"] = FakeDeepL()

    # か z Bunpro łączy się z własnym punktem か (n5-007) - dane z Bunpro przechodzą na niego
    page = client.get("/jlpt/N5/grammar/n5-007?pelne=1").get_data(as_text=True)
    assert "Szczegóły" in page and "partykuła przysłówkowa" in page and "neutralny" in page
    assert "Uwaga" in page and "PL:Not after" in page
    assert "Podobne punkty" in page and 'href="/jlpt/N5/grammar/%E3%81%9D%E3%82%8C%E3%81%A8%E3%82%82"' in page
    assert "PL:Both present alternatives." in page and "podobne</span>" in page
    assert "https://wasabi-jpn.com/x" in page and "javascript:" not in page and "Tobira" in page and "s. 45" in page
    assert 'data-audio="https://cdn.example/ka.mp3"' in page


# --- kolory w strukturze i legenda ---

def test_structure_keeps_bunpro_colors():
    from japanese_app.grammar_importer import _parse_structure

    props = {"reviewable": {
        "casual_structure": "<span class='gp-popout'>［い］Adjective［<del>い</del>］</span>+ <span class='chui'>けれ</span>"
                            "<strong>ば</strong><br><br><br>［る<sup>5</sup>］Verb ￫ 座（すわ）<del>る</del> + &lt;x&gt;",
        "polite_structure": "Noun + <strong>です</strong>",
    }}
    plain, markup = _parse_structure(props)
    assert plain == "Potocznie:\n［い］Przymiotnik［い］+ ければ\n\n［る5］Czasownik ￫ 座（すわ）る + <x>\n\nGrzecznie:\nRzeczownik + です"
    assert markup == ("Potocznie:\n［い］Przymiotnik［<del>い</del>］+ <em>けれ</em><b>ば</b>\n\n"
                      "［る<sup>5</sup>］Czasownik ￫ 座（すわ）<del>る</del> + &lt;x&gt;\n\nGrzecznie:\nRzeczownik + <b>です</b>")
    assert _parse_structure({"reviewable": {"casual_structure": "Noun + だ"}}) == ("Rzeczownik + だ", "")


def test_structure_html_filter_escapes_and_highlights():
    from japanese_app.web.explanation import structure_html

    html = str(structure_html("見（み）<del>る</del> + <em>れ</em><b>ば</b>\n<script>x</script> Verb［stem］"))
    assert html == ('<div class="st-line"><ruby>見<rt>み</rt></ruby><del>る</del> + <em>れ</em><b>ば</b></div>'
                    '<div class="st-line">&lt;script&gt;x&lt;/script&gt; Czasownik［rdzeń -masu］</div>')
    # bez kolorów w danych - wyróżniony sam wzorzec, nie każde jego wystąpienie
    assert str(structure_html("Noun (A) + の + Noun (B)", "の")) == \
        '<div class="st-line">Rzeczownik (A) + <b>の</b> + Rzeczownik (B)</div>'


def test_structure_closes_tags_left_open_by_bunpro():
    """うverb--ない: "ある ￫ <em>あり<b>ません</b>" bez </em>. Przeglądarka ciągnęła kursywę przez całą
    stronę i wkładała kolumnę z wyjaśnieniem do <em> - traciła szerokość dwóch kolumn."""
    from japanese_app.web.explanation import structure_html

    html = str(structure_html("ある ￫ <em>あり<b>ません</b>\n<em>ない</b>です"))
    assert html == ('<div class="st-line">ある ￫ <em>あり<b>ません</b></em></div>'
                    '<div class="st-line"><em>ないです</em></div>')


def test_structure_tag_closed_on_the_next_line_continues_there():
    """がいる: Bunpro "<b>が<br>+ いる</b>" - pogrubienie (część wzorca) obejmuje też drugą linijkę."""
    from japanese_app.web.explanation import structure_html

    html = str(structure_html("Rzeczownik + <b>が\n+ いる</b>\nRzeczownik + が"))
    assert html == ('<div class="st-line">Rzeczownik + <b>が</b></div>'
                    '<div class="st-line"><b>+ いる</b></div>'
                    '<div class="st-line">Rzeczownik + が</div>')


def test_structure_conjugation_table_is_laid_out():
    """いい: nagłówki sekcji, etykieta / forma w wierszach, bez "Grzecznie, ..." pod "Grzecznie"."""
    from japanese_app.web.explanation import structure_html

    html = str(structure_html("Potocznie:\nNieprzeszły: いい\n\nGrzecznie:\nGrzecznie, przeszły: よかった＋です"))
    assert html == ('<div class="st-head">Potocznie</div>'
                    '<div class="st-row"><span class="st-label">Nieprzeszły</span><span class="st-form">いい</span></div>'
                    '<div class="st-gap"></div><div class="st-head">Grzecznie</div>'
                    '<div class="st-row"><span class="st-label">Przeszły</span><span class="st-form">よかった＋です</span></div>')


def test_link_slugs_are_not_translated(app):
    """Slug Bunpro "る-Verbs" w odnośniku zostaje - tłumaczymy tylko widoczny tekst."""
    from japanese_app.grammar import polish_markup
    from japanese_app.web.explanation import structure_html

    markup = '<a gp="%E3%82%8B-Verbs">Verb</a>'
    assert polish_markup(markup) == '<a gp="%E3%82%8B-Verbs">Czasownik</a>'
    with app.test_request_context():
        assert 'href="/jlpt/bunpro/%E3%82%8B-Verbs">Czasownik</a>' in str(structure_html(markup))


def test_enrich_adds_colors_but_keeps_translated_lines(monkeypatch):
    from japanese_app.grammar_importer import ENRICH_VERSION, BunproImporter, enrich_grammar_files

    props = {"reviewable": {"casual_structure": "Noun + <strong>か</strong><br><br>(*) Only <strong>in</strong> speech"}}
    entry = {"id": "x", "bunpro_url": "https://bunpro.jp/grammar_points/x", "enriched": True,
             "structure": "Rzeczownik + か\n\n(*) Tylko w mowie"}
    importer = BunproImporter(deepl=None)
    monkeypatch.setattr(importer, "_get_props", lambda url: props)
    assert importer.enrich_entry(entry)
    assert entry["structure"] == "Rzeczownik + か\n\n(*) Tylko w mowie"  # bez zmian
    assert entry["structure_html"] == "Rzeczownik + <b>か</b>\n\n(*) Tylko w mowie"
    assert ENRICH_VERSION > 1  # stare "enriched": true przechodzą uzupełnianie jeszcze raz


def test_grammar_page_has_colored_structure_and_legend(app, client, data_dir):
    point = bunpro_point("ば-cond", japanese="ば")
    point.structure = "Czasownik［ば］"
    point.structure_html = "Czasownik［<b>ば</b>］"
    merge_into_grammar_files([point], data_dir / "grammar")
    app.config["GRAMMAR"].reload()
    page = client.get("/jlpt/N5/grammar/ば-cond").get_data(as_text=True)
    assert "Czasownik［<b>ば</b>］" in page
    assert 'id="structure-legend"' in page and "data-open-legend" in page
    assert "Legenda konstrukcji" in page and "未然形" in page and "Czasownik［<del>ない</del>］" in page


# --- odnośniki w strukturze, kopie, przykłady ---

def test_structure_links_to_other_points(app, client):
    from japanese_app.grammar_importer import _parse_structure
    from japanese_app.web.explanation import structure_html

    props = {"reviewable": {"casual_structure":
             "<span class='gp-popout' data-gp-id='28'>［な］Adjective</span> + "
             "<span class='chui'><span class='gp-popout' data-gp-id='123'>なら</span></span>"
             "<span class='gp-popout' data-gp-id='999'>Noun</span>"}}
    markup = _parse_structure(props, {"28": "な-adjectives", "123": "なら"})[1]
    assert markup == ('<a gp="%E3%81%AA-adjectives">［な］Przymiotnik</a> + '
                      '<em><a gp="%E3%81%AA%E3%82%89">なら</a></em>Rzeczownik')  # 999 - nie ma na liście
    with app.test_request_context():
        html = str(structure_html(markup))
    assert '<a class="gp-link" href="/jlpt/bunpro/%E3%81%AA-adjectives">［な］Przymiotnik</a>' in html
    # punkt spoza aplikacji - strona Bunpro
    assert client.get("/jlpt/bunpro/nie-ma-takiego").headers["Location"] == "https://bunpro.jp/grammar_points/nie-ma-takiego"


def test_bunpro_link_goes_to_point_in_app(app, client, data_dir):
    merge_into_grammar_files([bunpro_point("それとも", japanese="それとも")], data_dir / "grammar")
    app.config["GRAMMAR"].reload()
    location = client.get("/jlpt/bunpro/それとも").headers["Location"]
    assert location.startswith("/jlpt/N5/grammar/")


def test_backup_keeps_last_copies(tmp_path):
    from datetime import datetime, timedelta

    from japanese_app.grammar_importer import BACKUPS_KEPT, backup_grammar_file

    path = tmp_path / "n5.json"
    path.write_text("{}", encoding="utf-8")
    start = datetime(2026, 11, 1, 12)
    for i in range(BACKUPS_KEPT + 2):
        backup_grammar_file(path, now=start + timedelta(minutes=i))
    copies = sorted(p.name for p in (tmp_path / "kopie").iterdir())
    assert len(copies) == BACKUPS_KEPT and copies[-1] == "n5-20261101-120400.json"


def test_examples_highlight_the_grammar_point():
    from japanese_app.reviews import grammar_span, mark_grammar
    from japanese_app.wk_progress import AnnotatedSegment

    point = GrammarPoint(id="ka", level="N5", title="か", pattern="か")
    ex = GrammarExample(jp="学生ですか。", cloze="学生です＿＿。", answers=["か"])
    assert grammar_span(ex, point) == (4, 5)
    segments = [AnnotatedSegment("学生", "がくせい", True), AnnotatedSegment("ですか。")]
    marked = mark_grammar(ex.jp, segments, grammar_span(ex, point))
    assert [(s.text, s.grammar) for s in marked] == [("学生", False), ("です", False), ("か", True), ("。", False)]
    # bez dopasowanych czytań - całe zdanie podzielone tylko na fragmenty
    assert [s.text for s in mark_grammar(ex.jp, None, (4, 5)) if s.grammar] == ["か"]
    # przykład bez luki i bez wzorca w zdaniu - bez wyróżnienia
    assert grammar_span(GrammarExample(jp="はい。"), point) is None


def test_example_sentences_end_with_a_full_stop():
    from japanese_app.grammar import end_sentence

    assert end_sentence("私の本", japanese=True) == "私の本。"
    assert end_sentence("自転車はいいね。︎", japanese=True) == "自転車はいいね。"  # niewidoczny znak z Bunpro
    assert end_sentence("これは本です＿＿", japanese=True) == "これは本です＿＿。"
    assert end_sentence("「はい」", japanese=True) == "「はい」"
    assert end_sentence("見る → 見ます", japanese=True) == "見る → 見ます"  # tabelka odmiany, nie zdanie
    assert end_sentence("Moja książka") == "Moja książka."
    assert end_sentence("'It is mine'") == "'It is mine'."
    assert end_sentence("Naprawdę?") == "Naprawdę?" and end_sentence("") == ""


def test_particle_is_not_a_review_hint():
    from japanese_app.reviews import tense_pl

    assert tense_pl("Particle") == ""
    assert tense_pl("Particle, Non-exhaustive") == "przykładowo (nie wszystko)"


# --- warianty zdań z Bunpro: [[ … ]] ---

VARIANT_EXAMPLE = {
    "jp": "[[テレビを見ない。\n]]\n\nテレビを見ないです。\n\n[[\nテレビを見ません。]]",
    "kana": "[[テレビをみない。\n]]\n\nテレビをみないです。\n\n[[\nテレビをみません。]]",
    "cloze": "[[テレビを見ない。\n]]\n\nテレビを＿＿。\n\n[[\nテレビを見ません。]]",
    "answers": ["見ないです", "みないです"], "en": "I do not watch TV.",
}


def test_bunpro_variants_are_separate_sentences(data_dir):
    """W [[ … ]] Bunpro trzyma inne formy zdania (tu: zwykła i ません) - w powtórce ich nie widać.
    Zdanie spoza nawiasów jest przykładem, a warianty osobnymi zdaniami, bez znaczników."""
    merge_into_grammar_files([bunpro_point("ない-x", japanese="ない", examples=[VARIANT_EXAMPLE])],
                             data_dir / "grammar")
    ex = GrammarService(data_dir / "grammar").get("N5", "ない-x").examples[0]
    assert (ex.jp, ex.kana, ex.cloze) == ("テレビを見ないです。", "テレビをみないです。", "テレビを＿＿。")
    assert ex.variants == [("テレビを見ない。", "テレビをみない。"), ("テレビを見ません。", "テレビをみません。")]


def test_grammar_page_lists_variants_with_readings(app, client, data_dir):
    merge_into_grammar_files([bunpro_point("ない-x", japanese="ない", examples=[VARIANT_EXAMPLE])],
                             data_dir / "grammar")
    app.config["GRAMMAR"].reload()
    page = client.get("/jlpt/N5/grammar/ない-x").get_data(as_text=True)
    assert "[[" not in page and "]]" not in page
    assert "Inne formy" in page
    assert page.count("見<rt>み</rt></ruby>") == 3  # zdanie i oba warianty z czytaniem
