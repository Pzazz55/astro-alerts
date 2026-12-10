"""Send the next N days of Vedic alerts to Telegram.

This is the entrypoint used by GitHub Actions (see
``.github/workflows/daily-alerts.yml``). It is also handy locally::

    python send_telegram_alerts.py --dry-run
    python send_telegram_alerts.py --print-cron
    python send_telegram_alerts.py --check-workflow-cron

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

from alerts import search_all_alerts
from alerts.telegram import TelegramError, build_messages, send_messages

ROOT = Path(__file__).resolve().parent
DEFAULT_CONFIG = ROOT / "config.json"
DEFAULT_WORKFLOW = ROOT / ".github" / "workflows" / "daily-alerts.yml"
VALID_ALERT_TYPES = ("Gochara", "Vrata", "Festival")


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #


def load_config(path: Path) -> dict:
    if not path.exists():
        raise SystemExit(f"Config file not found: {path}")
    try:
        config = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"Invalid JSON in {path}: {exc}") from exc

    schedule = config.get("schedule") or {}
    location = config.get("location") or {}
    missing = [
        name
        for name, value in (
            ("schedule.time", schedule.get("time")),
            ("schedule.timezone", schedule.get("timezone")),
            ("location.latitude", location.get("latitude")),
            ("location.longitude", location.get("longitude")),
        )
        if value in (None, "")
    ]
    if missing:
        raise SystemExit(f"Config is missing required keys: {', '.join(missing)}")

    try:
        ZoneInfo(str(schedule["timezone"]))
    except Exception as exc:
        raise SystemExit(f"Invalid schedule.timezone: {schedule['timezone']} ({exc})") from exc

    for key in ("latitude", "longitude"):
        try:
            float(location[key])
        except (TypeError, ValueError) as exc:
            raise SystemExit(f"location.{key} must be a number.") from exc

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


def utc_time_for_schedule(time_value: str, tz_name: str) -> datetime:
    """Return today's configured local time as a UTC datetime."""
    tz = ZoneInfo(tz_name)
    hour, minute = _parse_hhmm(time_value)
    local_now = datetime.now(tz)
    local_target = datetime.combine(local_now.date(), time(hour, minute)).replace(tzinfo=tz)
    return local_target.astimezone(timezone.utc)


def cron_for_schedule(time_value: str, tz_name: str) -> str:
    """Generate the GitHub Actions (UTC) cron line for the configured time.

    GitHub Actions schedules always use UTC. Re-run ``--print-cron`` after
    editing ``schedule.time``/``schedule.timezone`` and update the workflow.
    """
    target = utc_time_for_schedule(time_value, tz_name)
    return f"{target.minute} {target.hour} * * *"


# --------------------------------------------------------------------------- #
# Report window
# --------------------------------------------------------------------------- #


def report_window(config: dict, override_date: str | None, override_days: int | None) -> tuple[date, date]:
    tz = ZoneInfo(str(config["schedule"]["timezone"]))
    if override_date:
        try:
            anchor = date.fromisoformat(override_date)
        except ValueError as exc:
            raise SystemExit(f"--date must be YYYY-MM-DD, got {override_date!r}") from exc
    else:
        anchor = datetime.now(tz).date()

    lookahead = override_days
    if lookahead is None:
        lookahead = int(config["schedule"].get("lookahead_days", 7))
    if not 1 <= lookahead <= 366:
        raise SystemExit("lookahead_days must be between 1 and 366.")

    include_today = bool(config["schedule"].get("include_today", True))
    start = anchor if include_today else anchor + timedelta(days=1)
    end = start + timedelta(days=lookahead - 1)
    return start, end


# --------------------------------------------------------------------------- #
# Workflow cron check
# --------------------------------------------------------------------------- #


def check_workflow_cron(config: dict, workflow_path: Path) -> int:
    expected = cron_for_schedule(
        str(config["schedule"]["time"]), str(config["schedule"]["timezone"])
    )
    if not workflow_path.exists():
        print(f"ERROR: workflow not found: {workflow_path}")
        return 1

    text = workflow_path.read_text(encoding="utf-8-sig")
    found = re.findall(r"cron:\s*[\"']([^\"']+)[\"']", text)
    if expected in found:
        print(f"OK: workflow cron matches config ({expected}).")
        return 0

    print(
        "ERROR: the workflow schedule is out of sync with config.json.\n"
        f"  expected cron: {expected}\n"
        f"  found in {workflow_path.name}: {found or 'none'}\n"
        "Update the cron line, or run: python send_telegram_alerts.py --sync-workflow"
    )
    return 1


