"""Klient DeepL API z cachem, kontekstem (od 2024) i obsługą znaczników XML.

WaniKani w mnemonikach używa pseudo-tagów (np. <radical>, <kanji>, <reading>,
<meaning>, <vocabulary>, <ja>). Wysyłamy je do DeepL z tag_handling=xml i listą
tagów, których zawartość ma zostać nietknięta. Uwaga: w <radical>/<kanji>/
<vocabulary>/<meaning> WaniKani trzyma ANGIELSKIE nazwy (np. <kanji>Big</kanji>),
więc muszą być tłumaczone - nietykalne są tylko <ja> i <reading> (japoński).

Kluczowy parametr `context` (DeepL od marca 2024):
    https://developers.deepl.com/docs/api-reference/translate
Pozwala przekazać dodatkowy kontekst, który wpływa na tłumaczenie ale NIE jest
tłumaczony - idealne dla pojedynczych słów typu "Big" -> bez kontekstu DeepL
nie wie czy chodzi o przymiotnik czy rzeczownik, a z kontekstem że to japoński
i-przymiotnik daje dużo lepsze wyniki.
"""
from __future__ import annotations

import random
import threading
import time
from pathlib import Path
from typing import Iterable

import requests

from ..config import Config
from .cache import JsonCache, hash_key

NON_TRANSLATABLE_TAGS = ("ja", "reading")
SPLITTING_TAGS = ("radical", "kanji", "vocabulary", "meaning", "reading", "ja")

# Przy 429 (za dużo zapytań) / 5xx / zerwanym połączeniu: tyle prób, z rosnącą
# przerwą (1, 2, 4 ... s, max MAX_BACKOFF_S) - łącznie ok. 2 min cierpliwości.
MAX_ATTEMPTS = 8
MAX_BACKOFF_S = 30.0


class DeepLError(RuntimeError):
    pass


class DeepLQuotaExceeded(DeepLError):
    """Limit znaków konta DeepL wyczerpany - nie ma sensu próbować dalej."""


