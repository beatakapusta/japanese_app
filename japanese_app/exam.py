"""Testy w formacie JLPT generowane z otwartych danych i Twojej gramatyki.

Zadania jak w części 言語知識 egzaminu (pytania wyboru, 4 odpowiedzi):

- 漢字読み - jak czyta się podkreślone słowo (złe odpowiedzi to typowe pomyłki:
  długa samogłoska, っ, dźwięczność - jak na egzaminie),
- 表記 - jak zapisać znakami słowo podane kaną (złe odpowiedzi: kanji o tym samym
  czytaniu, np. 会う / 合う),
- 文脈規定 - które słowo pasuje do luki (ta sama część mowy i poziom),
- 文法形式の判断 - która konstrukcja gramatyczna pasuje do luki (z punktów gramatyki),
- 読解 i 聴解 (N5, N4) - czytanki i nagrania z JLPTSuccess; N5 z liczbą zadań jak na
  egzaminie, N4 - tyle, ile jest w źródle (nagrań dużo mniej niż na egzaminie).

Słownictwo i zdania z OpenJLPT (Tatoeba), gramatyka z GrammarService. Test zapisuje
się w SQLite razem z odpowiedziami - wynik i historia są do obejrzenia później.
"""
from __future__ import annotations

import json
import random
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from .furigana import _to_hiragana, is_kanji, kanji_in
from .grammar import CLOZE_BLANK, GrammarExample, GrammarService
from .jlptsuccess import JlptSuccess
from .openjlpt import KanjiInfo, OpenJlpt, Sentence, Word
from .reviews import cloze_for, cloze_tokens
from .wk_progress import WaniKaniProgress

LEVELS = ("N5", "N4", "N3", "N2", "N1")
OPTIONS = 4

# klucz: (nazwa japońska, nazwa polska, polecenie po japońsku, polecenie po polsku)
SECTIONS = {
    "kanji_reading": ("漢字読み", "Czytanie kanji", "＿＿＿の ことばは ひらがなで どう かきますか。",
                      "Jak czyta się podkreślone słowo?"),
    "orthography": ("表記", "Zapis", "＿＿＿の ことばは どう かきますか。",
                    "Jak zapisać znakami podkreślone słowo?"),
    "context": ("文脈規定", "Słowo w kontekście", "（　　）に なにを いれますか。",
                "Które słowo pasuje do luki?"),
    "grammar": ("文法形式の判断", "Gramatyka", "（　　）に 何を 入れますか。",
                "Co pasuje do luki?"),
    "reading": ("読解", "Czytanie", "ぶんしょうを よんで、しつもんに こたえて ください。",
                "Przeczytaj tekst i odpowiedz na pytania."),
    "listening": ("聴解", "Słuchanie", "もんだいを きいて、いちばん いい ものを えらんで ください。",
                  "Wysłuchaj nagrania i wybierz najlepszą odpowiedź."),
}
# Czytanki i nagrania są tylko dla poziomów z JLPTSuccess (jlptsuccess.LEVELS: N5, N4);
# N3-N1 - oficjalne arkusze.
TEXT_SECTIONS = ("reading", "listening")
# Mniej więcej tyle zadań danego typu jest na prawdziwym egzaminie (N1 nie ma 表記).
EXAM_COUNTS = {
    "N5": {"kanji_reading": 7, "orthography": 5, "context": 6, "grammar": 9, "reading": 6, "listening": 24},
    "N4": {"kanji_reading": 7, "orthography": 5, "context": 8, "grammar": 13, "reading": 10, "listening": 6},
    "N3": {"kanji_reading": 8, "orthography": 6, "context": 11, "grammar": 13, "reading": 0, "listening": 0},
    "N2": {"kanji_reading": 5, "orthography": 5, "context": 7, "grammar": 12, "reading": 0, "listening": 0},
    "N1": {"kanji_reading": 6, "orthography": 0, "context": 7, "grammar": 10, "reading": 0, "listening": 0},
}
# Ile czytanek z każdego もんだい i ile nagrań: N5 jak na egzaminie; N4 - z tego, co jest
# w źródle (10 czytanek, ~18 nagrań jednego rodzaju 課題理解).
READING_PLAN = {  # (もんだい, czytanek)
    "N5": {"full": ((4, 3), (5, 1), (6, 1)), "short": ((4, 2), (5, 1))},
    "N4": {"full": ((4, 2), (5, 2)), "short": ((4, 1), (5, 1))},
}
# Na N4 każda czytanka ma jedno pytanie "egzaminacyjne" i 1-2 dodatkowe - bierzemy wszystkie.
READING_WITH_EXTRA = ("N4",)
LISTENING_PLAN = {
    "N5": {"full": {1: 7, 2: 6, 3: 5, 4: 6}, "short": {1: 2, 2: 1, 3: 1, 4: 1}},
    "N4": {"full": {1: 6}, "short": {1: 2}},
}
SHORT_COUNT = 5
# Zdania z Tatoeby bywają długie i potoczne - na niższych poziomach bierzemy krótsze.
MAX_SENTENCE_LEN = {"N5": 28, "N4": 32, "N3": 40, "N2": 50, "N1": 60}

