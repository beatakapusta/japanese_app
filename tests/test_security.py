"""Apka nie ma logowania, więc chronimy ją przed obcymi stronami otwartymi w tej samej przeglądarce."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from japanese_app.discord_bot.runner import WaniKaniBot


@pytest.fixture
def import_jobs(app, monkeypatch):
    """Zlecenia importu gramatyki - POST, który naprawdę coś uruchamia."""
    jobs = []

    def submit(**kwargs):
        jobs.append(kwargs)
        return SimpleNamespace(id="zlecenie")

    monkeypatch.setattr(app.config["GRAMMAR_RUNNER"], "submit", submit)
    return jobs


@pytest.mark.parametrize("headers", [
    {"Origin": "https://evil.example"},
    {"Origin": "null"},  # ramka z sandbox albo strona z data:
    {"Origin": "http://localhost:9999"},  # inny program na tym komputerze
    {"Origin": "http://localhost", "Sec-Fetch-Site": "cross-site"},
    {"Sec-Fetch-Site": "cross-site"},
    {"Sec-Fetch-Site": "same-site"},
])
def test_post_from_foreign_page_starts_nothing(client, import_jobs, headers):
    response = client.post("/grammar/import", headers=headers)

    assert response.status_code == 403
    assert import_jobs == []


@pytest.mark.parametrize("headers", [
    {"Origin": "http://localhost"},
    {"Origin": "http://localhost", "Sec-Fetch-Site": "same-origin"},
    {"Sec-Fetch-Site": "same-origin"},
    {},  # bez nagłówków przeglądarki: curl, skrypt na tym komputerze
])
def test_post_from_own_page_works(client, import_jobs, headers):
    response = client.post("/grammar/import", headers=headers)

    assert response.status_code == 302
    assert len(import_jobs) == 1


@pytest.mark.parametrize("host", ["evil.example", "evil.example:5000", "localhost.evil.example"])
def test_page_refuses_foreign_host(client, host):
    """DNS rebinding: obca domena wskazuje na 127.0.0.1, żeby czytać strony apki."""
    assert client.get("/", headers={"Host": host}).status_code == 400


@pytest.mark.parametrize("host", ["127.0.0.1:5000", "localhost:5000", "localhost"])
def test_page_opens_on_local_host(client, host):
    assert client.get("/", headers={"Host": host}).status_code == 200


@pytest.mark.parametrize("target", [
    "/\t/evil.example",  # tabulator znika z adresu i zostaje //evil.example
    "/\n/evil.example",
    "/\r/evil.example",
    "//evil.example",
    "/\\evil.example",
    "https://evil.example",
])
def test_return_address_never_leaves_the_app(client, target):
    response = client.post("/sprawdzone/usun", data={"text": "水", "next": target})

    assert response.status_code == 302
    assert response.headers["Location"] == "/"


@pytest.mark.parametrize("target", ["/", "/plan", "/search?q=mizu"])
def test_return_address_inside_the_app_is_kept(client, target):
    response = client.post("/sprawdzone/usun", data={"text": "水", "next": target})

    assert response.headers["Location"] == target


def test_pages_are_protected_by_headers(client):
    headers = client.get("/").headers

    policy = headers["Content-Security-Policy"]
    assert "frame-ancestors 'self'" in policy  # arkusze JLPT osadzają własne PDF-y w ramce
    assert "form-action 'self'" in policy
    assert "base-uri 'self'" in policy
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Referrer-Policy"] == "same-origin"


def _bot(owner_id: int) -> WaniKaniBot:
    return WaniKaniBot(wk=None, store=None, owner_user_id=owner_id, guild_id=None)


def _interaction(bot: WaniKaniBot, user_id: int) -> SimpleNamespace:
    sent = []

    async def send_message(content, ephemeral=False):
        sent.append((content, ephemeral))

    return SimpleNamespace(client=bot, user=SimpleNamespace(id=user_id), sent=sent,
                           response=SimpleNamespace(send_message=send_message))


def test_bot_answers_its_owner():
    bot = _bot(owner_id=111)
    interaction = _interaction(bot, 111)

    assert asyncio.run(bot.tree.interaction_check(interaction)) is True
    assert interaction.sent == []


def test_bot_refuses_a_stranger_in_a_private_reply():
    bot = _bot(owner_id=111)
    interaction = _interaction(bot, 222)

    assert asyncio.run(bot.tree.interaction_check(interaction)) is False
    assert len(interaction.sent) == 1
    assert interaction.sent[0][1] is True
