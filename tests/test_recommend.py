"""Moj plan: poziom "na teraz" i czytelnosc punktow w obu trybach."""
from japanese_app.grammar import GrammarExample, GrammarPoint
from japanese_app.recommend import (
    MODE_KANJI,
    MODE_SENTENCES,
    LevelCoverage,
    point_readability,
    target_level,
)


class KnownKanji:
    """Minimalny postep WaniKani: znasz tylko podane znaki."""

    loaded = True

    def __init__(self, known: str):
        self.known = set(known)

    def status(self, ch):
        return "known" if ch in self.known else "locked"

    def get(self, ch):
        return None


def point(*sentences) -> GrammarPoint:
    return GrammarPoint(id="t", level="N5", title="t", examples=[GrammarExample(jp=s) for s in sentences])


def coverage(*pcts):
    return [LevelCoverage(level, pct, 100) for level, pct in zip(("N5", "N4", "N3", "N2", "N1"), pcts)]


def test_target_level_is_highest_with_60_percent():
    assert target_level(coverage(100, 70, 20, 5, 1)) == "N4"
    assert target_level(coverage(40, 10, 0, 0, 0)) == "N5"
    assert target_level(coverage(100, 60, 59, 0, 0)) == "N4"


WK = KnownKanji("日本人大学生")


def test_sentence_mode_ready_with_three_readable_sentences():
    r = point_readability(point("日本人", "大学生", "日本", "本猫", "犬猫鳥", "魚"), WK, MODE_SENTENCES)
    assert r.ready and (r.sentences_readable, r.sentences_total) == (3, 6)


def test_sentence_mode_to_learn_comes_from_closest_sentences():
    r = point_readability(point("日本人", "大学生", "本猫", "犬猫鳥"), WK, MODE_SENTENCES)
    assert [m.character for m in r.to_learn] == ["猫"]  # brakuje 1 zdania
    r = point_readability(point("日本人", "本猫", "犬猫鳥"), WK, MODE_SENTENCES)
    assert sorted(m.character for m in r.to_learn) == sorted("猫犬鳥")  # brakuje 2 zdan


def test_kanji_mode_needs_80_percent():
    r = point_readability(point("日本人", "大学生", "日本", "本猫", "犬猫鳥", "魚"), WK, MODE_KANJI)
    assert r.pct == 60 and len(r.to_learn) == 2 and not r.ready


def test_point_without_kanji_is_ready_in_both_modes():
    p = point("これはペンです")
    assert point_readability(p, WK, MODE_SENTENCES).ready
    assert point_readability(p, WK, MODE_KANJI).ready