# Części mowy (kody JMdict) - złe odpowiedzi w 文脈規定 muszą być tym samym rodzajem słowa.
_POS_CLASSES = (
    ("verb", ("v1", "v5")),
    ("i_adj", ("adj-i",)),
    ("na_adj", ("adj-na",)),
    ("adverb", ("adv",)),  # rozpoznajemy, ale nie pytamy - bez szerszego kontekstu pasuje ich kilka
    ("noun", ("n",)),
)
_VOICING = dict(zip("かきくけこさしすせそたちつてとはひふへほ", "がぎぐげござじずぜぞだぢづでどばびぶべぼ"))
_VOICING.update({v: k for k, v in _VOICING.items()})
_HANDAKU = dict(zip("はひふへほ", "ぱぴぷぺぽ"))
_LONG_U = set("おこそとのほもよろごぞどぼぽょゅ")
_E_ROW = set("えけせてねへめれげぜでべぺ")
_GEMINABLE = set("かきくけこさしすせそたちつてとぱぴぷぺぽ")


def hira(text: str) -> str:
    return _to_hiragana(text)


@dataclass
class ExamQuestion:
    section: str
    tokens: list[dict]  # {"t": tekst, "r": czytanie, "m": "" | "u" (podkreślone) | "b" (luka)}
    options: list[str]
    correct: int
    en: str = ""  # tłumaczenie zdania (angielskie, z Tatoeby/Bunpro)
    pl: str = ""  # polskie, jeśli już jest
    source: dict = field(default_factory=dict)  # słowo albo punkt gramatyki - do linków w wyniku
    option_readings: list[str] = field(default_factory=list)
    passage: dict = field(default_factory=dict)  # 読解: {"id", "title", "text", "en"}
    audio: str = ""  # 聴解: id nagrania
    script: str = ""  # 聴解: transkrypcja (pokazujemy dopiero w wyniku)
    mondai: int = 0  # numer もんだい z egzaminu (czytanie, słuchanie)
    voices: list[str] = field(default_factory=list)  # postacie VOICEVOX w nagraniu

    @property
    def spoken_choices(self) -> bool:
        """もんだい3 i 4 w słuchaniu: na egzaminie odpowiedzi się słyszy, nie czyta."""
        return self.section == "listening" and self.mondai in (3, 4)

    @property
    def sentence(self) -> str:
        return "".join(t["t"] if t["m"] != "b" else "（　　）" for t in self.tokens)


# --- zdania: gdzie w zdaniu stoi słowo ---


def locate(sentence: Sentence, word: Word) -> tuple[list[dict], list[dict], list[dict]] | None:
    """(przed, słowo, po) jako tokeny - gdy słowo w formie słownikowej stoi w zdaniu
    jako całość i (gdy jest furigana) czyta się je tak jak w słowniku."""
    ja = sentence.ja
    spans, pos = [], 0
    for text, reading in sentence.tokens:
        spans.append((pos, pos + len(text), text, reading))
        pos += len(text)
    start = ja.find(word.word)
    while start >= 0:
        end = start + len(word.word)
        parts = _split(spans, start, end, sentence.has_readings, word)
        if parts:
            return parts
        start = ja.find(word.word, start + 1)
    return None