class DeepLClient:
    def __init__(
        self,
        api_key: str,
        base_url: str,
        target_lang: str,
        cache: JsonCache,
        formality: str | None = None,
    ):
        self._session = requests.Session()
        self._session.headers.update(
            {
                "Authorization": f"DeepL-Auth-Key {api_key}",
                "User-Agent": "japanese_app/1.0",
            }
        )
        self._base_url = base_url
        self._target_lang = target_lang
        self._cache = cache
        # 'less' / 'more' / 'prefer_less' / 'prefer_more' / None
        self._formality = formality
        # Wspólna przerwa dla wszystkich wątków: gdy DeepL mówi "za dużo
        # zapytań", czekają wszyscy, zamiast dalej go zasypywać.
        self._cooldown_lock = threading.Lock()
        self._cooldown_until = 0.0

    def _cache_key(
        self,
        text: str,
        source_lang: str | None,
        tag_handling: str | None,
        context: str | None,
        target_lang: str,
    ) -> str:
        return hash_key(
            target_lang,
            source_lang or "",
            tag_handling or "",
            context or "",
            self._formality_for(target_lang) or "",
            text,
        )

    def _formality_for(self, target_lang: str) -> str | None:
        """Formalność z .env dotyczy języka docelowego aplikacji (dla EN DeepL jej nie przyjmuje)."""
        return self._formality if target_lang == self._target_lang else None

    def translate_many(
        self,
        texts: list[str],
        source_lang: str | None = "EN",
        tag_handling: str | None = None,
        context: str | None = None,
        target_lang: str | None = None,
    ) -> list[str]:
        """Tłumaczy listę tekstów zachowując kolejność.

        Wykorzystuje cache - tłumaczy tylko teksty, których jeszcze nie ma.
        Łączy do 50 zapytań w jednym wywołaniu DeepL. `target_lang` domyślnie z .env;
        `source_lang=None` = DeepL sam rozpoznaje język.
        """
        target_lang = target_lang or self._target_lang
        results: list[str | None] = [None] * len(texts)
        to_translate: list[tuple[int, str]] = []

        for i, text in enumerate(texts):
            if not text or not text.strip():
                results[i] = text
                continue
            ck = self._cache_key(text, source_lang, tag_handling, context, target_lang)
            cached = self._cache.get(ck)
            if cached is not None:
                results[i] = cached
            else:
                to_translate.append((i, text))

        for chunk_start in range(0, len(to_translate), 50):
            chunk = to_translate[chunk_start : chunk_start + 50]
            translated = self._call_api(
                [t for _, t in chunk],
                source_lang=source_lang,
                tag_handling=tag_handling,
                context=context,
                target_lang=target_lang,
            )
            for (orig_idx, orig_text), out in zip(chunk, translated):
                results[orig_idx] = out
                self._cache.set(
                    self._cache_key(orig_text, source_lang, tag_handling, context, target_lang),
                    out,
                )
            self._cache.flush_if_due()

        return [r if r is not None else "" for r in results]

    def flush(self) -> None:
        """Zapisuje cache tłumaczeń na dysk (na koniec większej partii)."""
        self._cache.flush()

    def translate_one(
        self,
        text: str,
        source_lang: str | None = "EN",
        tag_handling: str | None = None,
        context: str | None = None,
        target_lang: str | None = None,
    ) -> str:
        return self.translate_many(
            [text],
            source_lang=source_lang,
            tag_handling=tag_handling,
            context=context,
            target_lang=target_lang,
        )[0]

    def _call_api(
        self,
        texts: Iterable[str],
        source_lang: str | None,
        tag_handling: str | None,
        context: str | None,
        target_lang: str,
    ) -> list[str]:
        data: list[tuple[str, str]] = [("target_lang", target_lang)]
        if source_lang:
            data.append(("source_lang", source_lang))
        if tag_handling:
            data.append(("tag_handling", tag_handling))
            if tag_handling == "xml":
                data.append(("ignore_tags", ",".join(NON_TRANSLATABLE_TAGS)))
                data.append(("splitting_tags", ",".join(SPLITTING_TAGS)))
        if context:
            data.append(("context", context))
        formality = self._formality_for(target_lang)
        if formality:
            data.append(("formality", formality))
        for t in texts:
            data.append(("text", t))

        last_problem = ""
        for attempt in range(MAX_ATTEMPTS):
            self._wait_for_cooldown()
            try:
                resp = self._session.post(
                    f"{self._base_url}/translate", data=data, timeout=60
                )
            except (requests.ConnectionError, requests.Timeout) as exc:
                last_problem = f"brak połączenia: {exc.__class__.__name__}"
                self._start_cooldown(_backoff(attempt))
                continue
            if resp.status_code in (429, 529) or 500 <= resp.status_code < 600:
                last_problem = (
                    "za dużo zapytań naraz" if resp.status_code == 429
                    else f"serwer odpowiada {resp.status_code}"
                )
                self._start_cooldown(_retry_after(resp) or _backoff(attempt))
                continue
            if resp.status_code == 456:
                raise DeepLQuotaExceeded(
                    "DeepL: wyczerpany miesięczny limit znaków (456 Quota exceeded)"
                )
            if resp.status_code >= 400:
                raise DeepLError(f"DeepL {resp.status_code}: {resp.text[:300]}")
            payload = resp.json()
            return [item["text"] for item in payload.get("translations", [])]
        raise DeepLError(
            f"DeepL nie odpowiada mimo {MAX_ATTEMPTS} prób ({last_problem}) - "
            "uruchom tłumaczenie jeszcze raz za chwilę, gotowe elementy zostaną pominięte"
        )

    def _wait_for_cooldown(self) -> None:
        while True:
            with self._cooldown_lock:
                delay = self._cooldown_until - time.monotonic()
            if delay <= 0:
                return
            time.sleep(delay)

    def _start_cooldown(self, seconds: float) -> None:
        with self._cooldown_lock:
            self._cooldown_until = max(self._cooldown_until, time.monotonic() + seconds)

    def usage(self) -> dict:
        resp = self._session.get(f"{self._base_url}/usage", timeout=30)
        if resp.status_code >= 400:
            raise DeepLError(f"DeepL usage {resp.status_code}: {resp.text[:200]}")
        return resp.json()


def _backoff(attempt: int) -> float:
    return min(MAX_BACKOFF_S, 2.0 ** attempt) + random.uniform(0, 0.5)


def _retry_after(resp: requests.Response) -> float | None:
    """Ile sekund każe odczekać serwer (nagłówek Retry-After), jeśli podał."""
    try:
        return min(MAX_BACKOFF_S, float(resp.headers.get("Retry-After", "")))
    except ValueError:
        return None


def build_deepl(cfg: Config, cache_path: Path) -> DeepLClient | None:
    """Klient DeepL wg konfiguracji z .env albo None, gdy brak klucza.

    W jednym procesie używaj jednej instancji na plik cache - dwie instancje
    `JsonCache` na tym samym pliku nadpisywałyby sobie nawzajem wpisy.
    """
    if not cfg.deepl_key:
        return None
    return DeepLClient(
        api_key=cfg.deepl_key,
        base_url=cfg.deepl_base_url,
        target_lang=cfg.target_lang,
        cache=JsonCache(cache_path),
        formality=cfg.deepl_formality or None,
    )
