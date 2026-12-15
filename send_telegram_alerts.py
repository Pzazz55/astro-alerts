"""Send the Vedic alerts to Telegram.

Two messages are supported:

* ``--mode daily`` (default) sends one day with the detailed panchangam.
* ``--mode weekly`` sends the compact overview of the upcoming Sunday → Saturday.

Each mode is run by its own GitHub Actions workflow (see
``.github/workflows/daily-alerts.yml`` and ``weekly-alerts.yml``). It is also
handy locally::

    python send_telegram_alerts.py --mode daily --dry-run
    python send_telegram_alerts.py --mode weekly --dry-run
    python send_telegram_alerts.py --mode daily --print-cron
    python send_telegram_alerts.py --mode weekly --check-workflow-cron

All report settings live in ``config.json`` at the repository root, including
each location's timezone and its local daily/weekly send times. Only the bot
token and chat id are secrets, read from environment variables (GitHub Actions
secrets on CI, or your shell/.env locally).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from alerts import panchangam_details, search_all_alerts
from alerts.telegram import TelegramError, build_messages, send_messages

ROOT = Path(__file__).resolve().parent
DEFAULT_CONFIG = ROOT / "config.json"
WORKFLOWS = {
    "daily": ROOT / ".github" / "workflows" / "daily-alerts.yml",
    "weekly": ROOT / ".github" / "workflows" / "weekly-alerts.yml",
}
VALID_ALERT_TYPES = ("Gochara", "Vrata", "Family", "Festival")
WEEKDAY_NAMES = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #


def configured_locations(config: dict) -> list[dict]:
    """Normalize ``locations`` (or legacy ``location``) into a clean list.

    Each location may set its own ``timezone`` (used for the panchang and alert
    times) and optional ``bot_token_env`` / ``chat_id_env`` overrides so that
    different places can be delivered to different Telegram chats.
    """
    schedule = config.get("schedule") or {}
    daily_defaults = schedule.get("daily")
    daily_defaults = daily_defaults if isinstance(daily_defaults, dict) else {}
    schedule_tz = str(
        daily_defaults.get("timezone")
        or schedule.get("timezone")
        or "Asia/Kolkata"
    )

    raw = config.get("locations")
    if raw is None:
        raw = [config["location"]] if config.get("location") else []
    elif isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list):
        raise SystemExit("locations must be a list of location objects.")
    if not raw:
        raise SystemExit(
            "Config must define at least one location under 'locations' "
            "(a legacy single 'location' object is also accepted)."
        )

    locations: list[dict] = []
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise SystemExit(f"locations[{index}] must be an object.")
        name = str(item.get("name") or item.get("label") or "").strip()
        latitude = item.get("latitude")
        longitude = item.get("longitude")
        tz_name = str(item.get("timezone") or schedule_tz).strip()
        label = name or f"locations[{index}]"

        if latitude in (None, "") or longitude in (None, ""):
            raise SystemExit(f"{label} is missing latitude/longitude.")
        try:
            latitude = float(latitude)
            longitude = float(longitude)
        except (TypeError, ValueError) as exc:
            raise SystemExit(f"{label} latitude/longitude must be numbers.") from exc
        try:
            ZoneInfo(tz_name)
        except Exception as exc:
            raise SystemExit(f"{label} has an invalid timezone: {tz_name} ({exc})") from exc

        locations.append(
            {
                "name": name or f"{latitude:.4f}, {longitude:.4f}",
                "latitude": latitude,
                "longitude": longitude,
                "timezone": tz_name,
                "schedules": item.get("schedules") if isinstance(item.get("schedules"), dict) else {},
                "daily_time": item.get("daily_time"),
                "daily_timezone": item.get("daily_timezone"),
                "weekly_time": item.get("weekly_time"),
                "weekly_timezone": item.get("weekly_timezone"),
                "weekly_send_day": item.get("weekly_send_day"),
                "send_day": item.get("send_day"),
                "bot_token_env": str(item.get("bot_token_env") or "").strip(),
                "chat_id_env": str(item.get("chat_id_env") or "").strip(),
            }
        )
    return locations


def _as_schedule(value: object) -> dict:
    return dict(value) if isinstance(value, dict) else {}


def _merge_schedule(base: dict, override: dict) -> dict:
    merged = dict(base)
    for key, value in override.items():
        if value not in (None, ""):
            merged[key] = value
    return merged


def schedule_for(config: dict, location: dict | None, mode: str) -> dict:
    """Resolve the send schedule for one location and mode.

    New-style nested config::

        "schedule": {
            "daily": {"time": "06:00", "timezone": "Asia/Kolkata"},
            "weekly": {
                "time": "08:00",
                "timezone": "Asia/Kolkata",
                "send_day": "friday"
            }
        }

    A location may override either section under ``"schedules"``. The legacy
    flat keys (``time``, ``timezone``, ``weekly_send_day``) remain supported.
    """
    global_cfg = config.get("schedule") or {}
    mode_cfg = _as_schedule(global_cfg.get(mode))

    loc = location or {}
    loc_schedules = _as_schedule(loc.get("schedules"))
    loc_mode_cfg = _as_schedule(loc_schedules.get(mode))

    if mode == "daily":
        schedule = {
            "time": mode_cfg.get("time") or global_cfg.get("time") or "06:00",
        }
        flat_overrides = {
            "time": loc.get("daily_time"),
            "timezone": loc.get("daily_timezone"),
        }
    else:
        schedule = {
            "time": (
                mode_cfg.get("time")
                or global_cfg.get("weekly_time")
                or global_cfg.get("time")
                or "08:00"
            ),
            "send_day": (
                mode_cfg.get("send_day")
                or global_cfg.get("weekly_send_day")
                or global_cfg.get("send_day")
                or "friday"
            ),
        }
        flat_overrides = {
            "time": loc.get("weekly_time"),
            "timezone": loc.get("weekly_timezone"),
            "send_day": loc.get("weekly_send_day") or loc.get("send_day"),
        }
    schedule = _merge_schedule(schedule, flat_overrides)
    schedule = _merge_schedule(schedule, loc_mode_cfg)

    # Each place sends at its own local wall-clock time by default. A location
    # can still pin a different zone with ``schedules.daily/weekly.timezone``.
    schedule["timezone"] = str(
        loc_mode_cfg.get("timezone")
        or loc.get(f"{mode}_timezone")
        or loc.get("timezone")
        or mode_cfg.get("timezone")
        or global_cfg.get("timezone")
        or "Asia/Kolkata"
    )
    schedule["mode"] = mode
    return schedule


def _validate_schedule(schedule: dict, label: str) -> None:
    time_value = str(schedule.get("time") or "").strip()
    tz_name = str(schedule.get("timezone") or "").strip()
    if not time_value or not tz_name:
        raise SystemExit(f"{label} is missing a time or timezone.")
    _parse_hhmm(time_value)
    try:
        ZoneInfo(tz_name)
    except Exception as exc:
        raise SystemExit(f"Invalid timezone in {label}: {tz_name} ({exc})") from exc


def load_config(path: Path) -> dict:
    if not path.exists():
        raise SystemExit(f"Config file not found: {path}")
    try:
        config = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"Invalid JSON in {path}: {exc}") from exc

    locations = configured_locations(config)
    for mode in ("daily", "weekly"):
        _validate_schedule(schedule_for(config, None, mode), f"schedule.{mode}")
        for location in locations:
            _validate_schedule(
                schedule_for(config, location, mode),
                f"{location['name']} {mode} schedule",
            )

    alert_types = config.get("alert_types")
    if alert_types is not None:
        if not isinstance(alert_types, list):
            raise SystemExit("alert_types must be a list.")
        unknown = [t for t in alert_types if t not in VALID_ALERT_TYPES]
        if unknown:
            raise SystemExit(
                f"Unknown alert_types: {unknown}. Valid: {list(VALID_ALERT_TYPES)}"
            )

    return config


def _parse_hhmm(value: str) -> tuple[int, int]:
    try:
        parsed = datetime.strptime(str(value).strip(), "%H:%M")
    except ValueError as exc:
        raise SystemExit(f"schedule.time must be HH:MM (24-hour), got {value!r}") from exc
    return parsed.hour, parsed.minute


def _local_target(
    time_value: str, tz_name: str, reference: date | None = None
) -> datetime:
    tz = ZoneInfo(tz_name)
    hour, minute = _parse_hhmm(time_value)
    target_date = reference or datetime.now(tz).date()
    return datetime.combine(target_date, time(hour, minute)).replace(tzinfo=tz)


def utc_time_for_schedule(
    time_value: str, tz_name: str, reference: date | None = None
) -> datetime:
    """Return the configured local time as a UTC datetime."""
    return _local_target(time_value, tz_name, reference).astimezone(timezone.utc)


def cron_for_schedule(
    time_value: str,
    tz_name: str,
    local_weekday: int | None = None,
    reference: date | None = None,
) -> str:
    """Generate the GitHub Actions (UTC) cron line for the configured time.

    GitHub Actions schedules always use UTC. When ``local_weekday`` (Monday=0)
    is given, the cron runs weekly on that local day.
    """
    target = _local_target(time_value, tz_name, reference)
    if local_weekday is not None:
        target += timedelta(days=(local_weekday - target.weekday()) % 7)
    utc = target.astimezone(timezone.utc)
    if local_weekday is None:
        return f"{utc.minute} {utc.hour} * * *"
    cron_weekday = (utc.weekday() + 1) % 7  # cron: Sunday=0 ... Saturday=6
    return f"{utc.minute} {utc.hour} * * {cron_weekday}"


def _cron_sort_key(cron: str) -> tuple[int, int, str]:
    minute, hour, _, _, weekday = cron.split()
    return int(hour), int(minute), weekday


def _season_references(year: int | None = None) -> list[date]:
    """One Friday in winter and one in summer, to capture both DST offsets."""
    base_year = year or datetime.now(timezone.utc).year
    references = []
    for month, day in ((1, 15), (7, 15)):
        ref = date(base_year, month, day)
        references.append(ref + timedelta(days=(4 - ref.weekday()) % 7))
    return references


def cron_candidates_for_mode(
    config: dict, mode: str, location: dict | None = None
) -> list[str]:
    """Return every UTC cron that can hit this local send time (DST aware)."""
    schedule = schedule_for(config, location, mode)
    local_weekday = _send_weekday(schedule) if mode == "weekly" else None
    crons: list[str] = []
    for reference in _season_references():
        cron = cron_for_schedule(
            str(schedule["time"]),
            str(schedule["timezone"]),
            local_weekday,
            reference=reference,
        )
        if cron not in crons:
            crons.append(cron)
    return sorted(crons, key=_cron_sort_key)



def _send_weekday(schedule: dict) -> int:
    name = str(schedule.get("send_day") or "friday").strip().lower()
    return WEEKDAY_NAMES.get(name, 4)


def cron_for_mode(
    config: dict, mode: str, location: dict | None = None
) -> str:
    schedule = schedule_for(config, location, mode)
    local_weekday = _send_weekday(schedule) if mode == "weekly" else None
    return cron_for_schedule(
        str(schedule["time"]),
        str(schedule["timezone"]),
        local_weekday,
    )


# --------------------------------------------------------------------------- #
# Report window
# --------------------------------------------------------------------------- #


def report_window(
    config: dict,
    override_date: str | None,
    override_days: int | None,
    mode: str = "daily",
    schedule: dict | None = None,
) -> tuple[date, date]:
    sched = schedule or schedule_for(config, None, mode)
    tz = ZoneInfo(str(sched["timezone"]))
    if override_date:
        try:
            anchor = date.fromisoformat(override_date)
        except ValueError as exc:
            raise SystemExit(f"--date must be YYYY-MM-DD, got {override_date!r}") from exc
    else:
        anchor = datetime.now(tz).date()

    include_today = bool((config.get("schedule") or {}).get("include_today", True))
    if mode == "weekly":
        # Sent on the configured weekday for the upcoming Sunday → Saturday.
        start = anchor + timedelta(days=(6 - anchor.weekday()) % 7)
        end = start + timedelta(days=6)
    else:
        start = anchor if include_today else anchor + timedelta(days=1)
        end = start

    if override_days is not None:
        if not 1 <= override_days <= 366:
            raise SystemExit("--lookahead must be between 1 and 366.")
        # The daily message must always describe one calendar day only.
        # --lookahead is a testing aid for the weekly overview.
        if mode != "daily":
            end = start + timedelta(days=override_days - 1)
    return start, end


# --------------------------------------------------------------------------- #
# Workflow cron check
# --------------------------------------------------------------------------- #


def expected_crons(
    config: dict, mode: str, locations: list[dict] | None = None
) -> list[tuple[str, list[str]]]:
    """Return ``(location name, [UTC cron, ...])`` for every location."""
    locs = locations if locations is not None else configured_locations(config)
    return [(loc["name"], cron_candidates_for_mode(config, mode, loc)) for loc in locs]


def check_workflow_cron(config: dict, workflow_path: Path, mode: str = "daily") -> int:
    expected = expected_crons(config, mode)
    if not workflow_path.exists():
        print(f"ERROR: workflow not found: {workflow_path}")
        return 1

    text = workflow_path.read_text(encoding="utf-8-sig")
    found = re.findall(r"cron:\s*[\"']([^\"']+)[\"']", text)
    missing = [
        (name, cron)
        for name, crons in expected
        for cron in crons
        if cron not in found
    ]
    if not missing:
        summary = ", ".join(
            f"{name} = {' / '.join(crons)}" for name, crons in expected
        )
        print(f"OK: {mode} workflow crons match config ({summary}).")
        return 0

    print(
        f"ERROR: the {mode} workflow schedule is out of sync with config.json.\n"
        f"  missing: {', '.join(f'{name} ({cron})' for name, cron in missing)}\n"
        f"  found in {workflow_path.name}: {found or 'none'}\n"
        "Update the cron lines, or run: "
        f"python send_telegram_alerts.py --mode {mode} --sync-workflow"
    )
    return 1


def sync_workflow_cron(config: dict, workflow_path: Path, mode: str = "daily") -> int:
    """Rewrite the workflow's cron lines to match config.json, in location order."""
    expected = [cron for _, crons in expected_crons(config, mode) for cron in crons]
    if not workflow_path.exists():
        print(f"ERROR: workflow not found: {workflow_path}")
        return 1

    text = workflow_path.read_text(encoding="utf-8-sig")
    pattern = re.compile(r"(?m)^([ \t]*)-\s*cron:\s*([\"'])([^\"']+)\2[ \t]*$")
    found = list(pattern.finditer(text))
    if not found:
        print(f"ERROR: no cron lines found in {workflow_path.name}.")
        return 1

    if len(found) != len(expected):
        indent = found[0].group(1)
        replacement = "\n".join(
            f'{indent}- cron: "{cron}"' for cron in expected
        )
        updated = text[: found[0].start()] + replacement + text[found[-1].end() :]
        workflow_path.write_text(updated, encoding="utf-8")
        print(
            f"Updated {workflow_path.name} to {len(expected)} cron line(s): "
            f"{', '.join(expected)}"
        )
        return 0

    index = 0

    def replace(match: re.Match) -> str:
        nonlocal index
        cron = expected[index]
        index += 1
        return f"{match.group(1)}- cron: {match.group(2)}{cron}{match.group(2)}"

    updated = pattern.sub(replace, text)
    if updated == text:
        print(f"OK: {mode} workflow already uses {', '.join(expected)}.")
        return 0

    workflow_path.write_text(updated, encoding="utf-8")
    print(f"Updated {workflow_path.name} crons to: {', '.join(expected)}")
    return 0