def _split(spans, start: int, end: int, has_readings: bool, word: Word):
    ja_len = spans[-1][1] if spans else 0
    if not has_readings:
        text = "".join(t for _, _, t, _ in spans)
        if (start > 0 and is_kanji(text[start - 1])) or (end < ja_len and is_kanji(text[end])):
            return None
    before, target, after = [], [], []
    reading = ""
    for s, e, text, r in spans:
        if e <= start:
            before.append({"t": text, "r": r, "m": ""})
        elif s >= end:
            after.append({"t": text, "r": r, "m": ""})
        elif r:  # blok kanji z czytaniem musi leżeć w całości w słowie
            if s < start or e > end:
                return None
            target.append({"t": text, "r": r, "m": ""})
            reading += r
        else:
            if s < start:
                before.append({"t": text[: start - s], "r": "", "m": ""})
            inner = text[max(start, s) - s: min(end, e) - s]
            target.append({"t": inner, "r": "", "m": ""})
            reading += inner
            if e > end:
                after.append({"t": text[end - s:], "r": "", "m": ""})
    if has_readings and hira(reading) != hira(word.reading):
        return None
    return before, target, after


@dataclass
class SentenceFilter:
    """Które zdania nadają się na dany poziom: długość, kanji z poziomu, bez zgłoszonych."""

    max_len: int = 999
    allowed_kanji: set[str] | None = None  # None - bez ograniczeń
    blocked: set[str] = field(default_factory=set)  # "sekcja:tatoeba_id" zgłoszone jako złe

    def ok(self, sentence: Sentence, section: str) -> bool:
        if len(sentence.ja) > self.max_len or f"{section}:{sentence.tatoeba_id}" in self.blocked:
            return False
        return self.allowed_kanji is None or all(ch in self.allowed_kanji for ch in kanji_in(sentence.ja))


def _sentences(word: Word, need_readings: bool, section: str, filt: SentenceFilter | None):
    for sentence in word.examples:
        if need_readings and not sentence.has_readings:
            continue
        if filt and not filt.ok(sentence, section):
            continue
        parts = locate(sentence, word)
        if parts:
            yield sentence, parts


# --- złe odpowiedzi ---


def reading_distractors(reading: str, rng: random.Random, count: int = OPTIONS - 1) -> list[str]:
    """Typowe pomyłki w czytaniu: długa samogłoska, っ, dźwięczność, małe ゃゅょ, ん."""
    r = hira(reading)
    variants: set[str] = set()
    for i, ch in enumerate(r):
        nxt = r[i + 1] if i + 1 < len(r) else ""
        if ch in _VOICING:
            variants.add(r[:i] + _VOICING[ch] + r[i + 1:])
        if ch in _HANDAKU:
            variants.add(r[:i] + _HANDAKU[ch] + r[i + 1:])
        if ch in _LONG_U:  # długie "o"/"u": こう <-> こ, しゅう <-> しゅ
            variants.add(r[: i + 1] + r[i + 2:] if nxt == "う" else r[: i + 1] + "う" + r[i + 1:])
        if ch in _E_ROW and nxt == "い":
            variants.add(r[: i + 1] + r[i + 2:])  # せい -> せ
        if ch in "ゃゅょ":
            variants.add(r[:i] + {"ゃ": "や", "ゅ": "ゆ", "ょ": "よ"}[ch] + r[i + 1:])
        if ch == "っ":
            variants.add(r[:i] + r[i + 1:])
        if i > 0 and ch in _GEMINABLE and r[i - 1] not in "っん":
            variants.add(r[:i] + "っ" + r[i:])
        if ch == "ん" and i > 0:
            variants.add(r[:i] + r[i + 1:])
    variants.discard(r)
    variants = {v for v in variants if v and not v.startswith(("っ", "ゃ", "ゅ", "ょ"))}
    picked = sorted(variants)
    rng.shuffle(picked)
    return picked[:count]


