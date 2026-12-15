"""Tests for per-location scheduling and report windows."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

from send_telegram_alerts import (
    configured_locations,
    cron_candidates_for_mode,
    due_status,
    load_config,
    report_window,
    schedule_for,
)

BASE_CONFIG = {
    "schedule": {
        "include_today": True,
        "daily": {"time": "06:00"},
        "weekly": {"time": "08:00", "send_day": "friday"},
    },
    "locations": [
        {
            "name": "Visakhapatnam, India",
            "latitude": 17.6801,
            "longitude": 83.2016,
            "timezone": "Asia/Kolkata",
            "schedules": {
                "daily": {"time": "06:00", "timezone": "Asia/Kolkata"},
                "weekly": {
                    "time": "08:00",
                    "timezone": "Asia/Kolkata",
                    "send_day": "friday",
                },
            },
        },
        {
            "name": "Charlotte, NC, USA",
            "latitude": 35.2271,
            "longitude": -80.8431,
            "timezone": "America/New_York",
            "schedules": {
                "daily": {"time": "06:00", "timezone": "America/New_York"},
                "weekly": {
                    "time": "08:00",
                    "timezone": "America/New_York",
                    "send_day": "friday",
                },
            },
        },
    ],
}


def utc(iso: str) -> datetime:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(timezone.utc)


class SchedulingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config = self._load(BASE_CONFIG)
        self.locations = {
            loc["name"]: loc for loc in configured_locations(self.config)
        }

    def _load(self, payload: dict) -> dict:
        path = Path(self.tmp.name) / "config.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return load_config(path)

    def is_due(self, mode: str, name: str, iso: str) -> bool:
        schedule = schedule_for(self.config, self.locations[name], mode)
        return due_status(schedule, mode, utc(iso))[0]

    def test_daily_sends_at_each_locations_own_6am(self) -> None:
        # Winter: Charlotte is EST (UTC-5), India is IST (UTC+5:30).
        self.assertTrue(
            self.is_due("daily", "Charlotte, NC, USA", "2026-12-14T11:00:00Z")
        )
        self.assertFalse(
            self.is_due("daily", "Charlotte, NC, USA", "2026-12-14T10:00:00Z")
        )
        self.assertTrue(
            self.is_due("daily", "Visakhapatnam, India", "2026-12-14T00:30:00Z")
        )
        self.assertFalse(
            self.is_due("daily", "Visakhapatnam, India", "2026-12-14T11:00:00Z")
        )

    def test_daily_still_sends_when_github_cron_is_delayed(self) -> None:
        # Reported case: the 11:00 UTC (06:00 EST) cron ran ~3h40m late.
        self.assertTrue(
            self.is_due("daily", "Charlotte, NC, USA", "2026-12-14T14:40:00Z")
        )
        self.assertTrue(
            self.is_due("daily", "Visakhapatnam, India", "2026-12-14T04:10:00Z")
        )
        # But not after the catch-up window (avoids a stale late-night send).
        self.assertFalse(
            self.is_due("daily", "Charlotte, NC, USA", "2026-12-14T17:05:00Z")
        )

    def test_daily_follows_daylight_saving(self) -> None:
        # Summer: Charlotte is EDT (UTC-4), so 06:00 local is 10:00 UTC.
        self.assertTrue(
            self.is_due("daily", "Charlotte, NC, USA", "2026-07-15T10:00:00Z")
        )
        self.assertFalse(
            self.is_due("daily", "Charlotte, NC, USA", "2026-07-15T11:00:00Z")
        )
        self.assertTrue(
            self.is_due("daily", "Visakhapatnam, India", "2026-07-15T00:30:00Z")
        )

    def test_weekly_sends_friday_8am_local(self) -> None:
        self.assertTrue(
            self.is_due("weekly", "Charlotte, NC, USA", "2026-12-18T13:00:00Z")
        )
        self.assertFalse(
            self.is_due("weekly", "Charlotte, NC, USA", "2026-12-18T12:00:00Z")
        )
        self.assertFalse(
            self.is_due("weekly", "Charlotte, NC, USA", "2026-12-17T13:00:00Z")
        )
        self.assertTrue(
            self.is_due("weekly", "Visakhapatnam, India", "2026-12-18T02:30:00Z")
        )
        # Summer: Friday 08:00 EDT = 12:00 UTC.
        self.assertTrue(
            self.is_due("weekly", "Charlotte, NC, USA", "2026-07-17T12:00:00Z")
        )
        self.assertFalse(
            self.is_due("weekly", "Charlotte, NC, USA", "2026-07-17T13:00:00Z")
        )

    def test_daily_window_is_one_day(self) -> None:
        schedule = schedule_for(
            self.config, self.locations["Charlotte, NC, USA"], "daily"
        )
        start, end = report_window(
            self.config, "2026-12-14", 30, "daily", schedule=schedule
        )
        self.assertEqual(start, date(2026, 12, 14))
        self.assertEqual(end, date(2026, 12, 14))

    def test_weekly_window_is_sunday_to_saturday(self) -> None:
        schedule = schedule_for(
            self.config, self.locations["Visakhapatnam, India"], "weekly"
        )
        start, end = report_window(
            self.config, "2026-12-18", None, "weekly", schedule=schedule
        )
        self.assertEqual(start, date(2026, 12, 20))
        self.assertEqual(end, date(2026, 12, 26))

    def test_cron_candidates_include_both_dst_offsets(self) -> None:
        charlotte = self.locations["Charlotte, NC, USA"]
        self.assertEqual(
            cron_candidates_for_mode(self.config, "daily", charlotte),
            ["0 10 * * *", "0 11 * * *"],
        )
        self.assertEqual(
            cron_candidates_for_mode(self.config, "weekly", charlotte),
            ["0 12 * * 5", "0 13 * * 5"],
        )
        india = self.locations["Visakhapatnam, India"]
        self.assertEqual(
            cron_candidates_for_mode(self.config, "daily", india), ["30 0 * * *"]
        )
        self.assertEqual(
            cron_candidates_for_mode(self.config, "weekly", india), ["30 2 * * 5"]
        )

    def test_location_time_override_is_honoured(self) -> None:
        payload = json.loads(json.dumps(BASE_CONFIG))
        payload["locations"][1]["schedules"]["daily"]["time"] = "07:00"
        config = self._load(payload)
        charlotte = configured_locations(config)[1]

        self.assertEqual(schedule_for(config, charlotte, "daily")["time"], "07:00")
        self.assertEqual(
            cron_candidates_for_mode(config, "daily", charlotte),
            ["0 11 * * *", "0 12 * * *"],
        )
        schedule = schedule_for(config, charlotte, "daily")
        self.assertTrue(due_status(schedule, "daily", utc("2026-12-14T12:00:00Z"))[0])
        self.assertFalse(due_status(schedule, "daily", utc("2026-12-14T11:00:00Z"))[0])

    def test_locations_can_use_global_schedule_fallback(self) -> None:
        payload = json.loads(json.dumps(BASE_CONFIG))
        for location in payload["locations"]:
            location.pop("schedules")
        payload["schedule"] = {
            "include_today": True,
            "daily": {"time": "06:30"},
            "weekly": {"time": "09:15", "send_day": "friday"},
        }
        config = self._load(payload)

        daily = schedule_for(config, configured_locations(config)[1], "daily")
        weekly = schedule_for(config, configured_locations(config)[1], "weekly")
        self.assertEqual(daily["time"], "06:30")
        self.assertEqual(daily["timezone"], "America/New_York")
        self.assertEqual(weekly["time"], "09:15")
        self.assertEqual(weekly["timezone"], "America/New_York")
        self.assertEqual(weekly["send_day"], "friday")

    def test_legacy_single_location_is_supported(self) -> None:
        payload = {
            "schedule": {"time": "06:00", "timezone": "Asia/Kolkata"},
            "location": {"name": "Legacy", "latitude": 1.0, "longitude": 2.0},
        }
        config = self._load(payload)
        locations = configured_locations(config)
        self.assertEqual(len(locations), 1)
        self.assertEqual(locations[0]["name"], "Legacy")
        self.assertEqual(
            schedule_for(config, locations[0], "daily")["timezone"], "Asia/Kolkata"
        )


if __name__ == "__main__":
    unittest.main()
