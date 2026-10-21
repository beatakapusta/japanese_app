"""Oficjalne arkusze ćwiczeniowe JLPT (日本語能力試験 公式問題集) z jlpt.jp.

Dwa tomy (2012 i 2018) dla N5-N1: zeszyty z zadaniami (PDF), nagrania do słuchania (MP3)
i klucz odpowiedzi (正答表, PDF). Pliki pobieramy na żądanie do data/cache/jlpt_official/
- tylko do użytku własnego (warunki strony jlpt.jp; nagrania zawierają utwory osób
trzecich), nie trafiają do repozytorium. Klucz odpowiedzi czytamy z PDF-a, żeby
aplikacja sama policzyła wynik z karty odpowiedzi.
"""
from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path

import requests

BASE_URL = "https://www.jlpt.jp/samples"
VOLUMES = {"2012": "Tom 1 (2012)", "2018": "Tom 2 (2018)"}
LEVELS = ("N5", "N4", "N3", "N2", "N1")
# Zeszyty PDF: V - słownictwo, G - gramatyka, R - czytanie, L - słuchanie (+ skrypt nagrań).
BOOKLETS = {"V": "文字・語彙", "G": "文法", "R": "読解", "L": "聴解", "script": "スクリプト (transkrypcja)"}
LISTENING_PARTS = {"N5": 4, "N4": 4, "N3": 5, "N2": 5, "N1": 5}
SOURCE_PAGE = "https://www.jlpt.jp/e/samples/sampleindex.html"

_FULLWIDTH = str.maketrans("０１２３４５６７８９（）", "0123456789()")
_MONDAI_RE = re.compile(r"^問題\s*(\d+)\s*(.*)$")
_TOKEN_RE = re.compile(r"^(?:例|\d+(?:-\d+)?)$")
_ANSWERS_RE = re.compile(r"^[1-4](?:\s+[1-4])*$")


class OfficialUnavailable(RuntimeError):
    """Nie da się pobrać plików z jlpt.jp."""


@dataclass
class AnswerKey:
    """Klucz odpowiedzi: części językowe (numeracja ciągła) i słuchanie (もんだい od 例).

    Pytanie to para (numer, odpowiedź 1-4); odpowiedź None - nie dało się jej odczytać
    z PDF-a (takie pytanie nie liczy się do wyniku).
    """

    papers: list[list[dict]] = field(default_factory=list)  # [[{"label", "questions": [(nr, odp)]}]]
    listening: list[dict] = field(default_factory=list)  # [{"label", "questions": [(nr, odp)]}]

    def to_json(self) -> dict:
        return {"papers": self.papers, "listening": self.listening}


@dataclass
class _Group:
    label: str
    numbers: list[str]
    answers: list[int | None]
    listening_page: bool

    @property
    def start(self) -> int | None:
        return None if self.numbers[0] == "例" else int(self.numbers[0].split("-")[0])

    @property
    def end(self) -> int:
        return int(self.numbers[-1].split("-")[0])


def _num_tokens(text: str) -> list[str] | None:
    """"例 1 2 3" / "1 2 3(1) (2)" -> ["例", "1", "2"] / ["1", "2", "3-1", "3-2"]; None - to nie numery."""
    text = re.sub(r"(\d+)\((\d+)\)", r"\1-\2", text)
    out: list[str] = []
    for tok in text.split():
        sub = re.fullmatch(r"\((\d+)\)", tok)
        if sub and out and "-" in out[-1]:
            tok = f"{out[-1].split('-')[0]}-{sub.group(1)}"
        if not _TOKEN_RE.match(tok):
            return None
        out.append(tok)
    return out or None


def _groups(pages: list[str]) -> list[_Group]:
    groups: list[_Group] = []
    for page in pages:
        lines = [ln.translate(_FULLWIDTH).strip() for ln in page.splitlines()]
        listening_page = any(ln.startswith("●聴") for ln in lines)
        label, nums, from_label, sub = "", None, False, 0

        def unanswered() -> None:
            # numery podane w wierszu 問題 bez odpowiedzi pod spodem (zgubione w PDF);
            # osobne wiersze z samymi liczbami to zwykle numery stron - pomijamy
            if nums and from_label:
                groups.append(_Group(label, nums, [None] * len(nums), listening_page))

        for ln in lines:
            m = _MONDAI_RE.match(ln)
            if m:
                tokens = _num_tokens(m.group(2)) if m.group(2) else []
                if tokens is not None:
                    unanswered()
                    label, nums, from_label, sub = f"問題{m.group(1)}", tokens or None, bool(tokens), 0
                    continue
            if ln.startswith("質問"):  # N1/N2 問題5: ostatnie pytanie ma kilka 質問
                sub = len(re.findall(r"質問\s*\d", ln))
                continue
            if nums and _ANSWERS_RE.match(ln):
                answers = [int(a) for a in ln.split()]
                numbers = list(nums)
                if sub and len(answers) == len(numbers) - 1 + sub:
                    last = numbers.pop()
                    numbers += [f"{last}-{k}" for k in range(1, sub + 1)]
                if len(answers) == len(numbers):
                    groups.append(_Group(label, numbers, answers, listening_page))
                nums, from_label, sub = None, False, 0
                continue
            tokens = _num_tokens(ln) if label else None
            if tokens:
                unanswered()
                nums, from_label = tokens, False  # kolejny wiersz numerów tego samego もんだい
        unanswered()
    return groups