class KanjiIndex:
    """Czytania kanji (on i kun) - do zamiany jednego znaku na inny o tym samym czytaniu."""

    def __init__(self, kanji: list[KanjiInfo]):
        self.readings: dict[str, set[str]] = {}
        self.by_reading: dict[str, list[str]] = {}
        for k in kanji:
            readings = _readings(k)
            self.readings[k.character] = readings
            for r in readings:
                self.by_reading.setdefault(r, []).append(k.character)

    def segment(self, word: str, reading: str) -> list[tuple[str, str]] | None:
        """Podział czytania na znaki: 会う/あう -> [("会", "あ"), ("う", "う")]."""
        reading = hira(reading)

        def walk(i: int, pos: int) -> list[tuple[str, str]] | None:
            if i == len(word):
                return [] if pos == len(reading) else None
            ch = word[i]
            if not is_kanji(ch):
                if reading[pos: pos + 1] != hira(ch):
                    return None
                rest = walk(i + 1, pos + 1)
                return None if rest is None else [(ch, hira(ch))] + rest
            for r in sorted(self.readings.get(ch, ()), key=len, reverse=True):
                if reading.startswith(r, pos):
                    rest = walk(i + 1, pos + len(r))
                    if rest is not None:
                        return [(ch, r)] + rest
            return None

        return walk(0, 0)

    def swaps(self, word: str, reading: str) -> list[str]:
        """Słowa z jednym kanji zamienionym na inny o tym samym czytaniu (会う -> 合う)."""
        segments = self.segment(word, reading)
        if not segments:
            return []
        out = []
        for i, (ch, r) in enumerate(segments):
            if not is_kanji(ch):
                continue
            for other in self.by_reading.get(r, []):
                if other != ch:
                    out.append("".join(o if j != i else other for j, (o, _) in enumerate(segments)))
        return out


def _readings(k: KanjiInfo) -> set[str]:
    base: set[str] = set()
    for on in k.onyomi:
        r = hira(on.strip("-"))
        if r:
            base.add(r)
            if len(r) > 1 and r[-1] in "つくちき":
                base.add(r[:-1] + "っ")  # 学 がく -> がっ(こう)
    for kun in k.kunyomi:
        stem = kun.strip("-").split(".")[0]
        if stem:
            base.add(hira(stem))
    voiced = {(_VOICING.get(r[0], r[0]) + r[1:]) for r in base if r[0] in "かきくけこさしすせそたちつてとはひふへほ"}
    voiced |= {(_HANDAKU[r[0]] + r[1:]) for r in base if r[0] in _HANDAKU}
    return base | voiced  # rendaku: 時(とき) -> どき


def pos_class(word: Word) -> str | None:
    for name, prefixes in _POS_CLASSES:
        if any(p.startswith(prefix) for p in word.pos for prefix in prefixes):
            return name
    return None


# --- pytania ---


def kanji_reading_question(word: Word, rng: random.Random,
                           filt: SentenceFilter | None = None) -> ExamQuestion | None:
    if not kanji_in(word.word):
        return None
    for sentence, (before, target, after) in _sentences(word, True, "kanji_reading", filt):
        wrong = reading_distractors(word.reading, rng)
        if len(wrong) < OPTIONS - 1:
            return None
        underlined = [{"t": "".join(t["t"] for t in target), "r": "", "m": "u"}]
        return _question("kanji_reading", before + underlined + after, hira(word.reading), wrong,
                         rng, sentence, word)
    return None


def orthography_question(word: Word, rng: random.Random, index: KanjiIndex,
                         homophones: dict[str, list[str]],
                         filt: SentenceFilter | None = None) -> ExamQuestion | None:
    if not kanji_in(word.word):
        return None
    for sentence, (before, target, after) in _sentences(word, True, "orthography", filt):
        candidates = [w for w in homophones.get(hira(word.reading), []) if w != word.word]
        candidates += [w for w in index.swaps(word.word, word.reading) if w not in candidates]
        candidates = [w for w in dict.fromkeys(candidates) if w != word.word]
        if len(candidates) < OPTIONS - 1:
            return None
        rng.shuffle(candidates)
        underlined = [{"t": hira(word.reading), "r": "", "m": "u"}]
        return _question("orthography", before + underlined + after, word.word,
                         candidates[: OPTIONS - 1], rng, sentence, word)
    return None


