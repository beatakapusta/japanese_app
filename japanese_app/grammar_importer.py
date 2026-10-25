"""Importer punktów gramatycznych z Bunpro z tłumaczeniem na polski przez DeepL.

Bunpro to aplikacja Next.js - każda strona osadza swoje dane jako JSON
w ``<script id="__NEXT_DATA__">``. Czytamy ten JSON zamiast parsować HTML:

- listing ``https://bunpro.jp/grammar_points`` -> ``pageProps.grammarPoints``
  (~950 punktów: tytuł, poziom JLPT, znaczenie EN, lekcja, kolejność),
- detal ``https://bunpro.jp/grammar_points/{slug}`` -> ``pageProps.reviewable``
  (struktura, niuans) + ``pageProps.included.writeups`` (objaśnienie)
  + ``pageProps.included.studyQuestions`` (zdania przykładowe z furiganą).

Punkty zapisują się do data/grammar/imported/ (git je pomija). Przy imporcie
tłumaczymy tylko krótkie znaczenia; objaśnienia i zdania przykładowe tłumaczy
`translate_for_view` dopiero przy otwarciu punktu (wynik zostaje w cache DeepL),
żeby import całości nie zjadał miesięcznego limitu DeepL.

UWAGA na warunki Bunpro: pobieramy publicznie dostępne strony do użytku
WŁASNEGO (offline notatnik). Nie redystrybuuj wyników.
"""
from __future__ import annotations

import html as html_lib
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable
from urllib.parse import quote

import requests

from .config import JLPT_LEVELS
from .grammar import CLOZE_BLANK, IMPORTED_SUBDIR, GrammarPoint, polish_structure
from .throttle import Throttle
from .translator.deepl_client import DeepLClient, Glossary

log = logging.getLogger(__name__)


BUNPRO_LISTING_URL = "https://bunpro.jp/grammar_points"
BUNPRO_DETAIL_URL_TPL = "https://bunpro.jp/grammar_points/{slug}"

# Bunpro: "JLPT5".."JLPT1"; pomijamy "Non-JLPT" i "関西弁".
BUNPRO_LEVELS = {f"JLPT{n}": f"N{n}" for n in range(1, 6)}

MAX_EXAMPLES = 8
MAX_NEAR_MISSES = 6
MAX_EXPLANATION_CHARS = 3000

# Terminy, które DeepL tłumaczył niekonsekwentnie (topic raz "temat", raz "podmiot";
# particle -> "cząstka"). Glosariusz DeepL stosuje je zawsze, z odmianą.
GRAMMAR_GLOSSARY = Glossary.from_dict("grammar", {
    "topic": "temat",
    "topic marker": "wskaźnik tematu",
    "subject": "podmiot",
    "subject marker": "wskaźnik podmiotu",
    "direct object": "dopełnienie bliższe",
    "particle": "partykuła",
    "particles": "partykuły",
    "sentence-ending particle": "partykuła kończąca zdanie",
    "auxiliary verb": "czasownik posiłkowy",
    "conjugation": "odmiana",
    "casual form": "forma potoczna",
    "polite form": "forma grzeczna",
    "dictionary form": "forma słownikowa",
    "negative form": "forma przecząca",
    "past form": "forma przeszła",
    "te-form": "forma て",
    "て-form": "forma て",
    "volitional form": "forma wolicjonalna",
    "potential form": "forma potencjalna",
    "causative form": "forma kauzatywna",
    "passive form": "strona bierna",
    "imperative form": "tryb rozkazujący",
    "conditional form": "forma warunkowa",
    "stem": "rdzeń",
    "い-Adjective": "przymiotnik い",
    "な-Adjective": "przymiotnik な",
    "る-Verb": "czasownik る",
    "う-Verb": "czasownik う",
    "counter": "klasyfikator",
    "nuance": "niuans",
    "predicate": "orzeczenie",
    "nominalizer": "nominalizator",
})

