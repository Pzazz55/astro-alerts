"""Send the next N days of Vedic alerts to Telegram and/or WhatsApp.

This is the entrypoint used by GitHub Actions (see
``.github/workflows/daily-alerts.yml``). It is also handy locally::

    python send_telegram_alerts.py --dry-run
    python send_telegram_alerts.py --print-cron
    python send_telegram_alerts.py --check-workflow-cron

All report settings live in ``config.json`` at the repository root. Only the
bot token and chat id (and the WhatsApp credentials, when enabled) are secrets,
read from environment variables (GitHub Actions secrets on CI, or your
shell/.env locally).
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
from alerts.whatsapp import (
    WhatsAppError,
    build_messages as build_whatsapp_messages,
    send_messages as send_whatsapp_messages,
)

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

    whatsapp = config.get("whatsapp")
    if whatsapp is not None:
        if not isinstance(whatsapp, dict):
            raise SystemExit("whatsapp must be an object.")
        mode = str(whatsapp.get("mode") or "group").lower()
        if mode not in {"group", "individual"}:
            raise SystemExit("whatsapp.mode must be 'group' or 'individual'.")
        for key in ("max_description_chars", "max_message_chars"):
            if key in whatsapp:
                try:
                    int(whatsapp[key])
                except (TypeError, ValueError) as exc:
                    raise SystemExit(f"whatsapp.{key} must be a number.") from exc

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


def _whatsapp_settings(config: dict) -> dict:
    return config.get("whatsapp") or {}


def _whatsapp_credentials(config: dict) -> tuple[str, str, str]:
    """Return (token, phone_number_id, group_id_or_recipient)."""
    whatsapp = _whatsapp_settings(config)
    token_env = str(whatsapp.get("token_env") or "WHATSAPP_ACCESS_TOKEN")
    phone_env = str(whatsapp.get("phone_number_id_env") or "WHATSAPP_PHONE_NUMBER_ID")
    mode = str(whatsapp.get("mode") or "group").lower()

    if mode == "group":
        recipient_env = str(whatsapp.get("group_id_env") or "WHATSAPP_GROUP_ID")
        recipient = os.environ.get(recipient_env, "").strip() or str(
            whatsapp.get("group_id") or ""
        ).strip()
    else:
        recipient_env = str(whatsapp.get("to_env") or "WHATSAPP_TO")
        recipient = os.environ.get(recipient_env, "").strip() or str(
            whatsapp.get("to") or ""
        ).strip()

    return (
        os.environ.get(token_env, "").strip(),
        os.environ.get(phone_env, "").strip(),
        recipient,
    )


def _print_messages(messages: list[str], channel: str) -> None:
    for index, message in enumerate(messages, start=1):
        print(f"--- {channel} {index}/{len(messages)} ({len(message)} chars) ---")
        print(message)
    print(f"--- end of {channel} preview ---")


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

    whatsapp_cfg = _whatsapp_settings(config)
    whatsapp_enabled = bool(whatsapp_cfg.get("enabled", False))
    whatsapp_mode = str(whatsapp_cfg.get("mode") or "group").lower()
    whatsapp_api_version = str(whatsapp_cfg.get("api_version") or "v23.0")

    if rows:
        total = len(rows)
        counts = {t: sum(1 for r in rows if r.get("alert_type") == t) for t in VALID_ALERT_TYPES}
        print(f"Found {total} alert(s): " + ", ".join(f"{k}={v}" for k, v in counts.items()))

        telegram_messages = build_messages(
            rows,
            start,
            end,
            location_name,
            title=title,
            max_description_chars=int(message_cfg.get("max_description_chars", 240)),
            max_chars=int(message_cfg.get("max_message_chars", 3800)),
        )
        whatsapp_messages = []
        if whatsapp_enabled:
            whatsapp_messages = build_whatsapp_messages(
                rows,
                start,
                end,
                location_name,
                title=title,
                max_description_chars=int(
                    whatsapp_cfg.get(
                        "max_description_chars",
                        message_cfg.get("max_description_chars", 240),
                    )
                ),
                max_chars=int(whatsapp_cfg.get("max_message_chars", 3500)),
            )
    elif bool(message_cfg.get("send_when_empty", False)):
        telegram_messages = [
            f"<b>🔔 {title}</b>\n"
            f"<i>{start.strftime('%d %b %Y')} → {end.strftime('%d %b %Y')} · {location_name}</i>\n\n"
            "No alerts in this window."
        ]
        whatsapp_messages = []
        if whatsapp_enabled:
            whatsapp_messages = [
                f"🔔 *{title}*\n"
                f"_{start.strftime('%d %b %Y')} → {end.strftime('%d %b %Y')} · {location_name}_\n\n"
                "No alerts in this window."
            ]
        print("No alerts found; sending the configured empty-state message.")
    else:
        print("No alerts found for this window; nothing to send.")
        return 0

    if args.dry_run:
        print("=== Telegram preview ===")
        _print_messages(telegram_messages, "Telegram")
        if whatsapp_enabled:
            print("=== WhatsApp preview ===")
            _print_messages(whatsapp_messages, "WhatsApp")
        return 0

    # Validate every enabled channel before sending anything.
    telegram_token, telegram_chat = _credentials(config)
    telegram_ready = bool(telegram_token and telegram_chat)

    whatsapp_token = whatsapp_phone = whatsapp_to = ""
    if whatsapp_enabled:
        whatsapp_token, whatsapp_phone, whatsapp_to = _whatsapp_credentials(config)
        if not (whatsapp_token and whatsapp_phone and whatsapp_to):
            recipient_hint = (
                f"{whatsapp_cfg.get('group_id_env', 'WHATSAPP_GROUP_ID')} (group id)"
                if whatsapp_mode == "group"
                else f"{whatsapp_cfg.get('to_env', 'WHATSAPP_TO')} (E.164 number)"
            )
            print(
                "ERROR: WhatsApp is enabled in config.json, but its credentials "
                "are missing.\n"
                f"Set {whatsapp_cfg.get('token_env', 'WHATSAPP_ACCESS_TOKEN')}, "
                f"{whatsapp_cfg.get('phone_number_id_env', 'WHATSAPP_PHONE_NUMBER_ID')}, "
                f"and {recipient_hint}.",
                file=sys.stderr,
            )
            return 2

    if not telegram_ready and not whatsapp_enabled:
        print(
            "ERROR: no delivery channel is configured.\n"
            "Set Telegram credentials, or enable WhatsApp in config.json.",
            file=sys.stderr,
        )
        return 2

    failures: list[str] = []

    if telegram_ready:
        telegram_cfg = config.get("telegram") or {}
        try:
            send_messages(
                telegram_token,
                telegram_chat,
                telegram_messages,
                parse_mode=str(telegram_cfg.get("parse_mode") or "HTML"),
                disable_notification=bool(telegram_cfg.get("disable_notification", False)),
                disable_web_page_preview=bool(telegram_cfg.get("disable_web_page_preview", True)),
            )
        except TelegramError as exc:
            failures.append(f"Telegram: {exc}")
        else:
            print(f"Sent {len(telegram_messages)} Telegram message(s).")
    elif whatsapp_enabled:
        print("Telegram credentials not set; skipping Telegram.")

    if whatsapp_enabled:
        try:
            send_whatsapp_messages(
                whatsapp_token,
                whatsapp_phone,
                whatsapp_to,
                whatsapp_messages,
                api_version=whatsapp_api_version,
                mode=whatsapp_mode,
            )
        except WhatsAppError as exc:
            failures.append(f"WhatsApp: {exc}")
        else:
            print(
                f"Sent {len(whatsapp_messages)} WhatsApp message(s) "
                f"via {whatsapp_mode} mode."
            )

    if failures:
        for failure in failures:
            print(f"ERROR: {failure}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
