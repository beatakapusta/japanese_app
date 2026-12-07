"""Wyjaśnienie punktu gramatyki jako czytelny HTML (filtr Jinja "explanation_html").

Teksty to zwykłe akapity (własne punkty) albo przetłumaczone objaśnienia Bunpro.
Wyłapujemy w nich strukturę, której nie widać w jednym bloku tekstu:
- pierwszy akapit dłuższego objaśnienia = krótkie podsumowanie (wyróżnione),
- krótki akapit bez kropki ("Uwaga", "Ciekawostka") = nagłówek ramki z następnym akapitem,
- "(1) ... (2) ..." w zdaniu = lista numerowana,
- "Forma uprzejma: ...", "Pokrewne: ..." = wiersze etykieta / treść,
- "Nie myl z ...", "Uwaga: ..." = ostrzeżenie,
- w tekście: japońskie wstawki (klikalne kanji), 一（ひと）つ jako furigana,
  tłumaczenia w cudzysłowie i miejsca (A)/(B) ze struktury.
"""
from __future__ import annotations

import html
import re
from urllib.parse import unquote

from flask import url_for
from markupsafe import Markup, escape

from ..furigana import has_japanese, is_kanji
from ..grammar import STRUCTURE_TAG_RE, polish_structure

_KANA = "぀-ヿ"
_KANJI = "㐀-鿿一-鿿々"
_JP = f"{_KANA}{_KANJI}"

_FURIGANA_RE = re.compile(rf"(?P<furi>[{_KANJI}]+)[（(](?P<kana>[{_KANA}]+)[）)]")
_INLINE_RE = re.compile(
    rf"[（(](?P<slot>[A-E])[）)]"
    rf"|'(?P<q1>[^'\s,](?:[^'\n]{{0,78}}[^'\s,])?)'|„(?P<q2>[^”\"\n]{{1,120}})[”\"]|“(?P<q3>[^”\n]{{1,120}})”"
    rf"|(?P<jp>[~～〜]?[{_JP}ー・]+(?:[~～〜/／][{_JP}ー・]+)*[~～〜]?)"
)
_SENTENCE_END_RE = re.compile(r"[.!?…][)'\"”’]*\s+")
_NEXT_SENTENCE_RE = re.compile(rf"[A-ZĄĆĘŁŃÓŚŹŻ0-9~～〜(（'\"„{_JP}]")
_ABBREV_RE = re.compile(r"\b(?:np|godz|tzw|itp|itd|m\.in|ok|wg|ang|jap|dosł|zob|tj|pkt|nr|e\.g|i\.e|etc|vs)\.$", re.I)
_NUMBER_RE = re.compile(r"\s*\((\d)\)\s*")
_LABEL_RE = re.compile(r"^(?P<label>[^\s:().,;'„\"][^:.!?()'„\"]{0,32}?):\s+(?P<body>\S.*)$", re.S)
_HEADING_MAX = 40
_WARNING_WORDS = {"uwaga", "ważne", "pamiętaj", "ostrzeżenie", "caution", "warning", "note", "important"}


def _jp(text: str) -> Markup:
    """Japońska wstawka: wyróżniona, każde kanji klikalne (okienko z czytaniem, readings.js)."""
    inner = Markup("").join(
        Markup('<span class="kanji-lookup" role="button" tabindex="0">{}</span>').format(ch)
        if is_kanji(ch) else escape(ch)
        for ch in text
    )
    return Markup('<span class="expl-jp font-jp">{}</span>').format(inner)


def _inline(text: str, quotes: bool = True) -> Markup:
    """Tekst akapitu: 一（ひと）つ jako furigana, reszta przez _inline_part."""
    out: list[Markup] = []
    pos = 0
    for m in _FURIGANA_RE.finditer(text):
        out.append(_inline_part(text[pos:m.start()], quotes))
        out.append(Markup('<ruby class="expl-jp font-jp">{}<rt>{}</rt></ruby>').format(m.group("furi"), m.group("kana")))
        pos = m.end()
    out.append(_inline_part(text[pos:], quotes))
    return Markup("").join(out)


def _inline_part(text: str, quotes: bool) -> Markup:
    out: list[Markup] = []
    pos = 0
    for m in _INLINE_RE.finditer(text):
        quoted = m.group("q1") or m.group("q2") or m.group("q3")
        if quoted and not quotes:
            continue
        out.append(escape(text[pos:m.start()]))
        if m.group("slot"):
            out.append(Markup('<span class="expl-slot" title="miejsce ({0}) ze struktury">{0}</span>').format(m.group("slot")))
        elif quoted:
            out.append(Markup('<span class="expl-quote">„{}”</span>').format(_inline(quoted, quotes=False)))
        else:
            out.append(_jp(m.group("jp")))
        pos = m.end()
    out.append(escape(text[pos:]))
    return Markup("").join(out)