GRAMMAR_TRANSLATION_CONTEXT = (
    "You translate short English glosses of Japanese grammar (JLPT) to Polish for a textbook. "
    "The Japanese in the title is the pattern itself — never translate Japanese. "
    "Rules for the English gloss line: "
    "verb gloss (annoy, run, be) → Polish infinitive (irytować, biegać, być), NOT noun irytacja. "
    "adjective gloss (annoying, big) → Polish adjective m.sg. dictionary form (irytujący, duży). "
    "noun gloss → Polish noun. "
    "Write natural, everyday Polish a learner understands, not linguistic jargon: "
    "'Question marking particle' → 'pytanie (jak „czy”)', 'Isn't it?' → 'prawda?'. "
    "Separate senses with commas, all in lowercase (except names). "
    "Use natural Polish with diacritics (ą ę ł ó ś ć ń ż ź). "
    "One concise phrase; no English in output."
)

EXPLANATION_CONTEXT = (
    "Translate a Japanese grammar explanation (English) to Polish for learners. "
    "Keep all Japanese characters and readings unchanged. "
    "Use natural Polish with diacritics (ą ę ł ó ś ć ń ż ź). "
    "Match parts of speech when glossing: English verbs → Polish infinitives; "
    "English adjectives → Polish adjectives; do not swap verbs for nouns."
)

EXAMPLE_CONTEXT = (
    "English translations of Japanese example sentences from a grammar textbook. "
    "Translate each to natural, short Polish with diacritics (ą ę ł ó ś ć ń ż ź). "
    "Keep any Japanese unchanged. Follow the meaning of the Japanese original "
    "(given below) when the English is ambiguous. "
    "A sentence starting with 'To ...' is a dictionary-form gloss: translate it as a Polish "
    "infinitive (To go to the station → Iść na stację), never with 'Aby'. "
    "Keep teaching notes in brackets, e.g. (as the topic of this sentence) → "
    "(jako temat tego zdania); do not add words that are not in the sentence."
)

STRUCTURE_CONTEXT = (
    "Lines from the structure table of a Japanese grammar point (how to build the pattern). "
    "Translate the English to concise Polish with diacritics. Keep Japanese, brackets ［］, "
    "markers like (1) (*) and the + signs unchanged."
)

# Słowa, po których poznajemy, że linijka struktury jest (jeszcze) po angielsku.
_ENGLISH_LINE_RE = re.compile(
    r"\b(the|and|of|is|are|has|have|be|with|for|can|used|only|same|more|less|common|"
    r"pattern|patterns|expression|related|which|where|when|not|or|it|this|that|by|as|than|"
    r"sooner|later|better|worse|could|you|very|toward|regard|contrast|reason|some|every|"
    r"each|per|going|back|forth|rising|falling|whether|even|if|no|matter|however|polite|casual|"
    r"like|limited|place|near|speaker|listener|form|note|mentioned|intend|intention|giver|"
    r"recipient|object|column|chart|ends|omitted|language|consider|grammatical|levels|"
    r"help|want|extremely|taking|look|turns|struggling|between)\b",
    re.I,
)
_LATIN_WORD_RE = re.compile(r"[A-Za-z']{3,}")


# Słowa takie same po polsku i angielsku - nie są "resztkami" angielskiego.
_SAME_IN_POLISH = {"problem", "model", "trend", "test", "ichidan", "godan", "kanji", "kana"}


# Porządki w krótkich znaczeniach z DeepL ("Prawda?, Prawdopodobnie, Czyż nie?"):
# zamiany słów (archaizm "czyż nie?", raz "cząstka", raz "partykuła") i małe litery.
_PARTICLE_FORMS = {"cząstka": "partykuła", "cząstki": "partykuły", "cząstkę": "partykułę",
                   "cząstką": "partykułą", "cząstek": "partykuł", "cząstkach": "partykułach",
                   "cząstkami": "partykułami", "cząstkom": "partykułom", "cząstce": "partykule"}
