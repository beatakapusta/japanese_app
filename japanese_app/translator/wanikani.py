"""Klient WaniKani API v2 - tylko to, czego potrzebuje aplikacja."""
from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from typing import Any

import requests

from ..throttle import Throttle

BASE_URL = "https://api.wanikani.com/v2"
SUBJECT_TYPES = ("radical", "kanji", "vocabulary", "kana_vocabulary")
WANIKANI_MAX_LEVEL = 60

log = logging.getLogger(__name__)


class WaniKaniError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None, body: str = ""):
        super().__init__(message)
        self.status_code = status_code
        self.body = body

    @property
    def is_already_exists(self) -> bool:
        if self.status_code != 422:
            return False
        b = (self.body or "").lower()
        return (
            "already" in b
            or "has already been taken" in b
            or "duplicate" in b
        )


class WaniKaniClient:
    """Bardzo lekki klient: paginacja, throttling 60 req/min, retry na 429."""

    def __init__(self, token: str, requests_per_minute: int = 60):
        self._session = requests.Session()
        self._session.headers.update(
            {
                "Authorization": f"Bearer {token}",
                "Wanikani-Revision": "20170710",
                "User-Agent": "japanese_app/1.0",
            }
        )
        # Jeden limiter na proces: odświeżanie kanji, snapshoty i translator dzielą
        # limit WaniKani (60 zapytań/min), nawet gdy działają naraz w osobnych wątkach.
        self._throttle = WaniKaniClient._shared_throttles.setdefault(
            requests_per_minute, Throttle(60.0 / max(1, requests_per_minute))
        )

    _shared_throttles: dict[int, Throttle] = {}

    def _request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        for attempt in range(5):
            self._throttle.wait()
            resp = self._session.request(method, url, timeout=60, **kwargs)
            if resp.status_code == 429:
                retry_after = float(resp.headers.get("Retry-After", "5"))
                time.sleep(retry_after)
                continue
            if 500 <= resp.status_code < 600:
                time.sleep(2 ** attempt)
                continue
            if resp.status_code >= 400:
                body = resp.text[:500]
                log.warning(
                    "%s %s -> %s | body=%s | sent=%s",
                    method,
                    url,
                    resp.status_code,
                    body,
                    str(kwargs.get("json"))[:300] if "json" in kwargs else "",
                )
                raise WaniKaniError(
                    f"{method} {url} -> {resp.status_code}: {body}",
                    status_code=resp.status_code,
                    body=body,
                )
            return resp
        raise WaniKaniError(f"{method} {url} - przekroczono limit prob")

    def _paginate(self, url: str, params: dict[str, Any] | None = None) -> Iterator[dict]:
        next_url: str | None = url
        first_params = params
        while next_url:
            resp = self._request("GET", next_url, params=first_params)
            payload = resp.json()
            for item in payload.get("data", []):
                yield item
            next_url = payload.get("pages", {}).get("next_url")
            first_params = None

    def get_user(self) -> dict:
        return self._request("GET", f"{BASE_URL}/user").json()["data"]

    def iter_subjects(
        self,
        types: tuple[str, ...] = SUBJECT_TYPES,
        levels: list[int] | None = None,
        ids: list[int] | None = None,
    ) -> Iterator[dict]:
        params: dict[str, Any] = {"types": ",".join(types)}
        if levels:
            params["levels"] = ",".join(str(x) for x in levels)
        if ids:
            params["ids"] = ",".join(str(x) for x in ids)
        yield from self._paginate(f"{BASE_URL}/subjects", params=params)

    def iter_study_materials(
        self,
        subject_ids: list[int] | None = None,
    ) -> Iterator[dict]:
        params: dict[str, Any] = {}
        if subject_ids:
            params["subject_ids"] = ",".join(str(x) for x in subject_ids)
        yield from self._paginate(f"{BASE_URL}/study_materials", params=params or None)

    def find_study_material(self, subject_id: int) -> dict | None:
        """Zwraca study_material dla danego subject_id (lub None)."""
        for m in self.iter_study_materials(subject_ids=[subject_id]):
            return m
        return None

    def get_summary(self) -> dict:
        """Aktualnie dostępne lekcje + nadchodzące recenzje (najbliższe 24h)."""
        return self._request("GET", f"{BASE_URL}/summary").json()["data"]

    def iter_level_progressions(self) -> Iterator[dict]:
        yield from self._paginate(f"{BASE_URL}/level_progressions")

    def iter_assignments(
        self,
        subject_types: tuple[str, ...] | None = None,
        levels: list[int] | None = None,
        subject_ids: list[int] | None = None,
        srs_stages: list[int] | None = None,
        burned: bool | None = None,
        unlocked: bool | None = None,
    ) -> Iterator[dict]:
        params: dict[str, Any] = {}
        if subject_types:
            params["subject_types"] = ",".join(subject_types)
        if levels:
            params["levels"] = ",".join(str(x) for x in levels)
        if subject_ids:
            params["subject_ids"] = ",".join(str(x) for x in subject_ids)
        if srs_stages:
            params["srs_stages"] = ",".join(str(x) for x in srs_stages)
        if burned is not None:
            params["burned"] = "true" if burned else "false"
        if unlocked is not None:
            params["unlocked"] = "true" if unlocked else "false"
        yield from self._paginate(f"{BASE_URL}/assignments", params=params)

    def iter_review_statistics(
        self,
        subject_ids: list[int] | None = None,
    ) -> Iterator[dict]:
        params: dict[str, Any] = {}
        if subject_ids:
            params["subject_ids"] = ",".join(str(x) for x in subject_ids)
        yield from self._paginate(f"{BASE_URL}/review_statistics", params=params)

    def iter_reviews(
        self,
        updated_after: str | None = None,
    ) -> Iterator[dict]:
        params: dict[str, Any] = {}
        if updated_after:
            params["updated_after"] = updated_after
        yield from self._paginate(f"{BASE_URL}/reviews", params=params)

    def create_study_material(
        self,
        subject_id: int,
        meaning_note: str | None = None,
        reading_note: str | None = None,
        meaning_synonyms: list[str] | None = None,
    ) -> dict:
        body = {"study_material": {"subject_id": subject_id}}
        if meaning_note is not None:
            body["study_material"]["meaning_note"] = meaning_note
        if reading_note is not None:
            body["study_material"]["reading_note"] = reading_note
        if meaning_synonyms is not None:
            body["study_material"]["meaning_synonyms"] = meaning_synonyms
        resp = self._request("POST", f"{BASE_URL}/study_materials", json=body)
        return resp.json()["data"]

    def update_study_material(
        self,
        study_material_id: int,
        meaning_note: str | None = None,
        reading_note: str | None = None,
        meaning_synonyms: list[str] | None = None,
    ) -> dict:
        body: dict[str, Any] = {"study_material": {}}
        if meaning_note is not None:
            body["study_material"]["meaning_note"] = meaning_note
        if reading_note is not None:
            body["study_material"]["reading_note"] = reading_note
        if meaning_synonyms is not None:
            body["study_material"]["meaning_synonyms"] = meaning_synonyms
        resp = self._request(
            "PUT", f"{BASE_URL}/study_materials/{study_material_id}", json=body
        )
        return resp.json()["data"]

    def upsert_study_material(
        self,
        subject_id: int,
        existing: dict | None = None,
        meaning_note: str | None = None,
        reading_note: str | None = None,
        meaning_synonyms: list[str] | None = None,
    ) -> tuple[dict, str]:
        """Tworzy lub aktualizuje study_material dla subject_id.

        Zwraca (data, action) gdzie action = 'created' albo 'updated'.

        Odporne na "Subject ID already has a study material" 422 -
        w razie 422 ściąga aktualne study_material po subject_id i robi PUT.
        """
        if existing:
            updated = self.update_study_material(
                existing["id"],
                meaning_note=meaning_note,
                reading_note=reading_note,
                meaning_synonyms=meaning_synonyms,
            )
            return updated, "updated"

        try:
            created = self.create_study_material(
                subject_id=subject_id,
                meaning_note=meaning_note,
                reading_note=reading_note,
                meaning_synonyms=meaning_synonyms,
            )
            return created, "created"
        except WaniKaniError as exc:
            if not exc.is_already_exists:
                raise
            log.info(
                "Subject %s ma już study_material - przełączam na PUT.", subject_id
            )
            material = self.find_study_material(subject_id)
            if not material:
                raise WaniKaniError(
                    f"Subject {subject_id}: 422 ale nie znaleziono study_material"
                ) from exc
            updated = self.update_study_material(
                material["id"],
                meaning_note=meaning_note,
                reading_note=reading_note,
                meaning_synonyms=meaning_synonyms,
            )
            return updated, "updated"


def parse_levels(value: str) -> list[int] | None:
    """Parsuje zapis poziomów WaniKani: '1', '1,3,5', '1-10', '1-5,10'.

    Pusty napis lub 'all' -> None (= wszystkie poziomy). ValueError przy błędnym zapisie.
    """
    value = value.strip().lower()
    if not value or value == "all":
        return None
    out: list[int] = []
    for part in value.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            out.extend(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    out = sorted({lvl for lvl in out if 1 <= lvl <= WANIKANI_MAX_LEVEL})
    if not out:
        raise ValueError(f"brak prawidłowych poziomów (1-{WANIKANI_MAX_LEVEL})")
    return out