def context_question(word: Word, rng: random.Random, pool: list[Word],
                     filt: SentenceFilter | None = None) -> ExamQuestion | None:
    kind = pos_class(word)
    if kind in (None, "adverb"):
        return None
    for sentence, (before, target, after) in _sentences(word, False, "context", filt):
        others = [
            w for w in pool
            if w.word != word.word and pos_class(w) == kind and w.word not in sentence.ja
            and abs(len(w.word) - len(word.word)) <= 2 and w.meanings[:1] != word.meanings[:1]
        ]
        if len(others) < OPTIONS - 1:
            return None
        wrong = rng.sample(others, OPTIONS - 1)
        q = _question("context", before + [{"t": "", "r": "", "m": "b"}] + after, word.word,
                      [w.word for w in wrong], rng, sentence, word)
        readings = {w.word: w.reading for w in [word, *wrong]}
        q.option_readings = [readings[o] if kanji_in(o) else "" for o in q.options]
        return q
    return None


def _question(section: str, tokens: list[dict], correct: str, wrong: list[str], rng: random.Random,
              sentence: Sentence, word: Word) -> ExamQuestion:
    options = [correct, *wrong]
    rng.shuffle(options)
    return ExamQuestion(
        section=section, tokens=tokens, options=options, correct=options.index(correct),
        en=sentence.en,
        source={"word": word.word, "reading": word.reading, "meaning": word.meaning,
                "tatoeba_id": sentence.tatoeba_id, "key": f"{section}:{sentence.tatoeba_id}"},
    )


_WH_WORDS = {"なに", "なん", "どこ", "だれ", "いつ", "どう", "どれ", "どの", "どちら", "なぜ",
             "どうして", "なんで", "いくら", "いくつ", "どんな", "どなた"}
_KOSOADO = tuple(f"{a}{b}" for a in "こそあど" for b in ("れ", "の", "こ", "ちら", "っち", "んな", "う"))


def answer_category(answer: str) -> str | None:
    """Rodzaj odpowiedzi w zadaniu z gramatyki - złe odpowiedzi muszą być tego samego rodzaju.

    None - nie robimy z tego zadania: odmiana konkretnego słowa (座ります), sama końcówka
    grzeczna, a także słowa pytające i こそあど (w jednym zdaniu bez kontekstu pasuje kilka).
    """
    if kanji_in(answer) or answer in _WH_WORDS or answer[:2] in ("ます", "まし", "ませ"):
        return None
    if answer.startswith(_KOSOADO) and len(answer) <= 3:
        return None
    return "particle" if len(answer) <= 2 else "expression"


# Często wymienne - w jednym zdaniu bez kontekstu obie bywają poprawne (神戸に/へ行く).
_INTERCHANGEABLE = ({"に", "へ"}, {"から", "まで"}, {"が", "の"}, {"が", "けど", "けれども", "けれど"})


def _too_close(a: str, b: str) -> bool:
    """Dwie odpowiedzi z tej samej rodziny (じゃない / じゃなかった, の / のが) - obie mogą pasować."""
    if any(a in group and b in group for group in _INTERCHANGEABLE):
        return True
    return a in b or b in a or (len(a) >= 2 and len(b) >= 2 and a[:2] == b[:2])


def _letters(text: str) -> str:
    return "".join(ch for ch in text if ch not in "。、！？!?「」『』()（） 　.,")


def _sentence_like(text: str) -> bool:
    return "→" not in text and len(text) >= 6


