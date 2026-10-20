"""CLI: importuje punkty gramatyki z Bunpro i tlumaczy je na polski przez DeepL.

Przyklady:
  python import_grammar.py --levels N5
  python import_grammar.py --levels N5,N4,N3,N2,N1 --details --limit 5
  python import_grammar.py --dry-run --levels N4

Domyslnie ZAPISUJE do data/grammar/{level}.json mergujac z istniejacymi
punktami po polu `id`. Twoje recznie dodane punkty zostaja zachowane.

Uwaga: pobieramy publiczne strony Bunpro do uzytku wlasnego (offline notatnik).
'--details' dociaga strukture, objasnienie i do 8 zdan przykladowych na punkt.
"""
from __future__ import annotations

import argparse
import logging
import sys

from japanese_app.config import CACHE_DIR, GRAMMAR_DIR, JLPT_LEVELS, load_config
from japanese_app.grammar_importer import (
    BunproImporter,
    collect_points,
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
            f"Brak prawidlowych poziomow w '{value}'. Dozwolone: {', '.join(JLPT_LEVELS)}"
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
        help="Poziomy do zaimportowania (domyslnie: wszystkie). Np. N5,N4",
    )
    p.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Ogranicz liczbe punktow na poziom (do testow).",
    )
    p.add_argument(
        "--details",
        action="store_true",
        help="Pobierz tez strone szczegolow kazdego punktu (~1s/req, +tlumaczenie).",
    )
    p.add_argument(
        "--no-translate",
        action="store_true",
        help="Nie tlumacz - tylko zaciagnij angielskie opisy.",
    )
    p.add_argument(
        "--overwrite",
        action="store_true",
        help="Nadpisz istniejace punkty w JSON-ach (domyslnie: zachowuje Twoje wpisy).",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Nie zapisuj plikow, pokaz tylko podsumowanie.",
    )
    p.add_argument(
        "--delay",
        type=float,
        default=1.0,
        help="Sekundy miedzy zapytaniami do Bunpro (domyslnie 1.0).",
    )
    p.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Wlacz logi DEBUG.",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )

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
        print("\nDry-run - nic nie zapisuje. Przyklady:")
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
