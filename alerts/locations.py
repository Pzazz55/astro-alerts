"""Free location lookup backed by the Open-Meteo geocoding API.

Open-Meteo's geocoding endpoint (GeoNames data) requires no API key and
returns latitude, longitude, and the IANA timezone for every match, which is
exactly what the alerts engine needs.

Docs: https://open-meteo.com/en/docs/geocoding-api
"""

from __future__ import annotations

from functools import lru_cache

import requests

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"


def _clean(value: object) -> str:
    return str(value).strip() if value is not None else ""


@lru_cache(maxsize=256)
def search_locations(
    query: str,
    count: int = 20,
    language: str = "en",
) -> tuple[dict, ...]:
    """Return up to ``count`` matching places for ``query``.

    Each result contains a display ``label``, a selectable ``option`` string,
    the raw components, and ``latitude``/``longitude``/``timezone``.
    """
    query = query.strip()
    if not query:
        return ()

    response = requests.get(
        GEOCODE_URL,
        params={
            "name": query,
            "count": count,
            "language": language,
            "format": "json",
        },
        headers={"User-Agent": "nava-jyothisha-alerts/1.0"},
        timeout=15,
    )
    response.raise_for_status()
    payload = response.json()

    results: list[dict] = []
    for item in payload.get("results") or []:
        try:
            latitude = float(item["latitude"])
            longitude = float(item["longitude"])
        except (KeyError, TypeError, ValueError):
            continue

        name = _clean(item.get("name"))
        admin1 = _clean(item.get("admin1"))
        country = _clean(item.get("country"))
        timezone = _clean(item.get("timezone")) or "UTC"
        label = ", ".join(part for part in (name, admin1, country) if part) or name

        results.append(
            {
                "label": label,
                "option": f"{label} — {latitude:.4f}, {longitude:.4f} ({timezone})",
                "name": name,
                "admin1": admin1,
                "country": country,
                "latitude": latitude,
                "longitude": longitude,
                "timezone": timezone,
                "population": item.get("population"),
            }
        )

    return tuple(results)