def parse_answer_key(pages: list[str]) -> AnswerKey:
    """正答表 z tekstu stron PDF: grupy "問題 N <numery>" + wiersz odpowiedzi 1-4.

    Kolejność tekstu w PDF bywa pomieszana (np. koniec części językowej po słuchaniu,
    問題4 przed 問題1), więc o przynależności decyduje numeracja: część językowa ma
    numery ciągłe od 1 - grupy dokładamy w kilku przejściach, aż wszystkie pasują;
    słuchanie zaczyna każde もんだい od "例" (albo od 1 na stronie 聴解).
    """
    key = AnswerKey()
    last: list[int] = []  # ostatni numer w każdej części językowej
    pending = _groups(pages)
    progress = True
    while pending and progress:
        progress = False
        for g in list(pending):
            questions = list(zip(g.numbers, g.answers))
            paper = None if g.start is None else next((i for i, n in enumerate(last) if n + 1 == g.start), None)
            if paper is not None:
                _add(key.papers[paper], g.label, questions)
                last[paper] = g.end
            elif g.start is None or (g.listening_page and g.start == 1):
                _add(key.listening, g.label, questions)
            elif g.start == 1:
                key.papers.append([])
                last.append(0)
                _add(key.papers[-1], g.label, questions)
                last[-1] = g.end
            else:
                continue  # może pasuje dalej - w następnym przejściu
            pending.remove(g)
            progress = True
    for paper in key.papers:
        paper.sort(key=lambda m: int(m["questions"][0][0].split("-")[0]))
    return key


def _add(target: list[dict], label: str, questions: list) -> None:
    if target and target[-1]["label"] == label:
        target[-1]["questions"].extend(questions)
    else:
        target.append({"label": label, "questions": questions})


@dataclass(frozen=True)
class Workbook:
    volume: str
    level: str

    @property
    def name(self) -> str:
        return f"{self.level} · {VOLUMES[self.volume]}"

    def pdf_url(self, part: str) -> str:
        return f"{BASE_URL}/sample{self.volume}/pdf/{self.level}{part}.pdf"

    def mp3_url(self, n: int) -> str:
        # Tom 1: nagrania もんだい2 leżą w folderze sample2017
        folder = "sample2017" if self.volume == "2012" and n == 2 else f"sample{self.volume}"
        return f"{BASE_URL}/{folder}/mp3/{self.level}Q{n}.mp3"

    def files(self) -> dict[str, str]:
        """{nazwa pliku lokalnie: adres na jlpt.jp}."""
        out = {f"{part}.pdf": self.pdf_url(part) for part in ("V", "G", "R", "L", "script", "answer")}
        out.update({f"Q{n}.mp3": self.mp3_url(n) for n in range(1, LISTENING_PARTS[self.level] + 1)})
        return out


