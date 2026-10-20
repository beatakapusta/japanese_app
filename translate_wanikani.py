"""CLI: tlumaczy znaczenia i mnemoniki WaniKani na polski przez DeepL.

To samo co ekran "Translator" w aplikacji webowej, tylko z terminala.

Przyklady:
  python translate_wanikani.py --levels current --dry-run
  python translate_wanikani.py --levels 1-3 --types kanji,vocabulary
  python translate_wanikani.py --levels all
  python translate_wanikani.py --ids 440,441 --no-reading-note
  python translate_wanikani.py --usage        # zuzycie limitu DeepL
"""
from __future__ import annotations

import argparse
import logging
import sys

from japanese_app.config import CACHE_DIR, load_config
from japanese_app.translator import (
    SUBJECT_TYPES,
    WaniKaniClient,
    build_deepl,
    build_pipeline,
    parse_levels,
)


def parse_types(value: str) -> tuple[str, ...]:
    items = tuple(t.strip() for t in value.split(",") if t.strip())
    invalid = [t for t in items if t not in SUBJECT_TYPES]
    if invalid:
        raise argparse.ArgumentTypeError(
            f"Nieznane typy: {invalid}. Dozwolone: {', '.join(SUBJECT_TYPES)}"
        )
    return items


def parse_ids(value: str) -> list[int]:
    return [int(x.strip()) for x in value.split(",") if x.strip()]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Tlumacz znaczenia i mnemoniki WaniKani przez DeepL.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument(
        "--levels",
        default="current",
        help=(
            "Poziomy: '1', '1,3,5', '1-10', 'current' (Twoj aktualny, domyslnie) "
            "albo 'all' (wszystkie - uwaga na limit DeepL)."
        ),
    )
    p.add_argument(
        "--types",
        type=parse_types,
        default=SUBJECT_TYPES,
        help=f"Typy (po przecinku). Domyslnie: {','.join(SUBJECT_TYPES)}.",
    )
    p.add_argument("--ids", type=parse_ids, help="Konkretne ID subject (po przecinku).")
    p.add_argument("--limit", type=int, help="Ogranicz liczbe przetwarzanych obiektow.")
    p.add_argument(
        "--dry-run", action="store_true", help="Tlumacz, ale niczego nie wysylaj na WaniKani."
    )
    p.add_argument(
        "--force",
        action="store_true",
        help="Pomin cache 'applied' i wymus ponowny zapis kazdego elementu.",
    )
    p.add_argument("--no-synonyms", action="store_true", help="Nie aktualizuj user synonyms.")
    p.add_argument("--no-meaning-note", action="store_true", help="Nie aktualizuj meaning_note.")
    p.add_argument("--no-reading-note", action="store_true", help="Nie aktualizuj reading_note.")
    p.add_argument(
        "--mode",
        choices=("replace", "add", "update", "check"),
        default="replace",
        help=(
            "replace=pelna synchronizacja (domyslnie), add=tylko nowe, "
            "update=tylko istniejace, check=podglad bez zapisu."
        ),
    )
    p.add_argument(
        "--synonym-strategy",
        choices=("merge", "replace", "only_if_empty"),
        default="merge",
        help="Co zrobic z istniejacymi synonimami (domyslnie merge - zachowaj swoje).",
    )
    p.add_argument(
        "--note-strategy",
        choices=("replace", "only_if_empty", "append"),
        default="only_if_empty",
        help="Co zrobic z istniejacymi notatkami (domyslnie only_if_empty).",
    )
    p.add_argument("--usage", action="store_true", help="Pokaz zuzycie DeepL i zakoncz.")
    p.add_argument("-v", "--verbose", action="store_true", help="Wlacz logi DEBUG.")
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
    if deepl is None:
        print("Brakuje DEEPL_API_KEY w .env.", file=sys.stderr)
        return 2

    if args.usage:
        usage = deepl.usage()
        print(
            f"DeepL: {usage.get('character_count', 0):,} / "
            f"{usage.get('character_limit', 0):,} znakow w tym okresie rozliczeniowym."
        )
        return 0

    if not cfg.wanikani_token:
        print("Brakuje WANIKANI_API_TOKEN w .env.", file=sys.stderr)
        return 2

    if args.ids:
        levels = None
    elif args.levels.strip().lower() == "current":
        levels = [WaniKaniClient(cfg.wanikani_token).get_user()["level"]]
        print(f"Aktualny poziom WaniKani: {levels[0]}")
    else:
        try:
            levels = parse_levels(args.levels)
        except ValueError as exc:
            print(f"Bledny zapis --levels: {exc}", file=sys.stderr)
            return 2

    pipeline = build_pipeline(cfg.wanikani_token, deepl, CACHE_DIR / "translator")
    pipeline.run(
        types=args.types,
        levels=levels,
        ids=args.ids,
        skip_unchanged=not args.force,
        dry_run=args.dry_run,
        update_synonyms=not args.no_synonyms,
        update_meaning_note=not args.no_meaning_note,
        update_reading_note=not args.no_reading_note,
        limit=args.limit,
        mode=args.mode,
        synonym_strategy=args.synonym_strategy,
        note_strategy=args.note_strategy,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