def grammar_questions(grammar: GrammarService, level: str, wk: WaniKaniProgress,
                      rng: random.Random, count: int, blocked: set[str] | None = None) -> list[ExamQuestion]:
    """Luka w zdaniu z punktu gramatyki; złe odpowiedzi to konstrukcje tego samego rodzaju
    z innych punktów (partykuła - partykuły, słowo pytające - słowa pytające)."""
    blocked = blocked or set()
    items = []
    for point in grammar.by_level(level):
        for example in point.examples:
            if example.prompt:  # ćwiczenia z odmiany ("食べる -> ?") - nie na wybór
                continue
            first = GrammarExample(jp=example.jp.split("\n")[0], kana=example.kana.split("\n")[0],
                                   cloze=example.cloze.split("\n")[0], answers=example.answers)
            if not _sentence_like(first.jp) or f"grammar:{first.jp}" in blocked:
                continue
            found = cloze_for(first, point)
            if not found or found[0].count(CLOZE_BLANK) != 1 or not found[1]:
                continue
            if answer_category(found[1][0]) is None or len(_letters(found[0].replace(CLOZE_BLANK, ""))) < 6:
                continue  # "りんご（　）。" - za mało zdania, żeby tylko jedna odpowiedź pasowała
            items.append((point, example, first, found[0], found[1]))
    canonical = {item[0].id: item[4][0] for item in items}
    rng.shuffle(items)
    out, used = [], set()
    for point, example, first, cloze, answers in items:
        if point.id in used:
            continue
        answer = answers[0]
        kind = answer_category(answer)
        near = set(example.near_misses)  # Bunpro: "prawie dobre" odpowiedzi - też by pasowały
        others = [a for pid, a in canonical.items()
                  if pid != point.id and a not in answers and a not in cloze and a not in near
                  and answer_category(a) == kind and abs(len(a) - len(answer)) <= 2
                  and not any(_too_close(a, x) for x in answers)]
        others = list(dict.fromkeys(others))
        if len(others) < OPTIONS - 1:
            continue
        options = [answer, *rng.sample(others, OPTIONS - 1)]
        rng.shuffle(options)
        tokens = [{"t": t.text, "r": t.reading, "m": "b" if t.blank else ""}
                  for t in cloze_tokens(first, cloze, wk)]
        out.append(ExamQuestion(
            section="grammar", tokens=tokens, options=options, correct=options.index(answer),
            en=example.en, pl=example.pl,
            source={"level": point.level, "point_id": point.id, "label": point.label,
                    "meaning": point.short_meaning, "key": f"grammar:{first.jp}"},
        ))
        used.add(point.id)
        if len(out) >= count:
            break
    return out


def build_exam(level: str, counts: dict[str, int], data: OpenJlpt | None, grammar: GrammarService,
               wk: WaniKaniProgress, rng: random.Random | None = None,
               blocked: set[str] | None = None, texts: JlptSuccess | None = None) -> list[ExamQuestion]:
    """Pytania testu w kolejności sekcji. `data=None` - tylko gramatyka (bez słownictwa).

    `blocked` - zgłoszone pytania ("sekcja:id zdania"), które już się nie pojawią.
    """
    rng = rng or random.Random()
    blocked = blocked or set()
    questions: list[ExamQuestion] = []
    vocab_sections = [s for s in ("kanji_reading", "orthography", "context") if counts.get(s)]
    if vocab_sections and data is not None:
        vocab = list(data.vocab(level))
        homophones: dict[str, list[str]] = {}
        for w in vocab:
            if kanji_in(w.word):
                homophones.setdefault(hira(w.reading), []).append(w.word)
        # kanji z tego poziomu, łatwiejszych i o jeden trudniejszego
        harder = LEVELS[min(LEVELS.index(level) + 1, len(LEVELS) - 1)]
        pool = [k for lvl in LEVELS[: LEVELS.index(harder) + 1] for k in data.kanji(lvl)]
        filt = SentenceFilter(MAX_SENTENCE_LEN.get(level, 999), {k.character for k in pool}, blocked)
        index = KanjiIndex(pool) if counts.get("orthography") else None
        used: set[str] = set()
        for section in vocab_sections:
            words = [w for w in vocab if w.word not in used]
            rng.shuffle(words)
            made = 0
            for w in words:
                if made >= counts[section]:
                    break
                if section == "kanji_reading":
                    q = kanji_reading_question(w, rng, filt)
                elif section == "orthography":
                    q = orthography_question(w, rng, index, homophones, filt)
                else:
                    q = context_question(w, rng, vocab, filt)
                if q:
                    questions.append(q)
                    used.add(w.word)
                    made += 1
    if counts.get("grammar"):
        questions += grammar_questions(grammar, level, wk, rng, counts["grammar"], blocked)
    if texts is not None:
        full = {s: counts.get(s, 0) >= EXAM_COUNTS[level][s] for s in TEXT_SECTIONS}
        if counts.get("reading"):
            questions += reading_questions(texts, level, full["reading"], rng, blocked)
        if counts.get("listening"):
            questions += listening_questions(texts, level, full["listening"], rng, blocked)
    return questions


