"""Pula wiadomosci motywacyjnych po polsku - z japonskimi cytatami."""
from __future__ import annotations

import random

# (PL, JP) - motywujace ciekawostki / przyslowia
QUOTES: list[tuple[str, str]] = [
    ("Upadasz siedem razy, wstajesz osiem.", "七転び八起き (nanakorobi yaoki)"),
    ("Krok po kroku - kamień też się kruszy.", "雨垂れ石を穿つ (amadare ishi wo ugatsu)"),
    ("Z małych ziarenek wyrasta wielkie drzewo.", "塵も積もれば山となる (chiri mo tsumoreba yama to naru)"),
    ("Ten kto pyta jest głuptasem przez minutę. Ten kto nie pyta - przez całe życie.", "聞くは一時の恥、聞かぬは一生の恥 (kiku wa ittoki no haji)"),
    ("Wszystko zaczyna się od pierwszego kroku.", "千里の道も一歩から (senri no michi mo ippo kara)"),
    ("Praktyka czyni mistrza.", "習うより慣れろ (narau yori narero)"),
    ("Czas leci jak strzała.", "光陰矢の如し (kouin ya no gotoshi)"),
    ("Kto walczy, ten może przegrać. Kto nie walczy, już przegrał.", "do dzieła!"),
    ("Jutro to kolejny dzień.", "明日は明日の風が吹く (ashita wa ashita no kaze ga fuku)"),
    ("Nawet droga tysiącleci miała swój pierwszy krok.", "千里の道も一歩から"),
    ("Żaden zysk bez wysiłku.", "苦は楽の種 (ku wa raku no tane)"),
    ("Lepszy mały postęp niż brak postępu.", "前進あるのみ"),
    ("Ucz się od porażek - one uczą więcej niż sukcesy.", "失敗は成功のもと (shippai wa seikou no moto)"),
    ("Kropla drąży skałę - nie siłą, lecz wytrwałością.", "石の上にも三年 (ishi no ue ni mo san nen)"),
    ("Ganbare! 頑張れ!", "頑張れ"),
]


CONGRATS = [
    "Mistrzowska robota!",
    "Wiedziałam, że dasz radę!",
    "To rozumiem - prawdziwy ninja!",
    "Imponujące tempo!",
    "Tak trzymaj!",
    "Sugoi! すごい!",
    "Yokkata! よかった!",
]

GENTLE_PUSH = [
    "Recenzje czekają - lepiej je oczyścić, zanim się nawarstwią.",
    "Pamiętaj: równomierne tempo lepsze niż sprint co tydzień.",
    "Dzisiaj nie musisz robić wszystkiego - ale coś zrób.",
    "Pięciominutowa sesja recenzji to też dobra sesja.",
    "Tylko jedna sesja recenzji dziennie - i poziom sam zaczyna pękać.",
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
        return f"{random_push()} (Sterta {reviews_available} recenzji - możesz rozbić na 2-3 sesje.)"
    if streak_days >= 30:
        return f"30+ dni z rzędu! {random_congrats()} {random_quote()}"
    if streak_days >= 7 and on_track:
        return f"{streak_days} dni streaku - {random_congrats().lower()} {random_quote()}"
    if not on_track:
        return f"{random_push()} {random_quote()}"
    return random_quote()
