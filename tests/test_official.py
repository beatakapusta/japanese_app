"""Oficjalne arkusze JLPT: klucz odpowiedzi z PDF, karta odpowiedzi, wynik (bez sieci).

Teksty kluczy są sztuczne, ale z tymi samymi dziwactwami co prawdziwe PDF-y z jlpt.jp.
"""
import json

import pytest
import requests

from japanese_app.official_jlpt import (
    OfficialUnavailable,
    OfficialWorkbooks,
    Workbook,
    parse_answer_key,
    parts,
    score,
)

# Strona 1: 問題4 słownictwa przed 問題1 (jak w PDF), zawinięty wiersz numerów, druga część od 1.
PAGE_1 = """正
せい
●言
問題 3 9 10 11
2 1 3
問題 1 1 2 3 4 5
3 4 1 2 4
6 7 8
1 1 2
問題 1 1 2 3
4 4 1
52
52
正答表"""
# Strona 2: słuchanie (pełnoszerokie cyfry, 例, 質問) i dopiero potem koniec części językowej.
PAGE_2 = """●聴
ちょう
問題１ 例 1 2 3
３ １ ２ ４
問題２ 例 1 2
２ ３ １
問題 3 1 2 3(1) (2)
２ ２ １ ２
問題 2 4 5
2 3
問題 3 6
正答表"""


def test_parse_answer_key_handles_pdf_quirks():
    key = parse_answer_key([PAGE_1, PAGE_2])
    first, second = key.papers
    assert [m["label"] for m in first] == ["問題1", "問題3"]  # 問題3 dołożone, choć było pierwsze
    assert [n for m in first for n, _ in m["questions"]] == [str(n) for n in range(1, 12)]
    assert dict(first[0]["questions"])["7"] == 1
    assert [m["label"] for m in second] == ["問題1", "問題2", "問題3"]  # koniec po słuchaniu
    assert second[-1]["questions"] == [("6", None)]  # odpowiedź zgubiona w PDF
    assert [m["label"] for m in key.listening] == ["問題1", "問題2", "問題3"]
    assert key.listening[0]["questions"][0] == ("例", 3)
    assert [n for n, _ in key.listening[2]["questions"]] == ["1", "2", "3-1", "3-2"]


def test_parts_name_papers_and_map_audio():
    key = parse_answer_key([PAGE_1, PAGE_2])
    sheet = parts(key, "N5")
    assert [p.name for p in sheet] == ["言語知識（文字・語彙）", "言語知識（文法）・読解", "聴解"]
    assert sheet[0].booklets == ["V"] and sheet[1].booklets == ["G", "R"]
    assert [m["audio"] for m in sheet[2].mondai] == ["Q1.mp3", "Q2.mp3", "Q3.mp3"]
    assert not any(nr == "例" for _, nr, _ in sheet[2].fields())  # przykłady nie są pytaniami

    one_paper = parse_answer_key(["問題 1 1 2\n1 2", "●聴\n問題 1 例 1\n1 2"])
    assert [p.name for p in parts(one_paper, "N1")] == ["言語知識（文字・語彙・文法）・読解", "聴解"]


def test_score_skips_questions_without_key():
    sheet = parts(parse_answer_key([PAGE_1, PAGE_2]), "N5")
    answers = {"p0:問題1:1": 3, "p0:問題1:2": 1, "p1:問題3:6": 4,
               "listening:問題1:1": 1, "listening:問題3:1": 2}  # ten sam numer w dwóch もんだい
    result = {s["key"]: (s["correct"], s["total"]) for s in score(sheet, answers)}
    assert result["p0"] == (1, 11)
    assert result["p1"] == (0, 5)  # pytanie 6 bez klucza się nie liczy
    assert result["listening"] == (2, 9)


def test_workbook_urls():
    wb = Workbook("2012", "N4")
    files = wb.files()
    assert files["V.pdf"] == "https://www.jlpt.jp/samples/sample2012/pdf/N4V.pdf"
    assert files["Q2.mp3"] == "https://www.jlpt.jp/samples/sample2017/mp3/N4Q2.mp3"  # tak jest na jlpt.jp
    assert "Q5.mp3" not in files  # N4 ma 4 もんだい w słuchaniu
    assert "Q5.mp3" in Workbook("2018", "N2").files()


def test_download_error_without_network(tmp_path, monkeypatch):
    def offline(*args, **kwargs):
        raise requests.ConnectionError("brak sieci")

    monkeypatch.setattr(requests, "get", offline)
    with pytest.raises(OfficialUnavailable, match="Nie udało się pobrać"):
        OfficialWorkbooks(tmp_path).download(Workbook("2018", "N5"))


@pytest.fixture
def ready_workbook(app):
    """Arkusz N5 2018 "pobrany": pliki-atrapy i klucz odpowiedzi w cache aplikacji."""
    books: OfficialWorkbooks = app.config["OFFICIAL"]
    wb = Workbook("2018", "N5")
    folder = books.folder(wb)
    folder.mkdir(parents=True)
    for name in wb.files():
        (folder / name).write_bytes(b"%PDF-fake" if name.endswith(".pdf") else b"ID3fake")
    key = parse_answer_key([PAGE_1, PAGE_2])
    (folder / "answer_key.json").write_text(json.dumps(key.to_json(), ensure_ascii=False), encoding="utf-8")
    return wb


def test_official_pages(client, ready_workbook):
    listing = client.get("/testy/oficjalne").get_data(as_text=True)
    assert "Rozwiąż" in listing and "Pobierz" in listing  # ten gotowy, reszta do pobrania

    sheet = client.get("/testy/oficjalne/2018/N5").get_data(as_text=True)
    assert "言語知識（文字・語彙）" in sheet and 'name="p0:問題1:1"' in sheet
    assert 'name="listening:問題3:1"' in sheet and 'name="listening:問題1:1"' in sheet
    assert "/testy/oficjalne/2018/N5/plik/Q1.mp3" in sheet and "brak w kluczu" in sheet

    resp = client.post("/testy/oficjalne/2018/N5", data={
        "started_at": "2026-10-21T10:00:00+00:00", "p0:問題1:1": "3", "p0:問題1:2": "4",
        "listening:問題1:1": "1"})
    assert resp.status_code == 302
    result = client.get(resp.headers["Location"]).get_data(as_text=True)
    assert "3/25" in result  # 2 dobrze w słownictwie + 1 w słuchaniu, z 11 + 5 + 9 pytań
    assert "Twoje wyniki" in client.get("/testy/oficjalne").get_data(as_text=True)


def test_official_files_are_restricted(client, ready_workbook):
    pdf = client.get("/testy/oficjalne/2018/N5/plik/V.pdf")
    assert pdf.status_code == 200 and pdf.mimetype == "application/pdf"
    assert client.get("/testy/oficjalne/2018/N5/plik/answer_key.json").status_code == 404
    assert client.get("/testy/oficjalne/2018/N5/plik/..%2F..%2Fsecret").status_code == 404
    assert client.get("/testy/oficjalne/1999/N5").status_code == 404
    assert client.get("/testy/oficjalne/2012/N3").status_code == 302  # niepobrany - z powrotem do listy


def test_exams_page_links_to_official(client):
    assert 'href="/testy/oficjalne"' in client.get("/testy").get_data(as_text=True)
