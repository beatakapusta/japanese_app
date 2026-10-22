"""Tailwind zbudowany lokalnie (npm run build:css) zamiast skryptu z CDN - szybsze strony."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSS = ROOT / "japanese_app" / "web" / "static" / "css" / "tailwind.css"
TEMPLATES = ROOT / "japanese_app" / "web" / "templates"
# Klasy Tailwinda (po wariantach "md:", "hover:"); haki dla JS i klasy ze style.css pomijamy.
UTILITY_RE = re.compile(
    r"^-?(?:[mp][trblxy]?|w|h|min-w|max-w|min-h|max-h|text|bg|border|rounded|flex|grid|gap|space|col|row|items"
    r"|justify|self|place|font|leading|tracking|shadow|ring|opacity|z|top|left|right|bottom|inset|overflow"
    r"|truncate|line-clamp|whitespace|break|divide|from|via|to|transition|duration|cursor|select|underline"
    r"|decoration|list|shrink|grow|basis|object|aspect|sr|tabular|uppercase|italic|hidden|block|inline"
    r"|sticky|fixed|absolute|relative|outline|scale|translate|animate|pointer|accent)(?:-|$)"
)


def test_pages_use_local_tailwind(client):
    page = client.get("/").get_data(as_text=True)
    assert "cdn.tailwindcss.com" not in page
    assert "/static/css/tailwind.css" in page
    assert client.get("/static/css/tailwind.css").status_code == 200


def test_built_css_has_classes_from_templates():
    """Nowe klasy w szablonach bez przebudowy CSS = brakujące style. Przebuduj: npm run build:css."""
    css = CSS.read_text(encoding="utf-8")
    used = set()
    for html in TEMPLATES.glob("*.html"):
        for attr in re.findall(r'class="([^"{}]*)"', html.read_text(encoding="utf-8")):
            used.update(attr.split())
    tailwind_like = {c for c in used if UTILITY_RE.match(c.split(":")[-1])}

    def escaped(cls):
        return re.sub(r"([:\[\]().%#/])", r"\\\1", cls).replace(",", r"\2c ")

    missing = sorted(c for c in tailwind_like if f".{escaped(c)}" not in css)
    assert not missing, f"Brak w tailwind.css (npm run build:css): {missing[:20]}"
