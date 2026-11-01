"""Pytania do powtórek gramatyki.

- "cloze": zdanie z luką - z ćwiczeń Bunpro (z odpowiedziami, słowem do odmiany
  i wymagana forma) albo wyznaczone po wzorcu punktu (np. "ても" w zdaniu),
- "meaning": gdy luki nie da się zrobić - wzorzec i pytanie "co znaczy?" z samooceną.

Najpierw wybieramy zdania, których wszystkie kanji znasz z WaniKani.
"""
from __future__ import annotations

import random
import re
import unicodedata
from dataclasses import dataclass, field, replace

from .furigana import kanji_in
from .grammar import CLOZE_BLANK, GrammarExample, GrammarPoint, end_sentence, polish_structure
from .wk_progress import AnnotatedSegment, WaniKaniProgress


# Wskazówki do ćwiczeń Bunpro (pole "tense": forma, styl albo niuans) -> po polsku.
TENSE_LABELS = {
    # forma i czas
    "standard": "forma zwykła", "polite": "forma uprzejma", "semi-polite": "półuprzejmie",
    "casual": "potocznie", "colloquial": "potocznie", "formal": "formalnie",
    "dictionary": "forma słownikowa", "non-past": "czas nieprzeszły", "past": "czas przeszły",
    "negative": "przeczenie", "negative-past": "przeczenie w przeszłości",
    "negative non-past": "przeczenie w nieprzeszłym", "progressive": "forma ciągła",
    "past-progressive": "ciągła w przeszłości", "negative-progressive": "ciągła przecząca",
    "negative-past-progressive": "ciągła przecząca w przeszłości", "continuous": "forma ciągła",
    "ongoing": "trwające", "request": "prośba", "command": "rozkaz", "imperative": "rozkaz",
    "question": "pytanie", "interrogative": "pytanie", "volitional": "forma wolicjonalna",
    "casual volitional": "wolicjonalna potoczna", "potential": "forma potencjalna",
    "passive": "strona bierna", "past-passive": "bierna w przeszłości",
    "causative": "forma kauzatywna", "causative-past": "kauzatywna w przeszłości",
    "causative-passive": "kauzatywno-bierna", "past-causative-passive": "kauzatywno-bierna w przeszłości",
    "conditional": "tryb warunkowy", "hypothetical": "hipotetycznie", "te-form": "forma -te",
    "て": "forma -te", "conjunctive": "łącząco", "conjuntive": "łącząco",
    "formal conjunctive": "łącząco, formalnie", "transitive": "przechodni", "intransitive": "nieprzechodni",
    "nominalization": "nominalizacja", "verb nominalizer": "nominalizacja czasownika",
    "adjectivization": "jako przymiotnik", "particle": "partykuła", "pluralizer": "liczba mnoga",
    "abbreviation": "skrót", "interjection": "wykrzyknik", "exclamation": "wykrzyknienie",
    "quotation": "cytat", "short → polite": "krótka → uprzejma",
    # styl i rejestr
    "literary": "literacko", "archaic": "archaicznie", "old-fashioned": "staroświecko",
    "idiomatic": "idiomatycznie", "sonkeigo": "sonkeigo (zwrot grzecznościowy)",
    "kenjougo": "kenjōgo (forma skromna)", "masculine": "męski styl", "feminine": "kobiecy styl",
    "childish": "dziecięco", "authoritative": "stanowczo", "assertive": "stanowczo",
    "polite assertive": "stanowczo, uprzejmie", "neutral": "neutralnie", "apologetic": "przepraszająco",
    # niuans
    "emphatic": "z naciskiem", "emphasis on cause": "nacisk na przyczynę",
    "emphasis on order": "nacisk na kolejność", "emphasis on occurrence": "nacisk na zdarzenie",
    "emphasis on occurence": "nacisk na zdarzenie", "emphasis on effect": "nacisk na skutek",
    "emphasis on interval": "nacisk na odstęp", "extent": "stopień", "contrastive": "kontrast",
    "inclusive": "włączająco", "exclusive": "wyłącznie", "exhaustive": "wyczerpująco",
    "non-exhaustive": "przykładowo (nie wszystko)", "restrictive": "ograniczająco",
    "subjective": "subiektywnie", "objective": "obiektywnie", "unexpected": "nieoczekiwanie",
    "unexpected result": "nieoczekiwany wynik", "expected": "zgodnie z oczekiwaniem",
    "expectation": "oczekiwanie", "undesired result": "niechciany skutek",
    "satisfactory outcome": "zadowalający wynik", "result": "rezultat", "reason": "powód",
    "desire": "pragnienie", "feeling": "uczucie", "regret": "żal", "advice": "rada",
    "criticism": "krytyka", "permissive": "pozwolenie", "confirming": "potwierdzenie",
    "high confidence": "duża pewność", "low confidence": "mała pewność", "speculative": "przypuszczenie",
    "hearsay": "zasłyszane", "visual cue": "na podstawie wyglądu", "introspective": "refleksyjnie",
    "introspection": "refleksyjnie", "concrete": "konkretnie", "unmeasurable": "niemierzalne",
    "negative trend": "zmiana na gorsze", "trend": "tendencja", "sequence": "kolejność",
    "during": "w trakcie", "throughout": "przez cały czas", "precise time frame": "dokładny czas",
    "imprecise time frame": "przybliżony czas", "precise space": "dokładne miejsce",
    "previously mentioned": "wspomniane wcześniej", "third-person": "trzecia osoba",
    "direct": "bezpośrednio", "indirect": "pośrednio", "near the speaker": "blisko mówiącego",
    "near speaker": "blisko mówiącego", "place near speaker": "miejsce blisko mówiącego",
    "near the listener": "blisko słuchacza", "away from both parties": "daleko od obu rozmówców",
}


