"""CLI: importuje punkty gramatyki z Bunpro i tłumaczy je na polski przez DeepL.

Przykłady:
  python import_grammar.py --levels N5
  python import_grammar.py --levels N5,N4,N3,N2,N1 --details --limit 5
  python import_grammar.py --dry-run --levels N4
  python import_grammar.py --uzupelnij            # dociąga szczegóły do już zaimportowanych

Zapisuje do data/grammar/imported/{level}.json (git ten folder pomija),
mergując po polu `id`. Twoje własne punkty w data/grammar/ zostają nietknięte.

Uwaga: pobieramy publiczne strony Bunpro do użytku własnego (offline notatnik).
'--details' dociąga strukturę, objaśnienie i do 8 zdań przykładowych na punkt
(tłumaczone dopiero przy otwarciu punktu w aplikacji).
"""
from __future__ import annotations

import argparse
import logging
import sys

from japanese_app.console import setup_console
from japanese_app.config import CACHE_DIR, GRAMMAR_DIR, JLPT_LEVELS, load_config
from japanese_app.grammar_importer import (
    BunproImporter,
    collect_points,
    enrich_grammar_files,
    merge_into_grammar_files,
)
from japanese_app.translator.deepl_client import build_deepl


def parse_levels(value: str) -> list[str]:
    raw = value.strip().lower()
    if raw in ("all", ""):
        return list(JLPT_LEVELS)
    out: list[str] = []
    for part in value.split(","):
        p = part.strip().upper()
        if p and p in JLPT_LEVELS:
            out.append(p)
    if not out:
        raise argparse.ArgumentTypeError(
            f"Brak prawidłowych poziomów w '{value}'. Dozwolone: {', '.join(JLPT_LEVELS)}"
        )
    return out


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Importuj punkty gramatyki Bunpro -> data/grammar/*.json",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument(
        "--levels",
        type=parse_levels,
        default=list(JLPT_LEVELS),
        help="Poziomy do zaimportowania (domyślnie: wszystkie). Np. N5,N4",
    )
    p.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Ogranicz liczbę punktów na poziom (do testów).",
    )
    p.add_argument(
        "--details",
        action="store_true",
        help="Pobierz też stronę szczegółów każdego punktu (~1s/req).",
    )
    p.add_argument(
        "--no-translate",
        action="store_true",
        help="Nie tłumacz - tylko zaciągnij angielskie opisy.",
    )
    p.add_argument(
        "--overwrite",
        action="store_true",
        help="Odśwież już zaimportowane punkty (domyślnie: dodaje tylko nowe).",
    )
    p.add_argument(
        "--uzupelnij",
        action="store_true",
        help="Do już zaimportowanych punktów dopisz szczegóły (część mowy, rejestr), uwagi, "
             "podobne punkty, materiały i nagrania zdań. Znaczeń i tłumaczeń nie zmienia (~1s/punkt).",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Nie zapisuj plików, pokaż tylko podsumowanie.",
    )
    p.add_argument(
        "--delay",
        type=float,
        default=1.0,
        help="Sekundy między zapytaniami do Bunpro (domyślnie 1.0).",
    )
    p.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Włącz logi DEBUG.",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    setup_console()
    args = build_parser().parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )

    if args.uzupelnij:
        stats = enrich_grammar_files(BunproImporter(deepl=None, request_delay_s=args.delay), GRAMMAR_DIR,
                                     args.levels, progress=print)
        print(f"\nUzupełnione: {stats['enriched']}, już były: {stats['skipped']}, błędy: {stats['failed']}")
        return 0

    cfg = load_config()
    deepl = build_deepl(cfg, CACHE_DIR / "deepl_cache.json")
    if not args.no_translate and deepl is None:
        print(
            "Brakuje DEEPL_API_KEY w .env - dodaj klucz albo uruchom z --no-translate.",
            file=sys.stderr,
        )
        return 2

    importer = BunproImporter(deepl=deepl, request_delay_s=args.delay)
    points = collect_points(
        importer,
        args.levels,
        limit=args.limit,
        details=args.details,
        translate=not args.no_translate,
    )

    if args.dry_run:
        print("\nDry-run - nic nie zapisuje. Przykłady:")
        for p in points[:10]:
            print(
                f"  [{p.level}] {p.japanese:>10}  ->  "
                f"{(p.polish_meaning or p.english_meaning)[:80]}"
            )
        return 0

    stats = merge_into_grammar_files(points, GRAMMAR_DIR, overwrite=args.overwrite)
    print(
        f"\nZapisano. Added: {stats['added']}, Updated: {stats['updated']}, "
        f"Kept (already there): {stats['kept']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
