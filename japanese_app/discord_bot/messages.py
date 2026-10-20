"""Pula wiadomosci motywacyjnych po polsku - z japonskimi cytatami."""
from __future__ import annotations

import random

# (PL, JP) - motywujace ciekawostki / przyslowia
QUOTES: list[tuple[str, str]] = [
    ("Upadasz siedem razy, wstajesz osiem.", "七転び八起き (nanakorobi yaoki)"),
    ("Krok po kroku - kamien tez sie kruszy.", "雨垂れ石を穿つ (amadare ishi wo ugatsu)"),
    ("Z malych ziarenek wyrasta wielkie drzewo.", "塵も積もれば山となる (chiri mo tsumoreba yama to naru)"),
    ("Ten kto pyta jest gluptasem przez minute. Ten kto nie pyta - przez cale zycie.", "聞くは一時の恥、聞かぬは一生の恥 (kiku wa ittoki no haji)"),
    ("Wszystko zaczyna sie od pierwszego kroku.", "千里の道も一歩から (senri no michi mo ippo kara)"),
    ("Praktyka czyni mistrza.", "習うより慣れろ (narau yori narero)"),
    ("Czas leci jak strzala.", "光陰矢の如し (kouin ya no gotoshi)"),
    ("Kto walczy, ten moze przegrac. Kto nie walczy, juz przegral.", "do dziela!"),
    ("Jutro to kolejny dzien.", "明日は明日の風が吹く (ashita wa ashita no kaze ga fuku)"),
    ("Nawet droga tysiacleci miala swoj pierwszy krok.", "千里の道も一歩から"),
    ("Zaden zysk bez wysilku.", "苦は楽の種 (ku wa raku no tane)"),
    ("Lepszy maly postep niz brak postepu.", "前進あるのみ"),
    ("Ucz sie od porazek - one ucza wiecej niz sukcesy.", "失敗は成功のもと (shippai wa seikou no moto)"),
    ("Kropla drazy skale - nie sila, lecz wytrwaloscia.", "石の上にも三年 (ishi no ue ni mo san nen)"),
    ("Ganbare! 頑張れ!", "頑張れ"),
]


CONGRATS = [
    "Mistrzowska robota!",
    "Wiedzialam, ze dasz rade!",
    "To rozumiem - prawdziwy ninja!",
    "Imponujace tempo!",
    "Tak trzymaj!",
    "Sugoi! すごい!",
    "Yokkata! よかった!",
]

GENTLE_PUSH = [
    "Recenzje czekaja - lepiej je oczyscic, zanim sie nawarstwa.",
    "Pamietaj: rownomierne tempo lepsze niz sprint co tydzien.",
    "Dzisiaj nie musisz robic wszystkiego - ale cos zrob.",
    "Pieciominutowa sesja recenzji to tez dobra sesja.",
    "Tylko jedna sesja recenzji dziennie - i poziom sam zaczyna pekac.",
]


def random_quote() -> str:
    pl, jp = random.choice(QUOTES)
    return f'"{pl}" — _{jp}_'


def random_congrats() -> str:
    return random.choice(CONGRATS)


def random_push() -> str:
    return random.choice(GENTLE_PUSH)


def contextual_motivation(
    apprentice: int,
    reviews_available: int,
    streak_days: int,
    on_track: bool,
) -> str:
    """Dobiera ton wiadomosci do biezacej sytuacji."""
    if reviews_available > 100:
        return f"{random_push()} (Sterta {reviews_available} recenzji - mozesz rozbic na 2-3 sesje.)"
    if streak_days >= 30:
        return f"30+ dni z rzedu! {random_congrats()} {random_quote()}"
    if streak_days >= 7 and on_track:
        return f"{streak_days} dni streaku - {random_congrats().lower()} {random_quote()}"
    if not on_track:
        return f"{random_push()} {random_quote()}"
    return random_quote()