# Etykiety Bunpro, które nic nie podpowiadają ("Wskazówka: partykuła") - pomijamy.
HINTLESS_TENSES = {"particle"}


def tense_pl(tense: str) -> str:
    parts = [p.strip().strip("[]").strip() for p in tense.split(",")]
    return ", ".join(TENSE_LABELS.get(p.lower(), p) for p in parts if p and p.lower() not in HINTLESS_TENSES)


@dataclass(frozen=True)
class ClozeToken:
    text: str = ""
    reading: str = ""  # czytanie bloku kanji (pod kliknięciem)
    known: bool | None = None
    blank: bool = False


@dataclass
class Question:
    kind: str  # "cloze" | "meaning"
    point: GrammarPoint
    example: GrammarExample | None
    tokens: list[ClozeToken] = field(default_factory=list)
    answers: list[str] = field(default_factory=list)

    @property
    def tense(self) -> str:
        return tense_pl(self.example.tense) if self.example else ""


def cloze_for(example: GrammarExample, point: GrammarPoint) -> tuple[str, list[str]] | None:
    """(zdanie z luką, poprawne odpowiedzi) albo None, gdy się nie da."""
    if example.cloze and example.answers:
        return example.cloze, example.answers
    for candidate in point.pattern_variants:
        if candidate in example.jp:
            return example.jp.replace(candidate, CLOZE_BLANK, 1), [candidate]
    return None


def _readable(example: GrammarExample, wk: WaniKaniProgress) -> bool:
    return all(wk.is_known(ch) for ch in kanji_in(example.jp))


def build_question(point: GrammarPoint, wk: WaniKaniProgress, rng: random.Random | None = None) -> Question:
    rng = rng or random.Random()
    candidates = [(ex, c) for ex in point.examples if (c := cloze_for(ex, point))]
    if candidates:
        readable = [pair for pair in candidates if _readable(pair[0], wk)] if wk.loaded else []
        example, (cloze, answers) = rng.choice(readable or candidates)
        return Question("cloze", point, example, cloze_tokens(example, cloze, wk), answers)

    example = point.examples[0] if point.examples else None
    tokens = sentence_tokens(example, wk) if example else []
    return Question("meaning", point, example, tokens)


def sentence_tokens(example: GrammarExample, wk: WaniKaniProgress) -> list[ClozeToken]:
    segments = wk.annotate(example.jp, example.kana)
    if not segments:
        return [ClozeToken(example.jp)]
    return [ClozeToken(s.text, s.reading, s.known) for s in segments]