class OfficialWorkbooks:
    def __init__(self, cache_dir: Path, timeout: float = 60.0):
        self._dir = cache_dir / "jlpt_official"
        self._timeout = timeout
        self._lock = threading.Lock()
        self._downloading: set[tuple[str, str]] = set()
        self.errors: dict[tuple[str, str], str] = {}

    def folder(self, wb: Workbook) -> Path:
        return self._dir / wb.volume / wb.level

    def ready(self, wb: Workbook) -> bool:
        return (self.folder(wb) / "answer_key.json").exists() and all(
            (self.folder(wb) / name).exists() for name in wb.files())

    def downloading(self, wb: Workbook) -> bool:
        return (wb.volume, wb.level) in self._downloading

    def download_async(self, wb: Workbook) -> bool:
        with self._lock:
            if (wb.volume, wb.level) in self._downloading:
                return False
            self._downloading.add((wb.volume, wb.level))
        self.errors.pop((wb.volume, wb.level), None)
        threading.Thread(target=self._download, args=(wb,), daemon=True, name="jlpt-official").start()
        return True

    def download(self, wb: Workbook) -> None:
        """Pobiera brakujące pliki i czyta klucz odpowiedzi. OfficialUnavailable przy błędzie."""
        folder = self.folder(wb)
        folder.mkdir(parents=True, exist_ok=True)
        for name, url in wb.files().items():
            path = folder / name
            if path.exists():
                continue
            try:
                resp = requests.get(url, timeout=self._timeout)
                resp.raise_for_status()
            except requests.RequestException as exc:
                raise OfficialUnavailable(f"Nie udało się pobrać {name} z jlpt.jp: {exc}") from exc
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_bytes(resp.content)
            tmp.replace(path)
        key = parse_answer_key(_pdf_pages(folder / "answer.pdf"))
        if not key.papers or not key.listening:
            raise OfficialUnavailable("Nie udało się odczytać klucza odpowiedzi (正答表) z PDF-a.")
        (folder / "answer_key.json").write_text(json.dumps(key.to_json(), ensure_ascii=False), encoding="utf-8")

    def _download(self, wb: Workbook) -> None:
        try:
            self.download(wb)
        except Exception as exc:  # noqa: BLE001
            self.errors[(wb.volume, wb.level)] = str(exc)
        finally:
            self._downloading.discard((wb.volume, wb.level))

    def answer_key(self, wb: Workbook) -> AnswerKey | None:
        try:
            raw = json.loads((self.folder(wb) / "answer_key.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return AnswerKey(
            papers=[[{"label": m["label"], "questions": [tuple(q) for q in m["questions"]]} for m in paper]
                    for paper in raw["papers"]],
            listening=[{"label": m["label"], "questions": [tuple(q) for q in m["questions"]]}
                       for m in raw["listening"]],
        )

    def file(self, wb: Workbook, name: str) -> Path | None:
        """Lokalny plik arkusza (tylko z listy plików tego arkusza)."""
        if name not in wb.files():
            return None
        path = self.folder(wb) / name
        return path if path.exists() else None


def _pdf_pages(path: Path) -> list[str]:
    from pypdf import PdfReader  # import tu - aplikacja działa bez pypdf, dopóki nie pobierzesz arkusza

    return [page.extract_text() or "" for page in PdfReader(path).pages]


# --- części arkusza: zeszyty PDF + もんだい z kluczem odpowiedzi ---


@dataclass
class Part:
    key: str  # nazwa pól formularza: "p0", "p1", "listening"
    name: str
    booklets: list[str]  # zeszyty PDF tej części (V, G, R, L)
    mondai: list[dict]  # [{"label", "questions": [(nr, odp)], "audio": "Q1.mp3" | None}]

    def fields(self) -> list[tuple[str, str, int | None]]:
        """[(pole formularza, numer pytania, poprawna odpowiedź)] - bez przykładów 例.

        W polu jest też もんだい - w słuchaniu każde もんだい numeruje pytania od 1.
        """
        return [(field_name(self.key, m["label"], nr), nr, answer)
                for m in self.mondai for nr, answer in m["questions"] if nr != "例"]


def field_name(part_key: str, label: str, nr: str) -> str:
    return f"{part_key}:{label}:{nr}"


def parts(key: AnswerKey, level: str) -> list[Part]:
    """Części jak na karcie odpowiedzi. N3-N5: 文字・語彙 osobno od 文法・読解
    (słownictwo ma mniej もんだい), N1-N2: jedna część językowa; na końcu 聴解."""
    papers = sorted(key.papers, key=len)
    if len(papers) == 2:
        named = [("言語知識（文字・語彙）", ["V"]), ("言語知識（文法）・読解", ["G", "R"])]
    else:
        named = [("言語知識（文字・語彙・文法）・読解", ["V", "G", "R"])]
    out = [Part(f"p{i}", name, booklets, [dict(m, audio=None) for m in paper])
           for i, ((name, booklets), paper) in enumerate(zip(named, papers))]
    listening = [dict(m, audio=f"Q{i + 1}.mp3" if i < LISTENING_PARTS[level] else None)
                 for i, m in enumerate(key.listening)]
    out.append(Part("listening", "聴解", ["L"], listening))
    return out


def score(sheet: list[Part], answers: dict[str, int | None]) -> list[dict]:
    """Wynik każdej części: [{"key", "name", "correct", "total"}] (bez pytań bez klucza)."""
    out = []
    for part in sheet:
        scored = [(f, a) for f, _, a in part.fields() if a is not None]
        out.append({"key": part.key, "name": part.name, "total": len(scored),
                    "correct": sum(1 for f, a in scored if answers.get(f) == a)})
    return out
