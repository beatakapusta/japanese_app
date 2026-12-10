"""Discord bot motywujący do nauki WaniKani.

Użycie:
    python bot.py

Wymaga w .env:
    WANIKANI_API_TOKEN
    DISCORD_BOT_TOKEN
    DISCORD_USER_ID  (twój userid Discord, do DM-ów; tylko ono może używać komend)

Opcjonalnie:
    DISCORD_GUILD_ID         - serwer, na którym rejestrujemy slash commandy (szybciej)
    DAILY_MORNING_HOUR_UTC=8
    DAILY_EVENING_HOUR_UTC=20
"""
from __future__ import annotations

import sys

from japanese_app.console import setup_console
from japanese_app.discord_bot import run_bot


def main() -> int:
    setup_console()
    try:
        run_bot()
    except RuntimeError as exc:
        print(f"\nBlad konfiguracji: {exc}", file=sys.stderr)
        print("Sprawdź README.md, sekcja 'Discord bot'.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nZatrzymano bota.")
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