def reading_questions(data: JlptSuccess, level: str, full: bool, rng: random.Random,
                      blocked: set[str]) -> list[ExamQuestion]:
    """Czytanki jak w 読解: krótkie teksty (もんだい4), średni (5), szukanie informacji (6, N5)."""
    if level not in READING_PLAN:
        return []
    by_mondai: dict[int, list] = {}
    for passage in data.reading(level):
        by_mondai.setdefault(passage.mondai, []).append(passage)
    out: list[ExamQuestion] = []
    with_extra = level in READING_WITH_EXTRA
    for mondai, how_many in READING_PLAN[level]["full" if full else "short"]:
        passages = list(by_mondai.get(mondai, []))
        rng.shuffle(passages)
        taken = 0
        for passage in passages:
            questions = [q for q in passage.questions
                         if (q.primary or with_extra) and f"reading:{q.id}" not in blocked]
            if not questions:
                continue
            for q in questions:
                options = list(q.choices)
                rng.shuffle(options)
                out.append(ExamQuestion(
                    section="reading", tokens=[{"t": q.prompt, "r": "", "m": ""}], options=options,
                    correct=options.index(q.answer), en=q.explanation_en, mondai=mondai,
                    passage={"id": passage.id, "title": passage.title, "text": passage.text,
                             "en": passage.translation_en},
                    source={"key": f"reading:{q.id}"},
                ))
            taken += 1
            if taken >= how_many:
                break
    return out


def listening_questions(data: JlptSuccess, level: str, full: bool, rng: random.Random,
                        blocked: set[str]) -> list[ExamQuestion]:
    """Nagrania jak w 聴解: 課題理解, ポイント理解, 発話表現, 即時応答 (もんだい1-4).

    Nagrania z tego samego szablonu (ten sam tytuł, np. N4 "何を 買いましたか") idą na
    zmianę z innymi, żeby test nie był serią prawie identycznych dialogów.
    """
    if level not in LISTENING_PLAN:
        return []
    by_mondai: dict[int, list] = {}
    for item in data.listening(level):
        if f"listening:{item.id}" not in blocked and item.answer in item.choices:
            by_mondai.setdefault(item.mondai, []).append(item)
    out: list[ExamQuestion] = []
    for mondai, how_many in LISTENING_PLAN[level]["full" if full else "short"].items():
        items = list(by_mondai.get(mondai, []))
        rng.shuffle(items)
        per_title: dict[str, int] = {}
        nth = []  # które z kolei nagranie z tym tytułem: najpierw pierwsze z każdego, potem drugie...
        for item in items:
            per_title[item.title] = per_title.get(item.title, 0) + 1
            nth.append(per_title[item.title])
        items = [item for _, item in sorted(zip(nth, items), key=lambda pair: pair[0])]
        for item in items[:how_many]:
            options = list(item.choices)
            if mondai in (1, 2):  # w もんだい3/4 kolejność odpowiedzi jest w nagraniu - nie mieszamy
                rng.shuffle(options)
            out.append(ExamQuestion(
                section="listening", tokens=[], options=options, correct=options.index(item.answer),
                en=item.explanation_en, mondai=mondai, audio=item.id, script=item.script,
                voices=list(item.voices), source={"key": f"listening:{item.id}", "prompt": item.prompt},
            ))
    return out


# --- zapis testów ---


@dataclass
class Exam:
    id: str
    level: str
    created_at: datetime
    questions: list[ExamQuestion]
    answers: list[int | None] | None = None
    finished_at: datetime | None = None

    @property
    def finished(self) -> bool:
        return self.answers is not None

    @property
    def score(self) -> int:
        return sum(1 for q, a in zip(self.questions, self.answers or []) if a == q.correct)

    def by_section(self) -> list[tuple[str, int, int]]:
        """[(sekcja, dobrze, wszystkich)] w kolejności sekcji."""
        out = []
        for key in SECTIONS:
            pairs = [(q, a) for q, a in zip(self.questions, self.answers or [None] * len(self.questions))
                     if q.section == key]
            if pairs:
                out.append((key, sum(1 for q, a in pairs if a == q.correct), len(pairs)))
        return out

    @property
    def duration_minutes(self) -> int | None:
        if not self.finished_at:
            return None
        return max(1, round((self.finished_at - self.created_at).total_seconds() / 60))


