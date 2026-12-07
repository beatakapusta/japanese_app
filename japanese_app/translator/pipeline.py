"""Główna logika tłumaczenia: pobiera subjects, tłumaczy DeepL z kontekstem,
zapisuje study_materials z różnymi strategiami merge/replace."""
from __future__ import annotations

import html
import logging
import re
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal

from tqdm import tqdm

from ..furigana import has_japanese
from .cache import JsonCache, hash_key
from .deepl_client import DeepLClient, DeepLQuotaExceeded
from .wanikani import WaniKaniClient

log = logging.getLogger(__name__)

WANIKANI_NOTE_MAX = 500
# Dawne cięcie: 499 znaków + "…" (po porządkach w spacjach bywa kilka mniej).
CUT_NOTE_MIN_LEN = WANIKANI_NOTE_MAX - 20
WANIKANI_SYNONYM_MAX = 64
WANIKANI_SYNONYMS_MAX_COUNT = 8

# Tyle znaków DeepL tłumacz WaniKani zostawia na objaśnienia i zdania gramatyki - bez tego
# jeden duży przebieg potrafi zjeść cały miesięczny limit (mnemoniki to setki znaków na element).
DEEPL_RESERVE = 50_000

# Ile subjectów tłumaczymy naraz (DeepL; zapis do WaniKani i tak idzie po kolei).
# Więcej wątków = częstsze 429 "za dużo zapytań" na darmowym koncie DeepL.
TRANSLATE_WORKERS = 3
# Do tylu subjectów pobieramy study_materials z filtrem subject_ids (mniej stron).
MATERIALS_FILTER_MAX = 1000
MATERIALS_IDS_PER_REQUEST = 300

Mode = Literal["replace", "add", "update", "check"]
# "fix" - jak merge, ale bez angielskich resztek (TranslatedSubject.stale_synonyms).
SynonymStrategy = Literal["merge", "fix", "replace", "only_if_empty"]
NoteStrategy = Literal["replace", "only_if_empty", "append"]
Action = Literal["created", "updated", "skipped", "error", "dry_run"]

# Pseudo-tagi WaniKani - potrzebne DeepL-owi (tag_handling=xml), ale notatki
# w WaniKani to zwykły tekst, więc po tłumaczeniu je zdejmujemy.
_WK_MARKUP_RE = re.compile(r"</?(?:radical|kanji|vocabulary|meaning|reading|ja)>")


def _strip_wk_markup(text: str) -> str:
    return _WK_MARKUP_RE.sub("", text)


# Mnemoniki WaniKani mają też zwykły HTML (link do filmu, kursywa) - w notatce, która jest
# zwykłym tekstem, wyglądał jak '<a href="...">'. Zostaje sam tekst; tagi WaniKani zostają dla DeepL.
_HTML_LINK_RE = re.compile(r"<a\b[^>]*>(.*?)</a>", re.S | re.I)
_HTML_TAG_RE = re.compile(r"</?(?:em|strong|b|i|u|span|p|br)\b[^>]*>", re.I)


# Błędy w samym WaniKani: "<reading>car</kanji>" (化) - DeepL z tag_handling=xml odrzucał całość.
_MISMATCHED_TAG_RE = re.compile(r"<(radical|kanji|vocabulary|reading|ja)>([^<]*)</(?!\1>)\w+>")


def plain_mnemonic(text: str) -> str:
    """Mnemonika bez zwykłego HTML (linki, kursywa); tagi WaniKani (<kanji> itd.) zostają."""
    text = _HTML_TAG_RE.sub("", _HTML_LINK_RE.sub(r"\1", text))
    return _MISMATCHED_TAG_RE.sub(r"<\1>\2</\1>", text)


_SPACE_BEFORE_PUNCT_RE = re.compile(r"[ \t]+([,.!?;:)…”])")
_SPACE_AFTER_OPEN_RE = re.compile(r"([(„])[ \t]+")
_MISSING_SPACE_RE = re.compile(r"(?<=[^\W\d_])([,;])(?=[^\W\d_])")  # "sprawia,wszystkie"
# To samo słowo dwa razy pod rząd ("Rok rok koniec", "kanji kanji") - ślad tagów po DeepL.
# Zostają: "to to samo", wyrazy dźwiękonaśladowcze i potrójne ("haha haha haha"), "liczysz i liczysz".
_REPEAT_RE = re.compile(r"\b(\w+)\s+\1\b(?!\s+\1\b)", re.I)
_KEEP_REPEATED = {"to", "ha", "haha", "hi", "mm", "mniam", "vroom", "baa", "gyo", "kuchi", "walla", "tam",
                  "bum", "puk", "tik", "la"}
# "remis lub remis." (draw or tie) - tylko na końcu zdania: "dzień piąty lub piąty dzień" zostaje.
_OR_REPEAT_RE = re.compile(r"\b(\w+)\s+(?:lub|albo)\s+\1\b(?=\s*(?:[.,!?;:)”]|$))", re.I)


def _drop_repeat(match: re.Match) -> str:
    word = match.group(1)
    return match.group(0) if word.lower() in _KEEP_REPEATED else word


