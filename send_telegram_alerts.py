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

All report settings live in ``config.json`` at the repository root. Only the
bot token and chat id are secrets, read from environment variables (GitHub
Actions secrets on CI, or your shell/.env locally).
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
    schedule_tz = str(schedule.get("timezone") or "Asia/Kolkata")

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
                "bot_token_env": str(item.get("bot_token_env") or "").strip(),
                "chat_id_env": str(item.get("chat_id_env") or "").strip(),
            }
        )
    return locations


def load_config(path: Path) -> dict:
    if not path.exists():
        raise SystemExit(f"Config file not found: {path}")
    try:
        config = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"Invalid JSON in {path}: {exc}") from exc

    schedule = config.get("schedule") or {}
    missing = [
        name
        for name, value in (
            ("schedule.time", schedule.get("time")),
            ("schedule.timezone", schedule.get("timezone")),
        )
        if value in (None, "")
    ]
    if missing:
        raise SystemExit(f"Config is missing required keys: {', '.join(missing)}")

    try:
        ZoneInfo(str(schedule["timezone"]))
    except Exception as exc:
        raise SystemExit(f"Invalid schedule.timezone: {schedule['timezone']} ({exc})") from exc

    configured_locations(config)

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


def _local_target(time_value: str, tz_name: str) -> datetime:
    tz = ZoneInfo(tz_name)
    hour, minute = _parse_hhmm(time_value)
    local_now = datetime.now(tz)
    return datetime.combine(local_now.date(), time(hour, minute)).replace(tzinfo=tz)


def utc_time_for_schedule(time_value: str, tz_name: str) -> datetime:
    """Return today's configured local time as a UTC datetime."""
    return _local_target(time_value, tz_name).astimezone(timezone.utc)


def cron_for_schedule(
    time_value: str, tz_name: str, local_weekday: int | None = None
) -> str:
    """Generate the GitHub Actions (UTC) cron line for the configured time.

    GitHub Actions schedules always use UTC. When ``local_weekday`` (Monday=0)
    is given, the cron runs weekly on that local day.
    """
    target = _local_target(time_value, tz_name)
    if local_weekday is not None:
        target += timedelta(days=(local_weekday - target.weekday()) % 7)
    utc = target.astimezone(timezone.utc)
    if local_weekday is None:
        return f"{utc.minute} {utc.hour} * * *"
    cron_weekday = (utc.weekday() + 1) % 7  # cron: Sunday=0 ... Saturday=6
    return f"{utc.minute} {utc.hour} * * {cron_weekday}"


def _weekly_send_weekday(config: dict) -> int:
    name = str(config["schedule"].get("weekly_send_day", "friday")).strip().lower()
    return WEEKDAY_NAMES.get(name, 4)


def cron_for_mode(config: dict, mode: str) -> str:
    schedule = config["schedule"]
    if mode == "weekly":
        return cron_for_schedule(
            str(schedule["time"]),
            str(schedule["timezone"]),
            _weekly_send_weekday(config),
        )
    return cron_for_schedule(str(schedule["time"]), str(schedule["timezone"]))


# --------------------------------------------------------------------------- #
# Report window
# --------------------------------------------------------------------------- #


def report_window(
    config: dict,
    override_date: str | None,
    override_days: int | None,
    mode: str = "daily",
) -> tuple[date, date]:
    tz = ZoneInfo(str(config["schedule"]["timezone"]))
    if override_date:
        try:
            anchor = date.fromisoformat(override_date)
        except ValueError as exc:
            raise SystemExit(f"--date must be YYYY-MM-DD, got {override_date!r}") from exc
    else:
        anchor = datetime.now(tz).date()

    schedule = config["schedule"]
    if mode == "weekly":
        # Sent on Friday for the upcoming Sunday → Saturday.
        start = anchor + timedelta(days=(6 - anchor.weekday()) % 7)
        end = start + timedelta(days=6)
    else:
        include_today = bool(schedule.get("include_today", True))
        start = anchor if include_today else anchor + timedelta(days=1)
        end = start

    if override_days is not None:
        if not 1 <= override_days <= 366:
            raise SystemExit("--lookahead must be between 1 and 366.")
        end = start + timedelta(days=override_days - 1)
    return start, end


# --------------------------------------------------------------------------- #
# Workflow cron check
# --------------------------------------------------------------------------- #


def check_workflow_cron(config: dict, workflow_path: Path, mode: str = "daily") -> int:
    expected = cron_for_mode(config, mode)
    if not workflow_path.exists():
        print(f"ERROR: workflow not found: {workflow_path}")
        return 1

    text = workflow_path.read_text(encoding="utf-8-sig")
    found = re.findall(r"cron:\s*[\"']([^\"']+)[\"']", text)
    if expected in found:
        print(f"OK: {mode} workflow cron matches config ({expected}).")
        return 0

    print(
        f"ERROR: the {mode} workflow schedule is out of sync with config.json.\n"
        f"  expected cron: {expected}\n"
        f"  found in {workflow_path.name}: {found or 'none'}\n"
        "Update the cron line, or run: "
        f"python send_telegram_alerts.py --mode {mode} --sync-workflow"
    )
    return 1


def sync_workflow_cron(config: dict, workflow_path: Path, mode: str = "daily") -> int:
    """Rewrite the workflow's cron line to match config.json."""
    expected = cron_for_mode(config, mode)
    if not workflow_path.exists():
        print(f"ERROR: workflow not found: {workflow_path}")
        return 1

    text = workflow_path.read_text(encoding="utf-8-sig")
    pattern = re.compile(r"(?m)^(\s*-\s*cron:\s*)([\"'])([^\"']+)(\2)\s*$")
    updated, count = pattern.subn(
        lambda match: f"{match.group(1)}{match.group(2)}{expected}{match.group(2)}",
        text,
    )
    if count == 0:
        print(f"ERROR: no cron line found in {workflow_path}")
        return 1

    if updated == text:
        print(f"OK: {mode} workflow already uses {expected}.")
        return 0

    workflow_path.write_text(updated, encoding="utf-8")
    print(f"Updated {workflow_path.name} cron to: {expected}")
    return 0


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
    parser.add_argument("--date", help="Anchor date (YYYY-MM-DD). Defaults to today in schedule.timezone.")
    parser.add_argument("--lookahead", type=int, help="Override the number of days in the window.")
    parser.add_argument(
        "--location",
        help="Only process configured locations whose name contains this text.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print messages instead of sending.")
    parser.add_argument(
        "--print-cron",
        action="store_true",
        help="Print the UTC GitHub Actions cron line for the configured schedule.",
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
        print(cron_for_mode(config, args.mode))
        return 0

    if args.check_workflow_cron:
        return check_workflow_cron(config, WORKFLOWS[args.mode], args.mode)

    if args.sync_workflow:
        return sync_workflow_cron(config, WORKFLOWS[args.mode], args.mode)

    schedule = config["schedule"]
    tz_name = str(schedule["timezone"])
    start, end = report_window(config, args.date, args.lookahead, args.mode)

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

    exit_code = 0
    for location in locations:
        location_name = str(location.get("name") or f"{location['latitude']:.4f}, {location['longitude']:.4f}")
        location_tz = str(location.get("timezone") or tz_name)
        print(
            f"Building {args.mode} alerts for {start.isoformat()} → {end.isoformat()} "
            f"at {location_name} ({location_tz})"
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
