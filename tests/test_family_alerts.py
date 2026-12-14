"""Regression tests for Family alerts in daily and weekly messages."""

from __future__ import annotations

import unittest
from datetime import date

from alerts.festival_alerts import (
    _canonical_maasa,
    search_family_alerts,
)
from alerts.telegram import build_daily_block, build_weekly_block

VISAKHAPATNAM = (17.6801, 83.2016, "Asia/Kolkata")


class FamilyAlertMonthAliasTests(unittest.TestCase):
    """Alternate month spellings in family-alerts.json must resolve."""

    def test_alternate_maasa_spellings_are_canonicalised(self) -> None:
        self.assertEqual(_canonical_maasa("Sravana"), "Shravana")
        self.assertEqual(_canonical_maasa("Visakha"), "Vaishakha")
        self.assertEqual(_canonical_maasa("Vaisakha"), "Vaishakha")
        self.assertEqual(_canonical_maasa("Badhrapada"), "Bhadrapada")
        self.assertEqual(_canonical_maasa("Margasirsha"), "Margashirsha")

    def test_previously_unmatched_family_rules_now_fire(self) -> None:
        # These rules used the alternate month spellings above. Each search
        # window is padded by a day so a sunrise-time drift cannot make the
        # test flaky.
        cases = [
            ("Abhayram Guntuboina Birthday", "2026-05-14"),
            ("Sudeeksha Sri Birthday", "2026-08-22"),
            ("Nihanth Nammi Birthday", "2026-09-12"),
            ("Pethala Prakash Birthday", "2026-12-20"),
        ]
        latitude, longitude, tz = VISAKHAPATNAM
        for event_name, around in cases:
            with self.subTest(event=event_name):
                start = date.fromisoformat(around)
                rows = search_family_alerts(
                    date.fromordinal(start.toordinal() - 1).isoformat(),
                    date.fromordinal(start.toordinal() + 1).isoformat(),
                    latitude,
                    longitude,
                    tz,
                )
                names = {row["event_name"] for row in rows}
                self.assertIn(event_name, names)


class FamilyAlertMessageTests(unittest.TestCase):
    """Family rows must survive both message builders."""

    def _row(self) -> dict:
        return {
            "date": "2026-12-20",
            "alert_type": "Family",
            "event_name": "Pethala Prakash Birthday",
            "description": "Celebrate with the family.",
            "panchangam": {"display": "Tithi: Ekadashi"},
        }

    def test_daily_block_includes_family(self) -> None:
        block = build_daily_block(
            [self._row()],
            date(2026, 12, 20),
            panchangam_display="Tithi: Ekadashi",
            location_name="Visakhapatnam, India",
            include_location=True,
        )
        self.assertIn("Family — Pethala Prakash Birthday", block)

    def test_weekly_block_includes_family(self) -> None:
        block = build_weekly_block(
            [self._row()],
            date(2026, 12, 20),
            date(2026, 12, 26),
            "Visakhapatnam, India",
        )
        self.assertIn("Family — Pethala Prakash Birthday", block)


if __name__ == "__main__":
    unittest.main()