def cloze_tokens(example: GrammarExample, cloze: str, wk: WaniKaniProgress) -> list[ClozeToken]:
    """Zdanie z luką jako tokeny: bloki kanji z czytaniem (pod kliknięciem) + luka.

    Czytania bierzemy z pełnego zdania; bloki nachodzące na lukę tracą czytanie.
    """
    start = cloze.find(CLOZE_BLANK)
    before, after = cloze[:start], cloze[start + len(CLOZE_BLANK):]
    jp = example.jp
    plain = [ClozeToken(before), ClozeToken(blank=True), ClozeToken(after)]
    if not (jp.startswith(before) and jp.endswith(after) and len(jp) >= len(before) + len(after)):
        return plain
    segments = wk.annotate(jp, example.kana)
    if not segments or "".join(s.text for s in segments) != jp:  # np. spacje w zdaniu
        return plain

    blank_from, blank_to = len(before), len(jp) - len(after)
    tokens: list[ClozeToken] = []
    blank_done = False
    pos = 0
    for seg in segments:
        seg_from, seg_to = pos, pos + len(seg.text)
        pos = seg_to
        if seg_to <= blank_from or seg_from >= blank_to:
            tokens.append(ClozeToken(seg.text, seg.reading, seg.known))
            continue
        if seg_from < blank_from:
            tokens.append(ClozeToken(jp[seg_from:blank_from]))
        if not blank_done:
            tokens.append(ClozeToken(blank=True))
            blank_done = True
        if seg_to > blank_to:
            tokens.append(ClozeToken(jp[blank_to:seg_to]))
    if not blank_done:  # luka pusta (np. na końcu) - wstawiamy ją na swoim miejscu
        return plain
    return tokens


def grammar_span(example: GrammarExample, point: GrammarPoint) -> tuple[int, int] | None:
    """Gdzie w zdaniu stoi punkt gramatyki (od, do) - to samo miejsce co luka w powtórkach."""
    found = cloze_for(example, point)
    if not found or CLOZE_BLANK not in found[0]:
        return None
    before, after = found[0].split(CLOZE_BLANK, 1)
    jp = example.jp
    if not (jp.startswith(before) and jp.endswith(after)) or len(jp) <= len(before) + len(after):
        return None
    return len(before), len(jp) - len(after)


def mark_grammar(jp: str, segments: list[AnnotatedSegment] | None,
                 span: tuple[int, int] | None) -> list[AnnotatedSegment] | None:
    """Segmenty zdania z zaznaczonym punktem gramatyki (grammar=True). Blok kanji częściowo
    w środku zaznaczamy w całości - czytanie zostaje przy całym bloku."""
    if span is None:
        return segments
    if not segments or "".join(s.text for s in segments) != jp:
        segments = [AnnotatedSegment(jp)]
    out: list[AnnotatedSegment] = []
    pos = 0
    for seg in segments:
        start, end = pos, pos + len(seg.text)
        pos = end
        lo, hi = max(start, span[0]), min(end, span[1])
        if lo >= hi:
            out.append(seg)
        elif seg.reading:
            out.append(replace(seg, grammar=True))
        else:
            out.extend(AnnotatedSegment(jp[a:b], grammar=g)
                       for a, b, g in ((start, lo, False), (lo, hi, True), (hi, end, False)) if a < b)
    return out


def other_forms_hints(question: Question) -> dict[str, str]:
    """Inne formy tego samego punktu ("です / だ": です, gdy w zdaniu jest だ) -> podpowiedź
    "Prawie" zamiast błędu: to też ten punkt, tylko zdanie wymaga innej formy."""
    if question.kind != "cloze":
        return {}
    given = {normalize_answer(a) for a in question.answers}
    hint = f" Tutaj potrzebna jest forma: {question.tense}." if question.tense else ""
    return {
        form: f"„{form}” to też forma tego punktu, ale w tym zdaniu pasuje inna"
              f" - spójrz na tłumaczenie.{hint}"
        for form in question.point.pattern_variants
        if normalize_answer(form) not in given and normalize_answer(form)
    }


