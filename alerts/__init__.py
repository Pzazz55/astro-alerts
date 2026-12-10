"""Vedic alerts engine for the Streamlit app.

The engine reads ``data/festival-alerts.json`` and ``data/astro-alerts.json``
and calculates Gochara, Vrata, and Festival alerts for a date range and
location using the Swiss Ephemeris panchang.
"""

from .festival_alerts import (
    search_all_alerts,
    search_festivals,
    search_gochara_alerts,
    search_vrata_alerts,
)

__all__ = [
    "search_all_alerts",
    "search_festivals",
    "search_gochara_alerts",
    "search_vrata_alerts",
]
