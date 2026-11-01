"""Wyjaśnienia gramatyki: listy, wiersze "etykieta: treść", ramki i wyróżnienia w tekście."""
from japanese_app.web.explanation import explanation_html, split_sentences


def test_sentences_do_not_break_on_abbreviations_or_quotes():
    text = "Odbiorca (np. 友達に話す - 'mówić'). Jak na...', 'pomimo'. Nie myl z で."
    assert split_sentences(text) == ["Odbiorca (np. 友達に話す - 'mówić').", "Jak na...', 'pomimo'.", "Nie myl z で."]


def test_numbered_functions_become_list_and_confusion_a_warning():
    html = str(explanation_html("に ma kilka funkcji: (1) cel - 'do'; (2) miejsce (np. 家にいる); (3) czas. Nie myl z で (miejsce)."))
    assert '<ol class="expl-list"><li>cel - <span class="expl-quote">„do”</span></li><li>miejsce' in html
    assert "<li>czas</li></ol>" in html  # bez średnika i kropki na końcu
    assert '<div class="expl-note expl-warning"><span class="expl-note-title">Uwaga</span>Nie myl z' in html


def test_labelled_sentences_become_rows_only_in_short_explanations():
    short = str(explanation_html("Wyraża pewność. Forma uprzejma: ~に違いありません. Pokrewne: ~はずだ (słabsze)."))
    assert "<p>Wyraża pewność.</p>" in short
    assert short.count("<dt>") == 2 and "<dt>Forma uprzejma</dt>" in short
    long = str(explanation_html("Podsumowanie.\n\nNiuansami tymi są: 'nie' lub 'nie mogę'."))
    assert "<dt>" not in long and '<div class="expl-lead">' in long


def test_heading_paragraph_frames_the_next_one():
    html = str(explanation_html("Krótko.\n\nTreść o (A).\n\nUwaga\n\nNie używaj z (B).\n\nCiekawostka\n\nCoś."))
    assert '<div class="expl-note expl-warning"><span class="expl-note-title">Uwaga</span><p>Nie używaj z' in html
    assert '<div class="expl-note"><span class="expl-note-title">Ciekawostka</span><p>Coś.</p></div>' in html
    assert html.count('class="expl-slot"') == 2


def test_inline_japanese_furigana_and_escaping():
    html = str(explanation_html("Licznik の一（ひと）つ <b>to</b> 行く."))
    assert '<ruby class="expl-jp font-jp">一<rt>ひと</rt></ruby>' in html
    assert '<span class="expl-jp font-jp">の</span>' in html
    assert '<span class="kanji-lookup" role="button" tabindex="0">行</span>' in html  # kanji klikalne
    assert "&lt;b&gt;to&lt;/b&gt;" in html


def test_grammar_page_uses_formatted_explanation(client):
    page = client.get("/jlpt/N5/grammar/n5-001").get_data(as_text=True)
    assert '<div class="expl">' in page


def test_repeated_quoted_words_from_deepl_are_removed():
    from japanese_app.web.explanation import explanation_html

    html = str(explanation_html("Słowo oznacza „często”, „często” lub „dobrze”."))
    assert html.count("często") == 1 and "dobrze" in html