_MEANING_WORDS = (
    (re.compile(r"\bczyż nie\?", re.I), "prawda?"),
    (re.compile(r"\b(" + "|".join(_PARTICLE_FORMS) + r")\b", re.I),
     lambda m: _PARTICLE_FORMS[m.group(1).lower()]),
)
_KEEP_CAPITAL = ("Japon", "Polsk", "Polak", "Bunpro", "JLPT")
# jednoliterowe słowa ("I, następnie", "I... (spójnik)") - też małą literą
_SHORT_WORD_RE = re.compile(r"^[IZWAOU](?![A-Za-ząćęłńóśźżĄĆĘŁŃÓŚŹŻ])")
_OPENING_CAPITAL_RE = re.compile(r"\(([A-ZĄĆĘŁŃÓŚŹŻ])(?=[a-ząćęłńóśźż])")  # "(Łączenie" -> "(łączenie"


def _lower_first(text: str) -> str:
    """"Być" -> "być", "I" -> "i"; "JLPT", "N5" i nazwy własne bez zmian."""
    if _SHORT_WORD_RE.match(text):
        return text[0].lower() + text[1:]
    if len(text) > 1 and text[0].isupper() and text[1].islower() and not text.startswith(_KEEP_CAPITAL):
        return text[0].lower() + text[1:]
    return text


def _split_senses(text: str) -> list[str]:
    """Znaczenia rozdzielone przecinkami poza nawiasami ("tam (daleko, tam), to miejsce")."""
    parts, depth, current = [], 0, ""
    for ch in text:
        depth += ch in "(（「„"
        depth -= ch in ")）」”"
        if ch == "," and depth <= 0:
            parts.append(current)
            current = ""
        else:
            current += ch
    parts.append(current)
    return [p.strip() for p in parts if p.strip()]


def tidy_meaning(text: str) -> str:
    """Krótkie znaczenie punktu jak w podręczniku: "Prawda?, Prawdopodobnie, Czyż nie?" ->
    "prawda?, prawdopodobnie"; "Nie jest, Nie jest" -> "nie jest"; "Cząstka" -> "partykuła".

    Powtórzone znaczenie zostaje raz - w wersji z dopiskiem w nawiasie, jeśli taki był.
    """
    text = re.sub(r"\s+", " ", text or "").strip().rstrip(".")
    for pattern, repl in _MEANING_WORDS:
        text = pattern.sub(repl, text)
    senses: list[str] = []
    cores: list[str] = []
    for sense in _split_senses(text):
        sense = _OPENING_CAPITAL_RE.sub(lambda m: "(" + m.group(1).lower(), _lower_first(sense))
        core = re.sub(r"\s*\(.*\)$", "", sense).lower()
        if core in cores:
            i = cores.index(core)
            if "(" in sense and "(" not in senses[i]:
                senses[i] = sense
            continue
        senses.append(sense)
        cores.append(core)
    return ", ".join(senses)


def english_leftovers(source_en: str, translated: str) -> list[str]:
    """Angielskie słowa ze źródła, które DeepL zostawił bez tłumaczenia ("Will/Does/Do (nie)")."""
    source = {w.lower() for w in _LATIN_WORD_RE.findall(source_en)} - _SAME_IN_POLISH
    return [w for w in _LATIN_WORD_RE.findall(translated) if w.lower() in source]


def english_lines(text: str) -> list[str]:
    """Linijki struktury, w których zostało coś po angielsku."""
    return [line for line in text.splitlines() if _ENGLISH_LINE_RE.search(line)]

SPEAKER_HINTS = {
    "female": "When the speaker talks about themselves (I, me), use feminine Polish forms "
              "(np. byłam, zrobiłam, chciałabym, jestem studentką).",
    "male": "When the speaker talks about themselves (I, me), use masculine Polish forms "
            "(np. byłem, zrobiłem, chciałbym, jestem studentem).",
}

_NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', re.S
)
# Furigana Bunpro: 寺（てら） - czytanie w nawiasie po bloku kanji.
_FURIGANA_RE = re.compile(r"([㐀-鿿々〆ヶ]+)（([぀-ヿー]+)）")


class BunproFormatError(RuntimeError):
    """Strona Bunpro nie ma oczekiwanych danych - prawdopodobnie zmienili format."""