def kanji_answer(question: Question, wk: WaniKaniProgress) -> tuple[str, bool]:
    """(zapis odpowiedzi ze znakami, czy znasz wszystkie jego kanji z WaniKani).

    Gdy znasz - poprawna odpowiedź wpisana kaną zamienia się na zapis ze znakami;
    gdy nie - zapis ze znakami pojawia się tylko jako podpowiedź.
    """
    written = next((a for a in question.answers if kanji_in(a)), "")
    known = bool(written) and wk.loaded and all(wk.is_known(ch) for ch in kanji_in(written))
    return written, known


# --- wyjaśnienie po odpowiedzi ---

_ANSWER_NOISE_RE = re.compile(r"[\s。、．，！？!?.,~〜～「」]")
_EXPLANATION_LEAD_MAX = 260


def normalize_answer(text: str) -> str:
    """Jak normalize() w review_session.html: szerokość znaków, interpunkcja, katakana = hiragana."""
    text = _ANSWER_NOISE_RE.sub("", unicodedata.normalize("NFKC", text or ""))
    return "".join(chr(ord(ch) - 0x60) if "ァ" <= ch <= "ヶ" else ch for ch in text)


@dataclass
class AnswerExplanation:
    wrong: list[str] = field(default_factory=list)  # dlaczego Twoja odpowiedź nie pasuje
    right: list[str] = field(default_factory=list)  # dlaczego poprawna jest ta


def explain_answer(
    point: GrammarPoint,
    example: GrammarExample | None,
    answer: str,
    answers: list[str],
    *,
    other: GrammarPoint | None = None,
    difference: str = "",
    near_miss_hint: str = "",
    explanation: str = "",
) -> AnswerExplanation:
    """Dlaczego `answer` jest zła, a `answers[0]` dobra - z tego, co wiemy o punkcie.

    `other` - inny punkt gramatyki, którego wzorcem jest Twoja odpowiedź (z wyszukiwarki),
    `difference` - opis różnicy między nimi (Podobne punkty z Bunpro), `near_miss_hint` -
    podpowiedź Bunpro dla tej konkretnej odpowiedzi, `explanation` - objaśnienie punktu po polsku.
    """
    out = AnswerExplanation()
    correct = answers[0] if answers else point.label
    hint = tense_pl(example.tense) if example else ""
    given = normalize_answer(answer)
    if given:
        same_point = given in {normalize_answer(v) for v in point.pattern_variants}
        if near_miss_hint:
            out.wrong.append(near_miss_hint)
        if other is not None and other is not point:
            out.wrong.append(end_sentence(f"„{answer}” to inny punkt gramatyki: {other.label} – {other.short_meaning}"))
            if difference:
                out.wrong.append(end_sentence(f"Różnica: {difference}"))
        elif same_point or any(given[:1] == normalize_answer(a)[:1] and given != normalize_answer(a) for a in answers):
            form = f" Tutaj potrzebna jest forma: {hint}." if hint else ""
            out.wrong.append(f"„{answer}” to ta sama gramatyka, ale w innej formie niż wymaga to zdanie.{form}")
        elif not near_miss_hint:
            out.wrong.append(f"„{answer}” nie pasuje do konstrukcji tego punktu ani do sensu zdania.")
    name = point.label if normalize_answer(correct) == normalize_answer(point.label) else f"{correct} – {point.label}"
    out.right.append(end_sentence(f"{name}: {point.short_meaning}"))
    structure = _structure_line(point)
    if structure:
        out.right.append(end_sentence(f"Budowa: {structure}"))
    if hint:
        out.right.append(f"W tym zdaniu: {hint}.")
    lead = _lead(explanation)
    if lead:
        out.right.append(lead)
    return out


def _structure_line(point: GrammarPoint) -> str:
    """Pierwsza linijka konstrukcji, która coś buduje (bez nagłówków "Potocznie:")."""
    for line in polish_structure(point.structure).split("\n"):
        line = line.strip()
        if line and not line.endswith(":"):
            return line
    return ""


def _lead(explanation: str) -> str:
    """Pierwsze zdania objaśnienia - do ok. _EXPLANATION_LEAD_MAX znaków, całymi zdaniami."""
    first = (explanation or "").strip().split("\n\n")[0].strip()
    if len(first) <= _EXPLANATION_LEAD_MAX:
        return first
    cut = first[:_EXPLANATION_LEAD_MAX]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return cut[: end + 1] if end > 0 else cut.rsplit(" ", 1)[0] + "…"