def due_status(
    schedule: dict, mode: str, now_utc: datetime | None = None
) -> tuple[bool, datetime | None]:
    """Return whether this location should send at ``now_utc``.

    GitHub cron fires in UTC, so a daily/weekly run may be triggered for one
    location while another location is not due yet. A location is due when its
    own local clock is at or after the configured send time on the same local
    day.

    The window allows for delayed GitHub Actions cron runs (up to 6 hours), but
    excludes the 50-70 minute band. That band corresponds to the "wrong" DST
    cron firing on time (it lands ~60 minutes from the real local send time), so
    skipping it prevents a double-send across a daylight-saving change.
    """
    now_utc = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    tz = ZoneInfo(str(schedule["timezone"]))
    local_now = now_utc.astimezone(tz)

    if mode == "weekly" and local_now.weekday() != _send_weekday(schedule):
        return False, None

    hour, minute = _parse_hhmm(str(schedule["time"]))
    scheduled_local = datetime.combine(local_now.date(), time(hour, minute), tzinfo=tz)
    delta_minutes = (
        now_utc - scheduled_local.astimezone(timezone.utc)
    ).total_seconds() / 60
    due = -5 <= delta_minutes < 360 and not (50 <= delta_minutes < 70)
    return due, scheduled_local


def _parse_now(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise SystemExit(f"--now must be an ISO timestamp, got {value!r}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _format_schedule(schedule: dict) -> str:
    if schedule.get("mode") == "weekly":
        return (
            f"{schedule['time']} {schedule['timezone']} "
            f"on {schedule.get('send_day', 'friday')}"
        )
    return f"{schedule['time']} {schedule['timezone']}"


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #


def _env_names(config: dict, location: dict | None = None) -> tuple[str, str]:
    telegram = config.get("telegram") or {}
    location = location or {}
    token_env = str(
        location.get("bot_token_env")
        or telegram.get("bot_token_env")
        or "TELEGRAM_BOT_TOKEN"
    )
    chat_env = str(
        location.get("chat_id_env")
        or telegram.get("chat_id_env")
        or "TELEGRAM_CHAT_ID"
    )
    return token_env, chat_env


def _credentials(config: dict, location: dict | None = None) -> tuple[str, str]:
    token_env, chat_env = _env_names(config, location)
    return os.environ.get(token_env, "").strip(), os.environ.get(chat_env, "").strip()


def _print_messages(messages: list[str], label: str = "") -> None:
    if label:
        print(f"=== {label} ===")
    for index, message in enumerate(messages, start=1):
        print(f"--- message {index}/{len(messages)} ({len(message)} chars) ---")
        print(message)
    print("--- end of preview ---")


def main(argv: list[str] | None = None) -> int:
    # Windows consoles default to cp1252, which cannot print emoji/unicode.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except (ValueError, OSError):
                pass

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="Path to config.json")
    parser.add_argument(
        "--mode",
        choices=("daily", "weekly"),
        default="daily",
        help="daily = one day with detailed panchangam; weekly = upcoming Sunday→Saturday overview.",
    )
    parser.add_argument(
        "--date",
        help="Anchor date (YYYY-MM-DD). Defaults to today in each location's schedule timezone.",
    )
    parser.add_argument(
        "--lookahead",
        type=int,
        help="Override the number of days in the weekly window (ignored for daily).",
    )
    parser.add_argument(
        "--location",
        help="Only process configured locations whose name contains this text.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print messages instead of sending.")
    parser.add_argument(
        "--due-only",
        action="store_true",
        help=(
            "Only send locations whose own local send time is due now. "
            "Used by the scheduled workflows."
        ),
    )
    parser.add_argument(
        "--now",
        metavar="ISO_DATETIME",
        help=(
            "Testing aid: evaluate --due-only at this UTC instant "
            "(for example 2026-12-14T11:00:00Z)."
        ),
    )
    parser.add_argument(
        "--print-cron",
        action="store_true",
        help="Print the UTC GitHub Actions crons for each configured location.",
    )
    parser.add_argument(
        "--check-workflow-cron",
        action="store_true",
        help="Fail if the workflow cron does not match config.json.",
    )
    parser.add_argument(
        "--sync-workflow",
        action="store_true",
        help="Update the workflow cron line to match config.json.",
    )
    args = parser.parse_args(argv)

    config = load_config(args.config)

    if args.print_cron:
        for location in configured_locations(config):
            crons = cron_candidates_for_mode(config, args.mode, location)
            print(f"{location['name']}: {', '.join(crons)}")
        return 0

    if args.check_workflow_cron:
        return check_workflow_cron(config, WORKFLOWS[args.mode], args.mode)

    if args.sync_workflow:
        return sync_workflow_cron(config, WORKFLOWS[args.mode], args.mode)

    selected = config.get("alert_types") or list(VALID_ALERT_TYPES)
    selected_set = set(selected)

    message_cfg = config.get("message") or {}
    title = str(message_cfg.get("title") or "Nava Jyothisha — Vedic Alerts")
    send_when_empty = bool(message_cfg.get("send_when_empty", False))
    include_location_in_daily = bool(message_cfg.get("daily_include_location", True))
    telegram_cfg = config.get("telegram") or {}

    locations = configured_locations(config)
    if args.location:
        needle = args.location.strip().lower()
        locations = [loc for loc in locations if needle in loc["name"].lower()]
        if not locations:
            raise SystemExit(f"No configured location matches --location {args.location!r}.")

    now_utc = _parse_now(args.now) if args.now else datetime.now(timezone.utc)
    if args.due_only:
        due_locations = []
        for location in locations:
            schedule = schedule_for(config, location, args.mode)
            due, scheduled_local = due_status(schedule, args.mode, now_utc)
            when = (
                scheduled_local.strftime("%Y-%m-%d %H:%M %Z")
                if scheduled_local
                else "not today"
            )
            state = "DUE" if due else "not due"
            print(
                f"{location['name']}: sends {_format_schedule(schedule)} "
                f"(local run {when}) → {state}"
            )
            if due:
                due_locations.append(location)
        locations = due_locations
        if not locations:
            print("No configured location is due right now; nothing to send.")
            return 0

    exit_code = 0
    for location in locations:
        schedule = schedule_for(config, location, args.mode)
        location_name = str(location.get("name") or f"{location['latitude']:.4f}, {location['longitude']:.4f}")
        location_tz = str(location.get("timezone") or schedule["timezone"])
        start, end = report_window(
            config, args.date, args.lookahead, args.mode, schedule=schedule
        )
        print(
            f"Building {args.mode} alerts for {start.isoformat()} → {end.isoformat()} "
            f"at {location_name} ({location_tz}; sends {_format_schedule(schedule)})"
        )

        rows = search_all_alerts(
            start.isoformat(),
            end.isoformat(),
            float(location["latitude"]),
            float(location["longitude"]),
            location_tz,
        )
        rows = [row for row in rows if row.get("alert_type") in selected_set]

        panchangam_display = ""
        if args.mode == "daily":
            panchangam_display = str(
                panchangam_details(
                    start.isoformat(),
                    float(location["latitude"]),
                    float(location["longitude"]),
                    location_tz,
                ).get("display")
                or ""
            )

        if rows:
            total = len(rows)
            counts = {t: sum(1 for r in rows if r.get("alert_type") == t) for t in VALID_ALERT_TYPES}
            print(f"Found {total} alert(s): " + ", ".join(f"{k}={v}" for k, v in counts.items()))

        if rows or args.mode == "daily" or send_when_empty:
            messages = build_messages(
                rows,
                start,
                end,
                location_name,
                title=title,
                max_description_chars=int(message_cfg.get("max_description_chars", 240)),
                max_chars=int(message_cfg.get("max_message_chars", 3800)),
                mode=args.mode,
                panchangam_display=panchangam_display,
                include_location_in_daily=include_location_in_daily,
            )
            if not rows:
                print("No alert events for this window; sending the panchangam/empty message.")
        else:
            print("No alerts found for this window; nothing to send.")
            continue

        if args.dry_run:
            _print_messages(messages, label=location_name)
            continue

        token, chat_id = _credentials(config, location)
        if not token or not chat_id:
            token_env, chat_env = _env_names(config, location)
            print(
                "ERROR: Telegram credentials are missing.\n"
                f"Set {token_env} and {chat_env} "
                "(GitHub Actions secrets when running in CI).",
                file=sys.stderr,
            )
            exit_code = 2
            continue

        try:
            send_messages(
                token,
                chat_id,
                messages,
                parse_mode=str(telegram_cfg.get("parse_mode") or "HTML"),
                disable_notification=bool(telegram_cfg.get("disable_notification", False)),
                disable_web_page_preview=bool(telegram_cfg.get("disable_web_page_preview", True)),
            )
        except TelegramError as exc:
            print(f"ERROR sending to {location_name}: {exc}", file=sys.stderr)
            exit_code = 1
            continue

        print(f"Sent {len(messages)} Telegram message(s) for {location_name}.")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