SCHEMA = """
CREATE TABLE IF NOT EXISTS exams (
    id TEXT PRIMARY KEY,
    level TEXT NOT NULL,
    created_at TEXT NOT NULL,
    finished_at TEXT,
    questions TEXT NOT NULL,
    answers TEXT
);
CREATE INDEX IF NOT EXISTS idx_exams_created ON exams(created_at);

CREATE TABLE IF NOT EXISTS reported (
    key TEXT PRIMARY KEY,
    reported_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS official_results (
    id TEXT PRIMARY KEY,
    volume TEXT NOT NULL,
    level TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    answers TEXT NOT NULL,
    scores TEXT NOT NULL
);
"""


class ExamStore:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def create(self, level: str, questions: list[ExamQuestion]) -> str:
        exam_id = uuid.uuid4().hex[:12]
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO exams (id, level, created_at, questions) VALUES (?, ?, ?, ?)",
                (exam_id, level, _now().isoformat(),
                 json.dumps([asdict(q) for q in questions], ensure_ascii=False)),
            )
        return exam_id

    def get(self, exam_id: str) -> Exam | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM exams WHERE id = ?", (exam_id,)).fetchone()
        return _exam(row) if row else None

    def finish(self, exam_id: str, answers: list[int | None]) -> None:
        with self._conn() as conn:
            conn.execute(
                "UPDATE exams SET answers = ?, finished_at = ? WHERE id = ? AND answers IS NULL",
                (json.dumps(answers), _now().isoformat(), exam_id),
            )

    def report(self, key: str) -> None:
        """Zgłoszone pytanie (niejednoznaczne, złe zdanie) - nie wróci w kolejnych testach."""
        with self._conn() as conn:
            conn.execute("INSERT OR IGNORE INTO reported (key, reported_at) VALUES (?, ?)",
                         (key, _now().isoformat()))

    def reported(self) -> set[str]:
        with self._conn() as conn:
            return {row["key"] for row in conn.execute("SELECT key FROM reported")}

    # --- oficjalne arkusze (official_jlpt.py) ---

    def save_official(self, volume: str, level: str, started_at: datetime,
                      answers: dict[str, int | None], scores: list[dict]) -> str:
        result_id = uuid.uuid4().hex[:12]
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO official_results VALUES (?, ?, ?, ?, ?, ?, ?)",
                (result_id, volume, level, started_at.isoformat(), _now().isoformat(),
                 json.dumps(answers), json.dumps(scores, ensure_ascii=False)),
            )
        return result_id

    def get_official(self, result_id: str) -> dict | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM official_results WHERE id = ?", (result_id,)).fetchone()
        return _official(row) if row else None

    def official_history(self, limit: int = 30) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM official_results ORDER BY finished_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [_official(r) for r in rows]

    def history(self, limit: int = 15) -> list[Exam]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM exams WHERE answers IS NOT NULL ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [_exam(r) for r in rows]


def _official(row: sqlite3.Row) -> dict:
    scores = json.loads(row["scores"])
    started, finished = datetime.fromisoformat(row["started_at"]), datetime.fromisoformat(row["finished_at"])
    return {
        "id": row["id"], "volume": row["volume"], "level": row["level"],
        "started_at": started, "finished_at": finished,
        "minutes": max(1, round((finished - started).total_seconds() / 60)),
        "answers": json.loads(row["answers"]), "scores": scores,
        "correct": sum(s["correct"] for s in scores), "total": sum(s["total"] for s in scores),
    }


def _exam(row: sqlite3.Row) -> Exam:
    return Exam(
        id=row["id"],
        level=row["level"],
        created_at=datetime.fromisoformat(row["created_at"]),
        questions=[ExamQuestion(**q) for q in json.loads(row["questions"])],
        answers=json.loads(row["answers"]) if row["answers"] else None,
        finished_at=datetime.fromisoformat(row["finished_at"]) if row["finished_at"] else None,
    )


def _now() -> datetime:
    return datetime.now(timezone.utc)