@dataclass
class BunproPoint:
    """Jeden punkt gramatyczny Bunpro."""

    slug: str
    level: str  # N5..N1
    lesson: str
    japanese: str
    english_meaning: str
    order: int = 0
    full_url: str = ""
    structure: str = ""
    explanation_en: str = ""
    examples: list[dict] = field(default_factory=list)  # {"jp","kana","en","pl"}
    polish_meaning: str = ""

    def to_grammar_entry(self) -> dict:
        """Konwertuje do formatu data/grammar/imported/*.json."""
        return {
            "id": self.slug,
            "title": self._build_title(),
            "pattern": self.japanese,
            "structure": self.structure,
            "meaning": self.polish_meaning or self.english_meaning,
            "meaning_en": self.english_meaning,
            "explanation": "",  # polskie objaśnienie powstaje przy otwarciu punktu
            "explanation_en": self.explanation_en,
            "examples": self.examples,
            "bunpro_url": self.full_url or BUNPRO_DETAIL_URL_TPL.format(slug=quote(self.slug)),
            "lesson": self.lesson,
            "order": self.order,
            "source": "bunpro",
        }

    def _build_title(self) -> str:
        meaning = self.polish_meaning or self.english_meaning
        if not meaning or meaning == self.japanese:
            return self.japanese
        meaning = meaning.strip().rstrip(".")
        if len(meaning) > 50:
            meaning = meaning[:50].rstrip() + "…"
        return f"{self.japanese} ({meaning})"


def _page_props(page_html: str) -> dict:
    m = _NEXT_DATA_RE.search(page_html)
    if not m:
        raise BunproFormatError("Bunpro: brak danych __NEXT_DATA__ - strona zmieniła format")
    return json.loads(m.group(1)).get("props", {}).get("pageProps", {})


