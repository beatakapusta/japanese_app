"""Uruchamia lokalny serwer Flask aplikacji japanese_app.

Użycie:
    python run.py

Domyślnie startuje na http://127.0.0.1:5000 - można zmienić w .env
(FLASK_HOST, FLASK_PORT).
"""
from __future__ import annotations

import sys
import webbrowser
from threading import Timer

from japanese_app.console import setup_console
from japanese_app.web import create_app


def _open_browser(url: str) -> None:
    try:
        webbrowser.open(url)
    except Exception:  # noqa: BLE001
        pass


def main() -> int:
    setup_console()
    app = create_app()
    cfg = app.config["CFG"]
    url = f"http://{cfg.flask_host}:{cfg.flask_port}/"
    print()
    print("=" * 60)
    print(f"  Twoja nauka japońskiego startuje na {url}")
    if not cfg.translator_enabled:
        print("  (Translator wyłączony - brak tokenów w .env)")
    print("=" * 60)
    print()

    # Snapshoty postępu WaniKani do panelu "Postęp" - co 6 h, póki serwer działa.
    app.config["SNAPSHOTS"].start_ticker()

    if not cfg.flask_debug:
        Timer(1.5, _open_browser, args=(url,)).start()

    app.run(
        host=cfg.flask_host,
        port=cfg.flask_port,
        debug=cfg.flask_debug,
        use_reloader=False,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