def split_sentences(paragraph: str) -> list[str]:
    """Zdania akapitu - bez cięcia po skrótach ("np. 友達に話す") i w środku cytatów ("na...', ")."""
    sentences, start = [], 0
    for m in _SENTENCE_END_RE.finditer(paragraph):
        head = paragraph[start:m.start() + 1]
        if _ABBREV_RE.search(head) or not _NEXT_SENTENCE_RE.match(paragraph, m.end()):
            continue
        sentences.append(paragraph[start:m.end()].strip())
        start = m.end()
    sentences.append(paragraph[start:].strip())
    return [s for s in sentences if s]


def _numbered(sentence: str) -> tuple[str, list[str]] | None:
    """"Ma kilka funkcji: (1) a; (2) b." -> ("Ma kilka funkcji:", ["a", "b"])."""
    numbers = [int(n) for n in _NUMBER_RE.findall(sentence)]
    if len(numbers) < 2 or numbers != list(range(1, len(numbers) + 1)):
        return None
    intro, *items = _NUMBER_RE.split(sentence)[::2]
    items = [i.strip().rstrip(";,").strip() for i in items]
    if items:
        items[-1] = items[-1].rstrip(".")
    return intro.strip(), [i for i in items if i]


def _is_warning(sentence: str, label: str = "") -> bool:
    return label.lower() in _WARNING_WORDS or sentence.startswith(("Nie myl", "Nie należy myl", "Nie mylić"))


def _paragraph(text: str, facts_allowed: bool = True) -> Markup:
    """Akapit -> zwykły tekst, lista numerowana, wiersze "etykieta: treść" i ostrzeżenia.

    Wiersze tylko w krótkich, jednoakapitowych objaśnieniach (własne punkty) - w prozie
    Bunpro "Niuansami tymi są: ..." to zwykłe zdanie, nie etykieta.
    """
    blocks: list[Markup] = []
    plain: list[str] = []
    facts: list[tuple[str, str]] = []

    def flush() -> None:
        if plain:
            blocks.append(Markup("<p>{}</p>").format(_inline(" ".join(plain))))
            plain.clear()
        if facts:
            rows = Markup("").join(
                Markup("<div><dt>{}</dt><dd>{}</dd></div>").format(_inline(label), _inline(body))
                for label, body in facts
            )
            blocks.append(Markup('<dl class="expl-facts">{}</dl>').format(rows))
            facts.clear()

    for sentence in split_sentences(text):
        numbered = _numbered(sentence)
        label = _LABEL_RE.match(sentence) if not numbered else None
        if numbered:
            flush()
            intro, items = numbered
            if intro:
                blocks.append(Markup("<p>{}</p>").format(_inline(intro)))
            blocks.append(Markup('<ol class="expl-list">{}</ol>').format(
                Markup("").join(Markup("<li>{}</li>").format(_inline(i)) for i in items)))
        elif _is_warning(sentence, label.group("label") if label else ""):
            flush()
            body = label.group("body") if label and _is_warning("", label.group("label")) else sentence
            blocks.append(Markup('<div class="expl-note expl-warning"><span class="expl-note-title">Uwaga</span>{}</div>')
                          .format(_inline(body)))
        elif facts_allowed and label and len(label.group("label").split()) <= 5:
            if plain:
                flush()
            facts.append((label.group("label"), label.group("body")))
        else:
            if facts:
                flush()
            plain.append(sentence)
    flush()
    return Markup("").join(blocks)


def _is_heading(paragraph: str) -> bool:
    return len(paragraph) <= _HEADING_MAX and "\n" not in paragraph and not paragraph.endswith((".", "!", "?", ":", ")"))


# DeepL czasem powtarza słowo w cudzysłowie: „często”, „często” lub „dobrze”.
_REPEATED_QUOTE_RE = re.compile(r"(„[^”\n]{1,80}”|\"[^\"\n]{1,80}\")(?:\s*,\s*\1)+")


def explanation_html(text: str) -> Markup:
    text = _REPEATED_QUOTE_RE.sub(r"\1", text or "")
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    out: list[Markup] = []
    single = len(paragraphs) == 1
    i = 0
    while i < len(paragraphs):
        par = paragraphs[i]
        if _is_heading(par) and i + 1 < len(paragraphs):
            warning = par.lower() in _WARNING_WORDS
            out.append(Markup('<div class="expl-note{}"><span class="expl-note-title">{}</span>{}</div>').format(
                " expl-warning" if warning else "", par, _paragraph(paragraphs[i + 1], facts_allowed=False)))
            i += 2
            continue
        if i == 0 and len(paragraphs) > 1:
            out.append(Markup('<div class="expl-lead">{}</div>').format(_paragraph(par, facts_allowed=False)))
        else:
            out.append(_paragraph(par, facts_allowed=single))
        i += 1
    return Markup('<div class="expl">{}</div>').format(Markup("").join(out))


_STRUCTURE_PARTS_RE = re.compile(f"({STRUCTURE_TAG_RE.pattern})")
_PATTERN_NOISE_RE = re.compile(r"[~〜～\s]")


