"""Astro/Vedic alert computation.

The engine reads ``data/festival-alerts.json``, ``data/vrata-alerts.json``,
``data/family-alerts.json``, and ``data/transit-alerts.json`` from this package and computes
matching alerts for a date range using Swiss Ephemeris (sidereal/Lahiri).
"""

from .festival_alerts import (  # noqa: F401
    panchangam_details,
    search_all_alerts,
    search_family_alerts,
    search_festivals,
    search_gochara_alerts,
    search_transit_rule_alerts,
    search_vrata_alerts,
)