def _html_to_text(fragment: str) -> str:
    """HTML z Bunpro -> zwykły tekst; akapity oddzielone pustym wierszem."""
    text = re.sub(r"(?i)<br\s*/?>", "\n", fragment or "")
    text = re.sub(r"(?i)</(p|li|h[1-6]|section)>", "\n\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html_lib.unescape(text).replace("\r", "")
    text = re.sub(r"[ \t]+", " ", text)
    lines = [ln.strip() for ln in text.split("\n")]
    text = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _split_furigana(text: str) -> tuple[str, str]:
    """'お寺（てら）だ。' -> ('お寺だ。', 'おてらだ。')."""
    return _FURIGANA_RE.sub(r"\1", text), _FURIGANA_RE.sub(r"\2", text)


def _cloze_fields(question: dict, content: str) -> dict:
    """Dane do powtórek ze zdania ćwiczeniowego Bunpro (zdanie z luką + odpowiedzi)."""
    cloze, _ = _split_furigana(_html_to_text(content))
    answers = []
    for raw in (question.get("kanji_answer"), question.get("answer")):
        text, kana = _split_furigana(_html_to_text(raw or ""))
        answers.extend(a for a in (text, kana) if a and a not in answers)
    prompt, prompt_kana = _split_furigana(_html_to_text(question.get("word_prompt") or ""))
    near_misses = {
        _split_furigana(_html_to_text(alt))[0]: (hints or {}).get("en", "")
        for alt, hints in list((question.get("alternate_answers") or {}).items())[:MAX_NEAR_MISSES]
    }
    return {
        "cloze": cloze.replace("____", CLOZE_BLANK),
        "answers": answers,
        "prompt": prompt,
        "prompt_kana": prompt_kana if prompt_kana != prompt else "",
        "tense": (question.get("tense") or "").strip(),
        "near_misses": near_misses,
    }


def _parse_listing(props: dict) -> list[BunproPoint]:
    lessons = {lesson["id"]: lesson.get("description", "") for lesson in props.get("lessons", [])}
    out: list[BunproPoint] = []
    for gp in props.get("grammarPoints", []):
        level = BUNPRO_LEVELS.get(gp.get("level", ""))
        slug = gp.get("slug")
        if not level or not slug:
            continue
        lesson_id = gp.get("lesson_id")
        lesson = f"Lekcja {lesson_id}: {lessons.get(lesson_id, '')}".rstrip(": ") if lesson_id else ""
        out.append(
            BunproPoint(
                slug=slug,
                level=level,
                lesson=lesson,
                japanese=(gp.get("title") or slug).strip(),
                english_meaning=(gp.get("meaning") or "").strip(),
                order=int(gp.get("grammar_order") or 0),
                full_url=BUNPRO_DETAIL_URL_TPL.format(slug=quote(slug)),
            )
        )
    return out


def _parse_detail(props: dict) -> tuple[str, str, list[dict]]:
    """Zwraca (struktura, objaśnienie EN, przykłady)."""
    reviewable = props.get("reviewable") or {}
    included = props.get("included") or {}

    casual = _html_to_text(reviewable.get("casual_structure", ""))
    polite = _html_to_text(reviewable.get("polite_structure", ""))
    if casual and polite:
        structure = f"Potocznie:\n{casual}\n\nGrzecznie:\n{polite}"
    else:
        structure = casual or polite
    structure = polish_structure(structure)

    paragraphs: list[str] = []
    nuance = _html_to_text(reviewable.get("nuance_translation", ""))
    if nuance:
        paragraphs.append(nuance)
    for writeup in included.get("writeups", []):
        body = _html_to_text(writeup.get("body", ""))
        if body:
            paragraphs.append(body)
    explanation = "\n\n".join(paragraphs)
    if len(explanation) > MAX_EXPLANATION_CHARS:
        explanation = explanation[:MAX_EXPLANATION_CHARS].rsplit("\n\n", 1)[0]

    examples: list[dict] = []
    # Najpierw zdania ćwiczeniowe punktu, potem te z objaśnienia.
    questions = sorted(
        included.get("studyQuestions", []),
        key=lambda q: q.get("sentenceable_type") != "GrammarPoint",
    )
    for q in questions:
        en = _html_to_text(q.get("translation", ""))
        content = q.get("content", "")
        if not en or not content:
            continue
        answer = q.get("kanji_answer") or q.get("answer") or ""
        sentence = _html_to_text(content.replace("____", answer))
        jp, kana = _split_furigana(sentence)
        example = {"jp": jp, "kana": kana if kana != jp else "", "en": en}
        if q.get("question_type") == "cloze" and answer and "____" in content:
            example.update(_cloze_fields(q, content))
        examples.append(example)
        if len(examples) >= MAX_EXAMPLES:
            break

    return structure, explanation, examples


class BunproImporter:
    def __init__(
        self,
        deepl: DeepLClient | None,
        session: requests.Session | None = None,
        listing_url: str = BUNPRO_LISTING_URL,
        request_delay_s: float = 1.0,
        user_agent: str = "japanese_app/1.0 (personal study, contact: local)",
    ):
        self.deepl = deepl
        self._listing_url = listing_url
        self._throttle = Throttle(request_delay_s)
        self._session = session or requests.Session()
        self._session.headers.setdefault("User-Agent", user_agent)

    def _get_props(self, url: str) -> dict:
        self._throttle.wait()
        resp = self._session.get(url, timeout=60)
        resp.raise_for_status()
        return _page_props(resp.text)

    def _require_deepl(self) -> DeepLClient:
        if self.deepl is None:
            raise RuntimeError("Brak DEEPL_API_KEY w .env - włącz 'bez tłumaczenia'.")
        return self.deepl

    def fetch_listing(self) -> list[BunproPoint]:
        """Pobiera listę punktów N5..N1 z Bunpro."""
        log.info("Bunpro: pobieram listę z %s", self._listing_url)
        points = _parse_listing(self._get_props(self._listing_url))
        if not points:
            raise BunproFormatError("Bunpro: lista punktów jest pusta - strona zmieniła format")
        log.info("Bunpro: znaleziono %d punktów", len(points))
        return points

    def fetch_detail(self, point: BunproPoint) -> None:
        """Dociąga strukturę, objaśnienie i zdania przykładowe danego punktu."""
        url = point.full_url or BUNPRO_DETAIL_URL_TPL.format(slug=quote(point.slug))
        log.debug("Bunpro: pobieram szczegóły %s", point.japanese)
        try:
            props = self._get_props(url)
        except (requests.RequestException, BunproFormatError) as exc:
            log.warning("Bunpro: nie udało się pobrać %s -> %s", url, exc)
            return
        point.structure, point.explanation_en, point.examples = _parse_detail(props)

    def translate_meanings(self, points: list[BunproPoint]) -> list[BunproPoint]:
        """Tłumaczy krótkie znaczenie każdego punktu na polski (DeepL z kontekstem).

        Krótkie hasła typu "Will/Does/Do (not)" DeepL potrafi zostawić po angielsku -
        wtedy próbujemy drugi raz z objaśnieniem i przykładem w kontekście. Zwraca
        punkty, w których angielski i tak został (do ręcznej poprawki).
        """
        deepl = self._require_deepl()
        todo = [p for p in points if p.english_meaning and not p.polish_meaning]
        log.info("DeepL: tłumaczę %d krótkich opisów gramatyki", len(todo))
        leftovers: list[BunproPoint] = []
        for p in todo:
            ctx = (
                f"{GRAMMAR_TRANSLATION_CONTEXT} "
                f"Grammar pattern (Japanese, do not translate): «{p.japanese}». "
                f"JLPT level: {p.level}."
            )
            polish = deepl.translate_one(
                p.english_meaning, source_lang="EN", context=ctx, glossary=GRAMMAR_GLOSSARY
            ).strip()
            missed = english_leftovers(p.english_meaning, polish)
            if missed:
                polish = deepl.translate_one(
                    p.english_meaning, source_lang="EN", glossary=GRAMMAR_GLOSSARY,
                    context=f"{ctx} {_meaning_hints(p, missed)}",
                ).strip()
                if english_leftovers(p.english_meaning, polish):
                    leftovers.append(p)
            p.polish_meaning = tidy_meaning(polish)
        if leftovers:
            log.warning(
                "DeepL zostawił angielski w %d znaczeniach - popraw je ręcznie w data/grammar/imported: %s",
                len(leftovers), ", ".join(p.japanese for p in leftovers),
            )
        return leftovers

    def translate_structures(self, points: list[BunproPoint]) -> None:
        """Tłumaczy angielskie linijki struktur (przypisy, nagłówki spoza słownika)."""
        deepl = self._require_deepl()
        for p in points:
            lines = list(dict.fromkeys(english_lines(p.structure)))
            if not lines:
                continue
            polish = deepl.translate_many(
                lines, source_lang="EN", context=STRUCTURE_CONTEXT, glossary=GRAMMAR_GLOSSARY
            )
            mapping = dict(zip(lines, (t.strip() for t in polish)))
            p.structure = "\n".join(mapping.get(line, line) for line in p.structure.splitlines())


def translate_for_view(
    point: GrammarPoint,
    deepl: DeepLClient,
    speaker_gender: str = "female",
    cached_only: bool = False,
) -> tuple[str, list[str]]:
    """Polskie objaśnienie i tłumaczenia zdań punktu do wyświetlenia.

    Tłumaczy tylko brakujące teksty (jedno zapytanie na objaśnienie, jedno na
    wszystkie zdania); wynik zostaje w cache DeepL, więc kolejne otwarcie jest
    natychmiastowe. Zwraca (objaśnienie, [tłumaczenie zdania i]). `cached_only` - tylko
    z cache DeepL (NotCached, gdy czegoś brakuje).
    """
    explanation = point.explanation
    if not explanation and point.explanation_en:
        explanation = deepl.translate_one(
            point.explanation_en, source_lang="EN", context=EXPLANATION_CONTEXT,
            glossary=GRAMMAR_GLOSSARY, cached_only=cached_only,
        ).strip()

    translations = [ex.pl for ex in point.examples]
    missing = [i for i, ex in enumerate(point.examples) if not ex.pl and ex.en]
    if missing:
        # Japońskie oryginały w kontekście (DeepL za nie nie liczy) - rozstrzygają
        # dwuznaczności angielskiego (座る on/at the desk -> "na biurku").
        originals = " ".join(
            f"{n}. {point.examples[i].jp.split(chr(10))[0]}" for n, i in enumerate(missing, 1)
        )
        context = (
            f"{EXAMPLE_CONTEXT} {SPEAKER_HINTS.get(speaker_gender, SPEAKER_HINTS['female'])} "
            f"Grammar point: {point.display_pattern}. Japanese originals, in order: {originals}"
        )
        polish = deepl.translate_many(
            [point.examples[i].en for i in missing], source_lang="EN", context=context,
            glossary=GRAMMAR_GLOSSARY, cached_only=cached_only,
        )
        for i, text in zip(missing, polish):
            translations[i] = text.strip()
    return explanation, translations


def collect_points(
    importer: BunproImporter,
    levels: Iterable[str],
    *,
    limit: int = 0,
    details: bool = False,
    translate: bool = True,
) -> list[BunproPoint]:
    """Cały przebieg importu bez zapisu: lista -> filtr -> limit -> znaczenia PL -> detale."""
    levels = list(levels)
    points = [p for p in importer.fetch_listing() if p.level in levels]
    log.info("Po filtrze poziomów (%s): %d", ",".join(levels), len(points))

    if limit:
        by_level: dict[str, list[BunproPoint]] = {}
        for p in points:
            by_level.setdefault(p.level, []).append(p)
        points = [p for lvl in levels for p in by_level.get(lvl, [])[:limit]]
        log.info("Po limicie %d/poziom: %d", limit, len(points))

    if details:
        log.info("Pobieram szczegóły dla %d punktów (~1s/req)...", len(points))
        for idx, p in enumerate(points, 1):
            importer.fetch_detail(p)
            if idx % 25 == 0:
                log.info("  szczegóły: %d/%d", idx, len(points))

    # Po szczegółach - ponowna próba tłumaczenia znaczenia korzysta z objaśnienia i przykładów.
    if translate and points:
        importer.translate_meanings(points)
        if details:
            importer.translate_structures(points)

    return points


def _meaning_hints(point: BunproPoint, missed: list[str]) -> str:
    """Dodatkowy kontekst do ponownego tłumaczenia znaczenia: objaśnienie i przykład."""
    parts = [f"Translate every English word, including: {', '.join(dict.fromkeys(missed))}."]
    if point.explanation_en:
        parts.append(f"What the pattern means: {point.explanation_en.split(chr(10))[0][:400]}")
    if point.examples:
        ex = point.examples[0]
        parts.append(f"Example: {ex.get('jp', '').split(chr(10))[0]} = {ex.get('en', '')}")
    return " ".join(parts)


def merge_into_grammar_files(
    points: Iterable[BunproPoint],
    grammar_dir: Path,
    overwrite: bool = False,
) -> dict[str, int]:
    """Zapisuje punkty do {grammar_dir}/imported/{level}.json. Mergeuje po `id`."""
    grammar_dir = grammar_dir / IMPORTED_SUBDIR
    grammar_dir.mkdir(parents=True, exist_ok=True)
    by_level: dict[str, list[BunproPoint]] = {lvl: [] for lvl in JLPT_LEVELS}
    for p in points:
        if p.level in by_level:
            by_level[p.level].append(p)

    stats = {"added": 0, "updated": 0, "kept": 0}

    for lvl, lvl_points in by_level.items():
        if not lvl_points:
            continue
        path = grammar_dir / f"{lvl.lower()}.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {"level": lvl, "points": []}

        existing_by_id: dict[str, dict] = {
            entry["id"]: entry for entry in data.get("points", []) if "id" in entry
        }

        for p in lvl_points:
            entry = p.to_grammar_entry()
            existing = existing_by_id.get(entry["id"])
            if existing is None:
                existing_by_id[entry["id"]] = entry
                stats["added"] += 1
            elif overwrite:
                existing.update(entry)
                stats["updated"] += 1
            else:
                stats["kept"] += 1

        data["level"] = lvl
        data["source"] = "Bunpro (import do użytku własnego - nie publikować)"
        data["points"] = sorted(
            existing_by_id.values(),
            key=lambda e: (e.get("order", 0), e.get("id", "")),
        )
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        log.info("Zapisano %d punktów do %s", len(data["points"]), path.name)

    return stats