def tidy_note(text: str) -> str:
    """Porządki po DeepL: encje HTML, spacje przy interpunkcji i cudzysłowach, powtórzone słowa,
    puste linie. Tagi WaniKani zdejmuje _strip_wk_markup (przed tą funkcją)."""
    text = html.unescape(text)
    text = _SPACE_BEFORE_PUNCT_RE.sub(r"\1", text)
    text = _SPACE_AFTER_OPEN_RE.sub(r"\1", text)
    text = _MISSING_SPACE_RE.sub(r"\1 ", text)
    text = _REPEAT_RE.sub(_drop_repeat, text)
    text = _OR_REPEAT_RE.sub(r"\1", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = "\n".join(line.strip() for line in text.split("\n"))
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _last_sentence_end(head: str) -> int:
    """Indeks za ostatnim końcem zdania albo akapitu w `head` (-1 - nie ma)."""
    ends = [head.rfind(mark) for mark in (". ", "! ", "? ", ".\n", "!\n", "?\n")]
    cut = max(ends) + 1 if max(ends) >= 0 else -1
    return max(cut, head.rfind("\n"))


def fit_note(text: str, limit: int) -> str:
    """Notatka w limicie WaniKani: ucięta na końcu zdania (albo akapitu), a gdy się nie da - na
    słowie z "…". Wcześniej cięcie wypadało w środku słowa ("W tym przy")."""
    if len(text) <= limit:
        return text
    head = text[:limit]
    cut = _last_sentence_end(head)
    if text[limit:limit + 1] in (" ", "\n") and head.endswith((".", "!", "?")):
        cut = limit
    if cut >= limit // 2:
        return head[:cut].rstrip()
    words = head[: limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return words + "…"


def finish_cut_note(note: str) -> str:
    """Notatka ucięta dawniej w środku zdania (499 znaków + "…") - kończy się na ostatnim pełnym
    zdaniu, tak jak dziś fit_note. Bez DeepL: dalszy ciąg i tak by się nie zmieścił.
    Krótsze notatki z "…" na końcu ("dłoń… w pewnym sensie…") nie były ucięte - zostają."""
    if not note.endswith("…") or len(note) < CUT_NOTE_MIN_LEN:
        return note
    body = note[:-1].rstrip()
    cut = _last_sentence_end(body)
    return body[:cut].rstrip() if cut >= len(body) // 2 else note


# "radical" w mnemonikach WaniKani to składnik kanji - po polsku klucz. DeepL pisze "radykał"
# (też "radykal", "radikal", "rodnik"), a glosariusza WaniKani darmowe konto DeepL nie przyjmuje
# (ma jeden, na gramatykę). Oba słowa są męskie, więc przymiotniki dalej się zgadzają.
_RADICAL_RE = re.compile(
    r"\b([Rr])(?:ad[yi]ka[lł](owi|ami|ach|ów|om|em|e|u|a|y|i)?|odnik(owi|iem|ami|ach|ów|om|u|a|i)?)\b")
_KEY_FORMS = {"": "klucz", "u": "klucza", "a": "klucza", "owi": "kluczowi", "em": "kluczem", "iem": "kluczem",
              "y": "klucze", "ów": "kluczy", "om": "kluczom", "ami": "kluczami", "ach": "kluczach"}
_LOCATIVE_BEFORE_RE = re.compile(r"\b(?:w|we|na|o|po|przy)\s+(?:\w+\s+)?$", re.I)


def _key_form(match: re.Match) -> str:
    radykal_end, rodnik_end = match.group(2), match.group(3)
    if radykal_end is not None and radykal_end in ("e", "i"):
        # radykale: "w tym radykale" (miejscownik) albo "radykale i kanji" (mnoga); radykali - dopełniacz mn.
        locative = _LOCATIVE_BEFORE_RE.search(match.string[: match.start()])
        word = "kluczy" if radykal_end == "i" else ("kluczu" if locative else "klucze")
    elif rodnik_end is not None:
        word = {"u": "kluczu", "i": "klucze"}.get(rodnik_end) or _KEY_FORMS[rodnik_end]
    else:
        word = _KEY_FORMS[radykal_end or ""]
    return word.capitalize() if match.group(1) == "R" else word


def radicals_as_keys(text: str) -> str:
    """"radykał" w polskiej notatce -> "klucz" w tej samej formie ("w tym radykale" -> "w tym kluczu")."""
    return _RADICAL_RE.sub(_key_form, text)


# Czytelne opisy parts_of_speech dla DeepL kontekstu.
PART_OF_SPEECH_LABELS = {
    "noun": "noun (rzeczownik)",
    "verb": "verb (czasownik)",
    "godan_verb": "godan verb (czasownik godan, I koniugacja)",
    "ichidan_verb": "ichidan verb (czasownik ichidan, II koniugacja)",
    "transitive_verb": "transitive verb (czasownik przechodni)",
    "intransitive_verb": "intransitive verb (czasownik nieprzechodni)",
    "i_adjective": "i-adjective (przymiotnik na -i)",
    "na_adjective": "na-adjective (przymiotnik na -na)",
    "no_adjective": "no-adjective (przymiotnik łączony przez no)",
    "adverb": "adverb (przysłówek)",
    "particle": "particle (partykuła)",
    "expression": "expression / set phrase (wyrażenie)",
    "prefix": "prefix (przedrostek)",
    "suffix": "suffix (przyrostek)",
    "conjunction": "conjunction (spójnik)",
    "pronoun": "pronoun (zaimek)",
    "interjection": "interjection (wykrzyknienie)",
    "counter": "counter (klasyfikator licznikówy)",
    "numeral": "numeral (liczebnik)",
    "auxiliary_verb": "auxiliary verb (czasownik posiłkowy)",
}


@dataclass
class TranslatedSubject:
    subject_id: int
    object_type: str
    characters: str
    level: int
    meaning_synonyms: list[str]
    meaning_note: str
    reading_note: str
    parts_of_speech: list[str] = field(default_factory=list)
    original_meanings_en: list[str] = field(default_factory=list)
    # Angielskie glossy - jako synonimy to resztki, strategia "fix" je usuwa.
    stale_synonyms: list[str] = field(default_factory=list)

    @property
    def fingerprint(self) -> str:
        return hash_key(
            str(self.subject_id),
            "|".join(self.meaning_synonyms),
            self.meaning_note,
            self.reading_note,
        )


@dataclass
class SubjectResult:
    """Co stało się z jednym subjectem - do raportu i UI."""

    subject_id: int
    object_type: str
    characters: str
    level: int
    action: Action
    reason: str = ""
    diff: dict[str, Any] = field(default_factory=dict)
    # Co widać w WaniKani po operacji (do tabeli wyników w UI).
    synonyms: list[str] = field(default_factory=list)
    meaning_note: str = ""
    reading_note: str = ""


def _build_subject_context_prefix(
    object_type: str,
    characters: str,
    parts_of_speech: list[str],
    readings: list[str],
) -> str:
    """Wspólny opis lematu (bez konkretnego glossu) - do kontekstu DeepL."""
    parts: list[str] = []

    if object_type == "kanji":
        parts.append(
            f"WaniKani English gloss for Japanese kanji '{characters}' "
            "(single dictionary sense) will be translated to Polish."
        )
    elif object_type == "radical":
        parts.append(
            f"WaniKani English gloss for Japanese radical '{characters}' "
            "(mnemonic component) will be translated to Polish."
        )
    elif object_type == "vocabulary":
        parts.append(
            f"WaniKani English gloss for Japanese vocabulary '{characters}' "
            "will be translated to Polish."
        )
    elif object_type == "kana_vocabulary":
        parts.append(
            f"WaniKani English gloss for Japanese kana word '{characters}' "
            "will be translated to Polish."
        )
    else:
        parts.append("WaniKani English gloss for a Japanese study item → Polish.")

    if parts_of_speech:
        labels = [PART_OF_SPEECH_LABELS.get(p, p) for p in parts_of_speech]
        parts.append(f"WaniKani tags part of speech as: {', '.join(labels)}.")

    if readings:
        parts.append(f"Reading(s): {', '.join(readings[:3])}.")

    return " ".join(parts)


# Część mowy słówka po japońsku (tagi WaniKani) -> jaka ma być po polsku. Rzeczownik
# zostaje rzeczownikiem (運動 "exercise" -> "ćwiczenie", nie "ćwiczyć"), czasownik ->
# bezokolicznik. Tagi bywają zapisane "godan verb", "の adjective" albo "godan_verb".
_VERB_TAGS = {"godan verb", "ichidan verb", "transitive verb", "intransitive verb", "suru verb", "verb"}
_NOUN_TAGS = {"noun", "verbal noun", "proper noun", "no adjective"}
_ADJECTIVE_TAGS = {"i adjective", "na adjective", "adjective"}

POS_RULES = {
    "noun": ("The Japanese word is a NOUN, so the Polish translation must be a NOUN "
             "(e.g. 運動 'exercise' -> 'ćwiczenie', NOT 'ćwiczyć'; 入学 'school admission' -> "
             "'przyjęcie do szkoły', NOT 'wstępować do szkoły')."),
    "verb": ("The Japanese word is a VERB, so the Polish translation must be a VERB in the infinitive "
             "(e.g. 'to substitute for' -> 'zastąpić', 'to remember' -> 'przypomnieć sobie'), "
             "never a noun and never a phrase like 'Do ...', 'Jak ...' or 'Aby ...'."),
    "adjective": ("The Japanese word is an ADJECTIVE, so the Polish translation must be an ADJECTIVE "
                  "in masculine singular (e.g. 'round' -> 'okrągły', NOT 'zaokrąglenie')."),
    "adverb": "The Japanese word is an ADVERB, so the Polish translation must be an ADVERB.",
}
_INFINITIVE_RE = re.compile(r"(ać|eć|ić|yć|uć|ąć|[^oę]ść|źć|móc|biec|strzec|rzec|tłuc|wlec)$")
_ENGLISH_FUNCTION_WORDS = {"the", "with", "for", "and", "from", "into", "one", "something"}


def _lower_first(word: str) -> str:
    """"Pistolet" -> "pistolet"; skróty ("CEO") bez zmian."""
    return word[0].lower() + word[1:] if word[1:2].islower() else word


def _normalize_tag(tag: str) -> str:
    tag = tag.lower().replace("_", " ")
    for kana, latin in (("の", "no"), ("な", "na"), ("い", "i"), ("する", "suru")):
        tag = tag.replace(kana, latin)
    return tag


def polish_part_of_speech(object_type: str, parts_of_speech: list[str]) -> str | None:
    """Jaka część mowy po polsku: "noun" / "verb" / "adjective" / "adverb"; None - mieszana albo nie słówko."""
    if object_type not in ("vocabulary", "kana_vocabulary"):
        return None
    tags = {_normalize_tag(t) for t in parts_of_speech}
    verb, noun, adjective = tags & _VERB_TAGS, tags & _NOUN_TAGS, tags & _ADJECTIVE_TAGS
    if verb and not noun:
        return "verb"
    if adjective and not noun:
        return "adjective"
    if noun and not (verb or adjective):
        return "noun"
    if tags == {"adverb"}:
        return "adverb"
    return None


# rzeczowniki i liczebniki z końcówką jak bezokolicznik
_NOT_INFINITIVES = {"sześć", "treść", "cześć", "wieść", "płeć", "sieć", "nić", "maść", "rtęć", "teść", "śmieć"}


def _looks_infinitive(word: str) -> bool:
    word = word.strip(".,!?;:()„”\"'")
    return word not in _NOT_INFINITIVES and bool(_INFINITIVE_RE.search(word))


def part_of_speech_problem(polish: str, target: str | None, english: str) -> str:
    """Co jest nie tak z tłumaczeniem ("" - w porządku): angielski albo zła część mowy.

    Proste reguły na końcówki: bezokolicznik kończy się na -ć (nie -ość), "móc", "biec"...
    """
    words = polish.lower().replace(" się", "").split()
    english_words = {w for w in re.findall(r"[a-z]{3,}", english.lower())}
    if not words:
        return "puste tłumaczenie"
    # DeepL przepisał gloss (行: „go”). Zapożyczenia ("film") też tu trafią, ale nic nie
    # tracimy - WaniKani sam przyjmuje swoje angielskie znaczenie.
    if polish.lower() == english.lower():
        return "zostało angielskie słowo"
    # jedno wspólne słowo to zwykle zapożyczenie ("weekend", "były partner"); dwa angielskie
    # słowa albo angielskie "the", "with" ("Mountain Stream", "Część „With”") - resztki
    shared = set(re.findall(r"[a-z]{3,}", polish.lower())) & english_words
    if len(shared) >= 2 or shared & _ENGLISH_FUNCTION_WORDS:
        return "zostało angielskie słowo"
    if target == "verb":
        first = words[1] if words[0] == "nie" and len(words) > 1 else words[0]
        if not _looks_infinitive(first):
            return "to nie jest bezokolicznik"
    elif target in ("noun", "adjective") and any(_looks_infinitive(w) for w in words[:2]):
        return "to czasownik zamiast " + ("rzeczownika" if target == "noun" else "przymiotnika")
    return ""


def _build_single_meaning_context(
    object_type: str,
    characters: str,
    parts_of_speech: list[str],
    readings: list[str],
    all_meanings_en: list[str],
    this_gloss_en: str,
) -> str:
    """Kontekst dla JEDNEGO angielskiego glossu - wymusza zgodność części mowy po polsku
    (z japońskim słówkiem, nie tylko z formą angielskiego glossu)."""
    base = _build_subject_context_prefix(
        object_type, characters, parts_of_speech, readings
    )
    siblings = [m for m in all_meanings_en if m and m != this_gloss_en][:7]
    sib = f" Other English senses for the same item: {', '.join(siblings)}." if siblings else ""
    target = polish_part_of_speech(object_type, parts_of_speech)
    pos_rule = f"{POS_RULES[target]} " if target else ""

    rules = (
        "CRITICAL: Output exactly ONE Polish dictionary headword or very short phrase. "
        "Match English part of speech: "
        "If the English gloss is a verb (base form: go, eat, annoy, run) → Polish infinitive "
        "(bezokolicznik), e.g. annoy → irytować, NOT irytacja. "
        "If it is an adjective (annoying, big, blue) or WaniKani marks i/na-adjective → Polish adjective "
        "in masculine singular dictionary form (np. irytujący, duży). "
        "If it is a noun → Polish noun (correct gender when obvious). "
        "If it is an adverb → Polish adverb. "
        "Use natural Polish with proper diacritics (ą ę ł ó ś ć ń ż ź). "
        "Do not explain; no English in output."
    )
    return f"{base}{sib} The gloss to translate (English only): «{this_gloss_en}». {pos_rule}{rules}"


# Znaczenie razem z japońskim zapisem: 船: "ship" -> 船: „statek”. Sam angielski gloss
# DeepL brał w złym znaczeniu ("ship" -> "wysyłać", "run" -> "uruchom", "luck" ->
# "powodzenia") albo zostawiał po angielsku ("fire"); japoński obok wskazuje, o co chodzi.
_QUOTED_RE = re.compile(r"[„\"“«]([^”\"“«»]+)[”\"“»]")
_ITEM_KINDS = {"kanji": "kanji", "radical": "kanji component (radical)",
               "vocabulary": "word", "kana_vocabulary": "word"}


CONTEXT_SENTENCES_MAX = 2


def _gloss_request(
    object_type: str,
    characters: str,
    parts_of_speech: list[str],
    all_meanings_en: list[str],
    gloss: str,
    sentences: list[dict] = (),
    senses: list[str] = (),
) -> tuple[str, str]:
    """(tekst, kontekst) dla DeepL: 船: "ship" - polskie słowo wraca w cudzysłowie (_QUOTED_RE).

    Zdania z zakładki "Context" WaniKani (japońskie + angielskie) pokazują, w jakim sensie
    słowo jest używane: 引き分け "draw" - 試合は引き分けに終わった, czyli remis, nie rysowanie.
    `senses` - znaczenia ze słownika JMdict (Jisho); sens z tym glossem idzie do kontekstu.
    """
    others = [m.lower() for m in all_meanings_en if m and m.lower() != gloss.lower()][:7]
    details = []
    if parts_of_speech:
        details.append(f"part of speech: {', '.join(parts_of_speech)}")
    if others:
        details.append(f"other meanings: {', '.join(others)}")
    target = polish_part_of_speech(object_type, parts_of_speech)
    context = (
        f"Dictionary entry for the Japanese {_ITEM_KINDS.get(object_type, 'item')} {characters}"
        + (f" ({'; '.join(details)})" if details else "")
        + ". Translate the meaning in quotes as a Polish dictionary headword."
        + (f" {POS_RULES[target]}" if target else "")
        + _dictionary_hint(senses, gloss)
        + _sentences_hint(sentences)
    )
    return f'{characters}: "{gloss}"', context


DICTIONARY_SENSES_MAX = 3


def _dictionary_hint(senses: list[str], gloss: str) -> str:
    """Porównanie z Jisho: "draw" przy 引き分け to w JMdict "draw (in competition); tie"."""
    if not senses:
        return ""
    from ..jisho import matching_sense  # tu, nie na górze: jisho importuje pakiet translator

    match = matching_sense(senses, gloss)
    if match:
        return f" Dictionary (JMdict) sense of this meaning: «{match}»."
    return " Dictionary (JMdict) senses of the word: " + " | ".join(
        f"«{s}»" for s in senses[:DICTIONARY_SENSES_MAX]) + "."


def _sentences_hint(sentences: list[dict]) -> str:
    pairs = [f"{s['ja']} ({s['en']})" for s in sentences if s.get("ja") and s.get("en")][:CONTEXT_SENTENCES_MAX]
    if not pairs:
        return ""
    return " The word is used like in these example sentences: " + " ".join(pairs) + " Pick the Polish sense that fits them."


class TranslationPipeline:
    _budget: int | None = None  # znaki DeepL na przebieg (_check_deepl_quota); None - bez limitu
    _sent_at_start = 0

    def __init__(
        self,
        wk: WaniKaniClient,
        deepl: DeepLClient,
        applied_cache: JsonCache,
        dictionary: Callable[[str, list[str]], list[str]] | None = None,
    ):
        """`dictionary(słowo, czytania)` - znaczenia ze słownika (JishoClient.senses) albo None."""
        self.wk = wk
        self.deepl = deepl
        self.applied = applied_cache
        self.dictionary = dictionary

    @staticmethod
    def _join_explanation(*parts: str | None) -> str:
        return "\n\n".join(p.strip() for p in parts if p and p.strip())

    @staticmethod
    def _truncate(text: str, limit: int) -> str:
        return fit_note(text, limit)

    @staticmethod
    def _dedupe_keep_order(values: list[str], max_len: int) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for v in values:
            cleaned = v.strip()
            if not cleaned:
                continue
            cleaned = cleaned[:max_len].rstrip()
            key = cleaned.lower()
            if key in seen:
                continue
            seen.add(key)
            out.append(cleaned)
        return out

    @classmethod
    def _merge_synonyms(
        cls,
        existing: list[str],
        new: list[str],
        strategy: SynonymStrategy,
        stale: list[str] = (),
    ) -> list[str]:
        if strategy == "fix":
            drop = {s.lower() for s in stale} - {n.lower() for n in new}
            existing = [e for e in existing if e.lower() not in drop]
            strategy = "merge"
        if strategy == "only_if_empty":
            if existing:
                return list(existing)[:WANIKANI_SYNONYMS_MAX_COUNT]
            base = new
        elif strategy == "replace":
            base = new
        else:  # merge
            base = list(existing) + [n for n in new if n not in existing]

        return cls._dedupe_keep_order(base, WANIKANI_SYNONYM_MAX)[:WANIKANI_SYNONYMS_MAX_COUNT]

    @classmethod
    def _merge_note(
        cls,
        existing: str,
        new: str,
        strategy: NoteStrategy,
    ) -> str:
        existing = (existing or "").strip()
        new = (new or "").strip()
        if not new:
            return existing
        if strategy == "only_if_empty":
            return existing if existing else cls._truncate(new, WANIKANI_NOTE_MAX)
        if strategy == "append":
            if not existing:
                return cls._truncate(new, WANIKANI_NOTE_MAX)
            combined = f"{existing}\n\n--- auto ---\n{new}"
            return cls._truncate(combined, WANIKANI_NOTE_MAX)
        return cls._truncate(new, WANIKANI_NOTE_MAX)

    def translate_subject(
        self,
        subject: dict,
        *,
        synonyms: bool = True,
        meaning_note: bool = True,
        reading_note: bool = True,
        known_synonyms: list[str] = (),
    ) -> TranslatedSubject:
        """Tłumaczy wybrane części subjectu (pominięte części zostają puste).

        `known_synonyms` - Twoje polskie znaczenia z WaniKani; gdy znaczeń nie tłumaczymy,
        notatki używają tych słów (引き分け -> "remis" także w mnemonice).
        """
        self._check_budget()
        sid: int = subject["id"]
        obj: str = subject["object"]
        data: dict[str, Any] = subject["data"]
        characters = data.get("characters") or data.get("slug") or ""
        level = int(data.get("level", 0))
        parts_of_speech = list(data.get("parts_of_speech") or [])
        readings = [r.get("reading", "") for r in data.get("readings", []) if r.get("reading")]

        meanings_en = [m["meaning"] for m in data.get("meanings", []) if m.get("meaning")]
        sentences = list(data.get("context_sentences") or [])

        synonyms_pl: list[str] = []
        if synonyms and meanings_en:
            senses = self._dictionary_senses(obj, characters, readings)
            translated_meanings = [
                pl for gloss in meanings_en if gloss.strip()
                for pl in [self._translate_gloss(gloss.strip(), obj, characters, parts_of_speech,
                                                 readings, meanings_en, sentences, senses)] if pl
            ]
            synonyms_pl = self._dedupe_keep_order(
                translated_meanings, WANIKANI_SYNONYM_MAX
            )[:WANIKANI_SYNONYMS_MAX_COUNT]

        meaning_explanation_en = self._join_explanation(
            data.get("meaning_mnemonic"),
            data.get("meaning_hint"),
        )
        reading_explanation_en = self._join_explanation(
            data.get("reading_mnemonic"),
            data.get("reading_hint"),
        )

        polish_meanings = synonyms_pl or [s for s in known_synonyms if s and s.strip()]
        notes_context = (
            f"Memorization mnemonic for Japanese {obj} '{characters}' (WaniKani). "
            "Translate to natural Polish for a learner. Keep XML tags and Japanese text inside tags unchanged. "
            "Use correct Polish diacritics (ą ę ł ó ś ć ń ż ź). "
            "Prefer everyday wording; verbs as infinitives or natural phrasing matching the English sense."
            + (f" The Polish meaning(s) of '{characters}': {', '.join(polish_meanings)} - use these words "
               "when the text names this item." if polish_meanings else "")
        )

        # Obie notatki mają ten sam kontekst - jedno zapytanie do DeepL zamiast dwóch.
        notes_en: dict[str, str] = {}
        if meaning_note and meaning_explanation_en:
            notes_en["meaning"] = plain_mnemonic(meaning_explanation_en)
        if reading_note and reading_explanation_en and obj != "radical":
            notes_en["reading"] = plain_mnemonic(reading_explanation_en)
        notes_pl: dict[str, str] = {}
        if notes_en:
            translated = self.deepl.translate_many(
                list(notes_en.values()),
                source_lang="EN",
                tag_handling="xml",
                context=notes_context,
            )
            notes_pl = {
                key: fit_note(tidy_note(radicals_as_keys(_strip_wk_markup(text))), WANIKANI_NOTE_MAX)
                for key, text in zip(notes_en, translated)
            }
        meaning_note_pl = notes_pl.get("meaning", "")
        reading_note_pl = notes_pl.get("reading", "")

        return TranslatedSubject(
            subject_id=sid,
            object_type=obj,
            characters=characters,
            level=level,
            meaning_synonyms=synonyms_pl,
            meaning_note=meaning_note_pl,
            reading_note=reading_note_pl,
            parts_of_speech=parts_of_speech,
            original_meanings_en=meanings_en,
            stale_synonyms=meanings_en,
        )

    def _dictionary_senses(self, obj: str, characters: str, readings: list[str]) -> list[str]:
        """Znaczenia słówka z Jisho; błąd słownika nie zatrzymuje tłumaczenia (wtedy bez nich)."""
        if self.dictionary is None or obj not in ("vocabulary", "kana_vocabulary") or not characters:
            return []
        try:
            return list(self.dictionary(characters, readings) or [])
        except Exception as exc:  # noqa: BLE001
            log.warning("Jisho: brak znaczeń dla %s (%s)", characters, exc)
            return []

    def _translate_gloss(
        self,
        gloss: str,
        obj: str,
        characters: str,
        parts_of_speech: list[str],
        readings: list[str],
        meanings_en: list[str],
        sentences: list[dict] = (),
        senses: list[str] = (),
    ) -> str:
        """Jedno znaczenie po polsku w tej samej części mowy co słówko; "" - nie wyszło.

        Gloss idzie razem z japońskim zapisem (_gloss_request), małymi literami - WaniKani
        pisze je jak tytuły ("To Substitute For"), a DeepL tłumaczył je wtedy jak tytuły
        ("Do zastąpienia"). Klucze bez znaku (obrazek) - sam gloss z opisem w kontekście.
        Zła część mowy albo angielski -> druga próba ze wskazaniem błędu; potem pomijamy.
        """
        target = polish_part_of_speech(obj, parts_of_speech)
        proper = any(_normalize_tag(p) == "proper noun" for p in parts_of_speech)
        text = gloss if proper else gloss.lower()
        if has_japanese(characters):
            request, ctx = _gloss_request(obj, characters, parts_of_speech, meanings_en, text, sentences,
                                         senses)
        else:
            request, ctx = text, _build_single_meaning_context(
                object_type=obj, characters=characters, parts_of_speech=parts_of_speech,
                readings=readings, all_meanings_en=meanings_en, this_gloss_en=gloss,
            )

        def ask(extra: str = "") -> str:
            polish = self.deepl.translate_one(request, source_lang="EN", context=ctx + extra).strip()
            if request is text:  # sam wyraz DeepL zaczyna wielką literą jak zdanie
                return _lower_first(polish)
            quoted = _QUOTED_RE.search(polish)
            return quoted.group(1).strip() if quoted else ""

        polish = ask()
        problem = part_of_speech_problem(polish, target, gloss)
        if not problem:
            return polish
        rule = f" {POS_RULES[target]}" if target else ""
        retry = ask(f" A previous attempt «{polish}» was wrong ({problem}).{rule}")
        if not part_of_speech_problem(retry, target, gloss):
            return retry
        log.info("Pomijam tłumaczenie %s «%s»: %s / %s", characters, gloss, polish, retry)
        return ""

    def _build_payload(
        self,
        translated: TranslatedSubject,
        existing: dict | None,
        update_synonyms: bool,
        update_meaning_note: bool,
        update_reading_note: bool,
        synonym_strategy: SynonymStrategy,
        note_strategy: NoteStrategy,
    ) -> tuple[dict, dict]:
        """Zwraca (kwargs do API, diff dla raportu)."""
        existing_data = (existing or {}).get("data", {}) if existing else {}
        existing_synonyms = existing_data.get("meaning_synonyms") or []
        existing_meaning_note = existing_data.get("meaning_note") or ""
        existing_reading_note = existing_data.get("reading_note") or ""

        kwargs: dict[str, Any] = {}
        diff: dict[str, Any] = {}

        if update_synonyms and translated.meaning_synonyms:
            merged = self._merge_synonyms(
                existing_synonyms, translated.meaning_synonyms, synonym_strategy, translated.stale_synonyms,
            )
            if merged != existing_synonyms:
                kwargs["meaning_synonyms"] = merged
                diff["meaning_synonyms"] = {
                    "before": existing_synonyms,
                    "after": merged,
                }

        if update_meaning_note and translated.meaning_note:
            new_note = self._merge_note(
                existing_meaning_note, translated.meaning_note, note_strategy
            )
            if new_note != existing_meaning_note:
                kwargs["meaning_note"] = new_note
                diff["meaning_note"] = {
                    "before_len": len(existing_meaning_note),
                    "after_len": len(new_note),
                }

        if (
            update_reading_note
            and translated.reading_note
            and translated.object_type != "radical"
        ):
            new_note = self._merge_note(
                existing_reading_note, translated.reading_note, note_strategy
            )
            if new_note != existing_reading_note:
                kwargs["reading_note"] = new_note
                diff["reading_note"] = {
                    "before_len": len(existing_reading_note),
                    "after_len": len(new_note),
                }

        return kwargs, diff

    def _check_deepl_quota(self) -> None:
        """Loguje zużycie DeepL, ustala budżet przebiegu (limit minus rezerwa na gramatykę)
        i przerywa od razu, gdy nic nie zostało ponad rezerwę."""
        self._budget = None
        self._sent_at_start = getattr(self.deepl, "sent_chars", 0)
        try:
            usage = self.deepl.usage()
        except Exception as exc:  # noqa: BLE001
            log.warning("Nie udało się odczytać zużycia DeepL: %s", exc)
            return
        used = usage.get("character_count", 0)
        limit = usage.get("character_limit", 0)
        log.info("DeepL: zużyte %s / %s znaków w tym miesiącu.", f"{used:,}", f"{limit:,}")
        if not limit:
            return
        self._budget = limit - used - DEEPL_RESERVE
        if self._budget <= 0:
            raise DeepLQuotaExceeded(
                f"DeepL: zostało {max(0, limit - used):,} znaków - to rezerwa na tłumaczenie gramatyki "
                f"({DEEPL_RESERVE:,}), więc tłumacz WaniKani poczeka do odnowienia limitu"
            )
        log.info("Na ten przebieg: %s znaków (rezerwa %s na gramatykę).", f"{self._budget:,}", f"{DEEPL_RESERVE:,}")

    def _check_budget(self) -> None:
        """Przed tłumaczeniem kolejnego elementu: przerwa, gdy przebieg doszedł do rezerwy."""
        if self._budget is None:
            return
        spent = getattr(self.deepl, "sent_chars", 0) - self._sent_at_start
        if spent >= self._budget:
            raise DeepLQuotaExceeded(
                f"DeepL: zatrzymuję tłumacza - zostaje rezerwa {DEEPL_RESERVE:,} znaków na gramatykę. "
                "Przetłumaczone elementy są już w WaniKani; resztę dokończysz po odnowieniu limitu"
            )

    @staticmethod
    def _estimate_chars(subject: dict, synonyms: bool, meaning_note: bool, reading_note: bool) -> int:
        """Ile znaków najwyżej pójdzie do DeepL dla elementu (bez sprawdzania cache)."""
        data = subject.get("data", {})
        total = sum(len(m.get("meaning", "")) + len(data.get("characters") or "") + 4
                    for m in data.get("meanings", [])) if synonyms else 0
        if meaning_note:
            total += len(data.get("meaning_mnemonic") or "") + len(data.get("meaning_hint") or "")
        if reading_note:
            total += len(data.get("reading_mnemonic") or "") + len(data.get("reading_hint") or "")
        return total

    @staticmethod
    def _parts_to_translate(
        existing: dict | None,
        object_type: str,
        *,
        update_synonyms: bool,
        update_meaning_note: bool,
        update_reading_note: bool,
        synonym_strategy: SynonymStrategy,
        note_strategy: NoteStrategy,
    ) -> tuple[bool, bool, bool]:
        """Które części warto tłumaczyć - przy 'only_if_empty' nie płacimy za
        tłumaczenie czegoś, co i tak nie zostałoby zapisane."""
        data = (existing or {}).get("data", {})
        has_synonyms = bool(data.get("meaning_synonyms"))
        has_meaning_note = bool((data.get("meaning_note") or "").strip())
        has_reading_note = bool((data.get("reading_note") or "").strip())
        keep_notes = note_strategy == "only_if_empty"
        return (
            update_synonyms and not (synonym_strategy == "only_if_empty" and has_synonyms),
            update_meaning_note and not (keep_notes and has_meaning_note),
            update_reading_note
            and object_type != "radical"
            and not (keep_notes and has_reading_note),
        )

    def _fetch_existing_materials(self, subject_ids: list[int]) -> dict[int, dict]:
        """study_materials konta - tylko dla wybranych subjectów, gdy jest ich mało."""
        if len(subject_ids) > MATERIALS_FILTER_MAX:
            materials = self.wk.iter_study_materials()
        else:
            materials = (
                m
                for start in range(0, len(subject_ids), MATERIALS_IDS_PER_REQUEST)
                for m in self.wk.iter_study_materials(
                    subject_ids=subject_ids[start : start + MATERIALS_IDS_PER_REQUEST]
                )
            )
        return {m["data"]["subject_id"]: m for m in materials}

    def run(
        self,
        types: tuple[str, ...],
        levels: list[int] | None,
        ids: list[int] | None,
        skip_unchanged: bool = True,
        dry_run: bool = False,
        update_synonyms: bool = True,
        update_meaning_note: bool = True,
        update_reading_note: bool = True,
        limit: int | None = None,
        mode: Mode = "replace",
        synonym_strategy: SynonymStrategy = "merge",
        note_strategy: NoteStrategy = "only_if_empty",
        on_result: Callable[[SubjectResult, int, int], None] | None = None,
    ) -> dict[str, Any]:
        """Tłumaczy i zapisuje subjecty.

        Tłumaczenia DeepL idą równolegle w tle (TRANSLATE_WORKERS wątków), a zapis
        do WaniKani - po kolei, bo tam limitem jest 60 zapytań/min. `on_result`
        dostaje każdy wynik od razu (do podglądu na żywo w UI).
        """
        self._check_deepl_quota()

        log.info("Pobieram listę subjects z WaniKani...")
        subjects = [
            s
            for s in self.wk.iter_subjects(types=types, levels=levels, ids=ids)
            if not s.get("data", {}).get("hidden_at")  # wycofane z WaniKani
        ]
        if limit:
            subjects = subjects[:limit]
        total = len(subjects)
        log.info("Pobrano %d obiektów do tłumaczenia.", total)

        log.info("Pobieram Twoje istniejące synonimy i notatki...")
        existing_materials = self._fetch_existing_materials([s["id"] for s in subjects])
        log.info("Masz już synonimy/notatki dla %d z nich.", len(existing_materials))

        results: list[SubjectResult] = []
        stats = {"created": 0, "updated": 0, "skipped": 0, "errors": 0, "dry_run": 0}

        def record(result: SubjectResult) -> None:
            results.append(result)
            if on_result is not None:
                on_result(result, len(results), total)

        # Najpierw tanio ustalamy, co trzeba tłumaczyć; tłumaczenia startują od razu w tle.
        plan: list[tuple[dict, dict | None, Future | None, str]] = []
        estimate = 0
        executor = ThreadPoolExecutor(max_workers=TRANSLATE_WORKERS, thread_name_prefix="deepl")
        for subject in subjects:
            existing = existing_materials.get(subject["id"])
            obj = subject.get("object", "?")
            skip_reason = ""
            if mode == "add" and existing:
                skip_reason = "masz już własne synonimy lub notatki (tryb: tylko nowe)"
            elif mode == "update" and not existing:
                skip_reason = "brak Twoich synonimów i notatek (tryb: tylko istniejące)"
            future = None
            if not skip_reason:
                need_syn, need_mnote, need_rnote = self._parts_to_translate(
                    existing,
                    obj,
                    update_synonyms=update_synonyms,
                    update_meaning_note=update_meaning_note,
                    update_reading_note=update_reading_note,
                    synonym_strategy=synonym_strategy,
                    note_strategy=note_strategy,
                )
                if need_syn or need_mnote or need_rnote:
                    estimate += self._estimate_chars(subject, need_syn, need_mnote, need_rnote)
                    future = executor.submit(
                        self.translate_subject,
                        subject,
                        synonyms=need_syn,
                        meaning_note=need_mnote,
                        reading_note=need_rnote,
                        known_synonyms=list(((existing or {}).get("data") or {}).get("meaning_synonyms") or []),
                    )
                else:
                    skip_reason = "wszystko już wypełnione"
            plan.append((subject, existing, future, skip_reason))

        log.info("Szacunkowo do DeepL: najwyżej ~%s znaków (część może już być w cache).", f"{estimate:,}")
        if self._budget is not None and estimate > self._budget:
            log.warning("To więcej niż zostało na ten przebieg (%s) - tłumacz zatrzyma się przy rezerwie.",
                        f"{self._budget:,}")
        try:
            for subject, existing, future, skip_reason in tqdm(plan, desc="Tłumaczenie", unit="obj"):
                sid = subject["id"]
                data = subject.get("data", {})
                char = data.get("characters") or data.get("slug") or "?"
                obj = subject.get("object", "?")
                level = int(data.get("level", 0))

                def result(action: Action, reason: str, kwargs: dict | None = None,
                           diff: dict | None = None) -> SubjectResult:
                    return SubjectResult(sid, obj, char, level, action, reason, diff or {},
                                         **_display_values(existing, kwargs or {}))

                if future is None:
                    stats["skipped"] += 1
                    record(result("skipped", skip_reason))
                    log.info("[SKIP] %s (%s, lvl %s) - %s", char, obj, level, skip_reason)
                    continue

                try:
                    translated = future.result()
                except DeepLQuotaExceeded:
                    raise
                except Exception as exc:  # noqa: BLE001
                    log.error("[ERR ] %s (%s, lvl %s) - tłumaczenie: %s", char, obj, level, exc)
                    stats["errors"] += 1
                    record(result("error", f"tłumaczenie: {exc}"))
                    continue

                kwargs, diff = self._build_payload(
                    translated,
                    existing,
                    update_synonyms=update_synonyms,
                    update_meaning_note=update_meaning_note,
                    update_reading_note=update_reading_note,
                    synonym_strategy=synonym_strategy,
                    note_strategy=note_strategy,
                )
                if not kwargs:
                    stats["skipped"] += 1
                    record(result("skipped", "bez zmian"))
                    log.info("[SKIP] %s (%s, lvl %s) - bez zmian", char, obj, level)
                    continue

                if skip_unchanged:
                    last = self.applied.get(str(sid))
                    if last and last.get("fingerprint") == translated.fingerprint:
                        stats["skipped"] += 1
                        record(result("skipped", "już wysłane wcześniej", kwargs))
                        continue

                if mode == "check" or dry_run:
                    stats["dry_run"] += 1
                    record(result("dry_run", "podgląd", kwargs, diff))
                    log.info("[DRY ] %s (%s, lvl %s) | %s", char, obj, level, _summarize_diff(diff))
                    continue

                try:
                    _, action = self.wk.upsert_study_material(subject_id=sid, existing=existing, **kwargs)
                except Exception as exc:  # noqa: BLE001
                    log.error("[ERR ] %s (%s, lvl %s) - zapis WK: %s", char, obj, level, exc)
                    stats["errors"] += 1
                    record(result("error", f"zapis WK: {exc}", kwargs))
                    continue

                stats[action] += 1
                record(result(action, "", kwargs, diff))
                log.info(
                    "[%s] %s (%s, lvl %s) | %s",
                    "ADD " if action == "created" else "UPD ",
                    char,
                    obj,
                    level,
                    _summarize_diff(diff),
                )
                self.applied.set(
                    str(sid),
                    {
                        "fingerprint": translated.fingerprint,
                        "characters": translated.characters,
                        "object": translated.object_type,
                    },
                )
                self.applied.flush_if_due()
        finally:
            executor.shutdown(wait=False, cancel_futures=True)
            self.applied.flush()
            self.deepl.flush()

        summary = _summarize_results(results)
        for line in _format_summary_lines(stats, summary):
            log.info(line)

        return {
            "stats": stats,
            "results": [r.__dict__ for r in results],
            "added_chars": summary["added_chars"],
            "updated_chars": summary["updated_chars"],
            "skipped_chars": summary["skipped_chars"],
            "error_chars": summary["error_chars"],
            "dry_run_chars": summary["dry_run_chars"],
        }


def _display_values(existing: dict | None, kwargs: dict) -> dict[str, Any]:
    """Co będzie widać w WaniKani po tej operacji: nowe wartości albo dotychczasowe."""
    data = (existing or {}).get("data", {})
    return {
        "synonyms": kwargs.get("meaning_synonyms", data.get("meaning_synonyms") or []),
        "meaning_note": kwargs.get("meaning_note", data.get("meaning_note") or ""),
        "reading_note": kwargs.get("reading_note", data.get("reading_note") or ""),
    }


def _summarize_diff(diff: dict[str, Any]) -> str:
    parts: list[str] = []
    if "meaning_synonyms" in diff:
        before = diff["meaning_synonyms"]["before"]
        after = diff["meaning_synonyms"]["after"]
        parts.append(f"synonyms: {len(before)}->{len(after)} ({', '.join(after[:5])})")
    if "meaning_note" in diff:
        d = diff["meaning_note"]
        parts.append(f"mnote: {d['before_len']}->{d['after_len']} zn.")
    if "reading_note" in diff:
        d = diff["reading_note"]
        parts.append(f"rnote: {d['before_len']}->{d['after_len']} zn.")
    return " | ".join(parts) if parts else "(no diff)"


def _summarize_results(results: list[SubjectResult]) -> dict[str, list[str]]:
    out = {
        "added_chars": [],
        "updated_chars": [],
        "skipped_chars": [],
        "error_chars": [],
        "dry_run_chars": [],
    }
    for r in results:
        if r.action == "created":
            out["added_chars"].append(r.characters)
        elif r.action == "updated":
            out["updated_chars"].append(r.characters)
        elif r.action == "skipped":
            out["skipped_chars"].append(r.characters)
        elif r.action == "error":
            out["error_chars"].append(r.characters)
        elif r.action == "dry_run":
            out["dry_run_chars"].append(r.characters)
    return out


def _format_summary_lines(stats: dict[str, int], summary: dict[str, list[str]]) -> list[str]:
    lines: list[str] = ["", "=" * 60, "PODSUMOWANIE TŁUMACZENIA", "=" * 60]
    lines.append(
        f"Created: {stats['created']}  Updated: {stats['updated']}  "
        f"Skipped: {stats['skipped']}  Errors: {stats['errors']}  "
        f"Dry-run: {stats['dry_run']}"
    )
    lines.append("")
    if summary["added_chars"]:
        lines.append(f"ADDED ({len(summary['added_chars'])}): {' '.join(summary['added_chars'])}")
    if summary["updated_chars"]:
        lines.append(f"UPDATED ({len(summary['updated_chars'])}): {' '.join(summary['updated_chars'])}")
    if summary["skipped_chars"]:
        lines.append(f"SKIPPED ({len(summary['skipped_chars'])}): {' '.join(summary['skipped_chars'][:50])}")
    if summary["error_chars"]:
        lines.append(f"ERRORS  ({len(summary['error_chars'])}): {' '.join(summary['error_chars'])}")
    if summary["dry_run_chars"]:
        lines.append(f"DRY-RUN ({len(summary['dry_run_chars'])}): {' '.join(summary['dry_run_chars'][:50])}")
    lines.append("=" * 60)
    return lines


def build_pipeline(wk_token: str, deepl: DeepLClient, data_dir: Path,
                   dictionary: Callable[[str, list[str]], list[str]] | None = None) -> TranslationPipeline:
    """`data_dir` trzyma applied.json (fingerprinty już wysłanych elementów) i cache Jisho.

    Bez `dictionary` znaczenia słówek porównujemy z Jisho (JMdict).
    """
    data_dir.mkdir(parents=True, exist_ok=True)
    if dictionary is None:
        from ..jisho import JishoClient  # tu, nie na górze: jisho importuje pakiet translator

        dictionary = JishoClient(data_dir).senses
    return TranslationPipeline(
        wk=WaniKaniClient(token=wk_token),
        deepl=deepl,
        applied_cache=JsonCache(data_dir / "applied.json"),
        dictionary=dictionary,
    )