def sync_workflow_cron(config: dict, workflow_path: Path) -> int:
    """Rewrite the workflow's cron line to match config.json."""
    expected = cron_for_schedule(
        str(config["schedule"]["time"]), str(config["schedule"]["timezone"])
    )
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
        print(f"OK: workflow already uses {expected}.")
        return 0

    workflow_path.write_text(updated, encoding="utf-8")
    print(f"Updated {workflow_path.name} cron to: {expected}")
    return 0


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #


def _credentials(config: dict) -> tuple[str, str]:
    telegram = config.get("telegram") or {}
    token_env = str(telegram.get("bot_token_env") or "TELEGRAM_BOT_TOKEN")
    chat_env = str(telegram.get("chat_id_env") or "TELEGRAM_CHAT_ID")
    return os.environ.get(token_env, "").strip(), os.environ.get(chat_env, "").strip()


def _print_messages(messages: list[str]) -> None:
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
    parser.add_argument("--date", help="Anchor date (YYYY-MM-DD). Defaults to today in schedule.timezone.")
    parser.add_argument("--lookahead", type=int, help="Override schedule.lookahead_days.")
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
        print(cron_for_schedule(str(config["schedule"]["time"]), str(config["schedule"]["timezone"])))
        return 0

    if args.check_workflow_cron:
        return check_workflow_cron(config, DEFAULT_WORKFLOW)

    if args.sync_workflow:
        return sync_workflow_cron(config, DEFAULT_WORKFLOW)

    schedule = config["schedule"]
    location = config["location"]
    tz_name = str(schedule["timezone"])
    start, end = report_window(config, args.date, args.lookahead)

    selected = config.get("alert_types") or list(VALID_ALERT_TYPES)
    selected_set = set(selected)

    location_name = str(
        location.get("name")
        or f"{float(location['latitude']):.4f}, {float(location['longitude']):.4f}"
    )
    print(
        f"Building alerts for {start.isoformat()} → {end.isoformat()} "
        f"at {location_name} ({tz_name})"
    )

    rows = search_all_alerts(
        start.isoformat(),
        end.isoformat(),
        float(location["latitude"]),
        float(location["longitude"]),
        tz_name,
    )
    rows = [row for row in rows if row.get("alert_type") in selected_set]

    message_cfg = config.get("message") or {}
    title = str(message_cfg.get("title") or "Nava Jyothisha — Vedic Alerts")

    if rows:
        total = len(rows)
        counts = {t: sum(1 for r in rows if r.get("alert_type") == t) for t in VALID_ALERT_TYPES}
        print(f"Found {total} alert(s): " + ", ".join(f"{k}={v}" for k, v in counts.items()))

        messages = build_messages(
            rows,
            start,
            end,
            location_name,
            title=title,
            max_description_chars=int(message_cfg.get("max_description_chars", 240)),
            max_chars=int(message_cfg.get("max_message_chars", 3800)),
        )
    elif bool(message_cfg.get("send_when_empty", False)):
        messages = [
            f"<b>🔔 {title}</b>\n"
            f"<i>{start.strftime('%d %b %Y')} → {end.strftime('%d %b %Y')} · {location_name}</i>\n\n"
            "No alerts in this window."
        ]
        print("No alerts found; sending the configured empty-state message.")
    else:
        print("No alerts found for this window; nothing to send.")
        return 0

    if args.dry_run:
        _print_messages(messages)
        return 0

    token, chat_id = _credentials(config)
    if not token or not chat_id:
        telegram = config.get("telegram") or {}
        print(
            "ERROR: Telegram credentials are missing.\n"
            f"Set the {telegram.get('bot_token_env', 'TELEGRAM_BOT_TOKEN')} and "
            f"{telegram.get('chat_id_env', 'TELEGRAM_CHAT_ID')} environment variables "
            "(GitHub Actions secrets when running in CI).",
            file=sys.stderr,
        )
        return 2

    telegram = config.get("telegram") or {}
    try:
        send_messages(
            token,
            chat_id,
            messages,
            parse_mode=str(telegram.get("parse_mode") or "HTML"),
            disable_notification=bool(telegram.get("disable_notification", False)),
            disable_web_page_preview=bool(telegram.get("disable_web_page_preview", True)),
        )
    except TelegramError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(f"Sent {len(messages)} Telegram message(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