def structure_html(text: str, pattern: str = "") -> Markup:
    """Struktura punktu (filtr "structure_html"): kolory Bunpro (<b>, <em>, <del>, <sup>)
    przechodzą, reszta jest escapowana, 方（かた） staje się furiganą. Struktura bez kolorów
    (własne punkty) - wyróżniamy sam wzorzec między plusami: "Rzeczownik + は"."""
    parts = _STRUCTURE_PARTS_RE.split(text or "")  # tłumaczymy tylko tekst, nie adresy w <a gp>
    pattern = _PATTERN_NOISE_RE.sub("", pattern or "")
    out: list[str] = []
    for i, part in enumerate(parts):
        if i % 2:  # znacznik z listy dozwolonych
            if part.startswith("<a gp="):  # odnośnik do innego punktu
                href = url_for("grammar_by_bunpro", slug=unquote(part[len('<a gp="'):-2]))
                part = f'<a class="gp-link" href="{escape(href)}">'
            out.append(part)
            continue
        safe = str(escape(polish_structure(html.unescape(part))))
        if len(parts) == 1 and pattern:
            safe = re.sub(
                rf"(^|[+＋]\s*)({re.escape(str(escape(pattern)))})(?=\s*(?:[+＋,、。(（]|$))",
                r"\1<b>\2</b>", safe, flags=re.M,
            )
        out.append(_FURIGANA_RE.sub(r"<ruby>\g<furi><rt>\g<kana></rt></ruby>", safe))
    return Markup(_structure_layout("".join(out)))


_TAG_RE = re.compile(r"<[^>]+>")
_LABEL_MAX = 40  # "Grzecznie, przeszły, przeczenie" - etykieta, nie zdanie
_INLINE_TAG_RE = re.compile(r"<(/?)(b|em|del|sup|a|ruby|rt)\b[^>]*>")


def _scan_tags(line: str) -> tuple[list[str], list[str], set[str]]:
    """(części linijki bez zbędnych zamknięć, znaczniki niezamknięte, nazwy zbędnych zamknięć)."""
    out: list[str] = []
    open_tags: list[str] = []
    stray: set[str] = set()
    pos = 0
    for match in _INLINE_TAG_RE.finditer(line):
        out.append(line[pos:match.start()])
        pos = match.end()
        closing, name = match.group(1), match.group(2)
        if not closing:
            open_tags.append(name)
            out.append(match.group(0))
        elif name in open_tags:
            while open_tags:  # domyka też znaczniki otwarte w środku
                top = open_tags.pop()
                out.append(f"</{top}>")
                if top == name:
                    break
        else:
            stray.add(name)
    out.append(line[pos:])
    return out, open_tags, stray


def _balanced(line: str, carried: list[str] = ()) -> tuple[str, list[str]]:
    """Linijka z domkniętymi znacznikami i znaczniki, których sama nie zamknęła.

    Bunpro zostawia czasem otwarte <em> (うverb--ない: "<em>あり<b>ません</b>") - przeglądarka
    ciągnęła wtedy kursywę przez resztę strony i wkładała kolumnę z wyjaśnieniem do <em>, a ta
    traciła szerokość. `carried` (otwarte w poprzedniej linijce) wracają tylko tam, gdzie linijka
    je zamyka: "<b>が<br>+ いる</b>" (がいる) - pogrubienie obejmuje obie linijki."""
    reopen = [name for name in carried if name in _scan_tags(line)[2]]
    out, open_tags, _ = _scan_tags("".join(f"<{name}>" for name in reopen) + line)
    return "".join(out) + "".join(f"</{name}>" for name in reversed(open_tags)), open_tags


def _structure_layout(markup: str) -> str:
    """Linijki struktury jako bloki: "Potocznie:" - nagłówek, "Przeszły: よかった" - wiersz
    etykieta / forma (jak tabelka odmiany), reszta - zwykła linijka. Pod nagłówkiem
    "Grzecznie:" etykiety bez powtórzonego "Grzecznie, ..."."""
    out: list[str] = []
    section = ""
    still_open: list[str] = []
    for line in markup.split("\n"):
        line, still_open = _balanced(line, still_open)
        text = html.unescape(_TAG_RE.sub("", line)).strip()
        if not text:
            if out and not out[-1].startswith('<div class="st-gap"'):
                out.append('<div class="st-gap"></div>')
            continue
        if text.endswith(":") and len(text) <= _LABEL_MAX and not has_japanese(text) and "<" not in line:
            section = text[:-1].strip()
            out.append(f'<div class="st-head">{line[:-1]}</div>')
            continue
        label, sep, form = line.partition(": ")
        if sep and form.strip() and len(label) <= _LABEL_MAX and not has_japanese(label) and not re.search(r"[<&+＋]", label):
            if section and label.lower().startswith(section.lower() + ", "):
                label = label[len(section) + 2:]
                label = label[:1].upper() + label[1:]
            out.append(f'<div class="st-row"><span class="st-label">{label}</span>'
                       f'<span class="st-form">{form.strip()}</span></div>')
            continue
        out.append(f'<div class="st-line">{line}</div>')
    if out and out[-1].startswith('<div class="st-gap"'):
        out.pop()
    return "".join(out)
