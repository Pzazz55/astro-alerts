"""Format and send Vedic alert reports to Telegram.

This module is framework-free: it uses the Telegram Bot API directly through
``requests``. It is shared by the command-line notifier (``send_telegram_alerts.py``,
run by GitHub Actions) and the Streamlit "Send to Telegram" button.

Environment/secret contract:
    TELEGRAM_BOT_TOKEN  Bot token from @BotFather
    TELEGRAM_CHAT_ID    Target chat/channel id

Docs: https://core.telegram.org/bots/api#sendmessage
"""

from __future__ import annotations

import html
from datetime import date
from typing import Iterable, Sequence

import requests

from .messaging import (
    TYPE_EMOJI,
    TYPE_ORDER,
    chunk_blocks,
    format_date,
    format_day,
    group_by_date,
    order_day_rows,
    panchangam_summary,
    truncate,
)

TELEGRAM_API = "https://api.telegram.org"
DEFAULT_MAX_CHARS = 3800  # Telegram's hard limit is 4096 characters/message.


class TelegramError(RuntimeError):
    """Raised when a message cannot be delivered to Telegram."""


def _escape(value: object) -> str:
    return html.escape(str(value or ""), quote=False)


def _groups_by_type(rows: Sequence[dict]) -> list[tuple[str, list[dict]]]:
    groups: dict[str, list[dict]] = {}
    for row in order_day_rows(rows):
        groups.setdefault(str(row.get("alert_type", "")), []).append(row)
    return sorted(groups.items(), key=lambda item: TYPE_ORDER.get(item[0], 9))


def _event_names(rows: Sequence[dict]) -> str:
    names: list[str] = []
    for row in rows:
        name = str(row.get("event_name") or "").strip()
        if not name:
            continue
        event_time = str(row.get("event_time") or "").strip()
        label = f"{name} at {event_time}" if event_time else name
        if label not in names:
            names.append(label)
    return _escape(", ".join(names) or "-")


def build_weekly_block(
    rows: Iterable[dict],
    start: date,
    end: date,
    location_name: str,
    title: str = "Nava Jyothisha — Vedic Alerts",
) -> str:
    """Compact Sunday→Saturday overview: date, then one line per alert type."""
    grouped = group_by_date(rows)
    lines = [
        _escape(title),
        f"{_escape(format_day(start.isoformat()))} → "
        f"{_escape(format_day(end.isoformat()))} · {_escape(location_name)}",
    ]
    has_alerts = False
    for day in sorted(grouped):
        day_rows = grouped[day]
        if not day_rows:
            continue
        has_alerts = True
        lines.append("")
        lines.append(_escape(format_day(day)))
        for alert_type, type_rows in _groups_by_type(day_rows):
            emoji = TYPE_EMOJI.get(alert_type, "•")
            lines.append(f"{emoji} {_escape(alert_type)} — {_event_names(type_rows)}")
    if not has_alerts:
        lines.extend(["", "No alerts in this window."])
    return "\n".join(lines)


def build_daily_block(
    rows: Iterable[dict],
    day: date,
    panchangam_display: str = "",
    max_description_chars: int = 240,
    location_name: str = "",
    include_location: bool = False,
) -> str:
    """Daily message: date, detailed panchangam, then each alert with details."""
    day_key = day.isoformat()
    # A daily message never includes alerts from any other date.
    day_rows = [
        row
        for row in group_by_date(rows).get(day_key, [])
        if str(row.get("date", "")) == day_key
    ]

    display = str(panchangam_display or "").strip()
    if not display:
        for row in day_rows:
            panchangam = row.get("panchangam") or {}
            display = str(panchangam.get("display") or "").strip()
            if display:
                break

    header = _escape(format_day(day_key))
    if include_location and location_name:
        header = f"{header} · {_escape(location_name)}"
    lines = [header]
    if display:
        lines.extend(["", _escape(display)])

    seen: set[tuple[str, str]] = set()
    for row in order_day_rows(day_rows):
        alert_type = str(row.get("alert_type", ""))
        name = str(row.get("event_name") or "").strip()
        key = (alert_type, name)
        if key in seen:
            continue
        seen.add(key)
        emoji = TYPE_EMOJI.get(alert_type, "•")
        lines.append("")
        lines.append(f"{emoji} {_escape(alert_type)} — {_escape(name or '-')}")
        text = truncate(row.get("description"), max_description_chars)
        if text and text != "-":
            lines.append(_escape(text))
    return "\n".join(lines)


def build_blocks(
    rows: Iterable[dict],
    start: date,
    end: date,
    location_name: str,
    title: str = "Nava Jyothisha — Vedic Alerts",
    max_description_chars: int = 240,
) -> list[str]:
    """Build HTML message blocks (header + one block per date)."""
    grouped = group_by_date(rows)

    header = (
        f"<b>🔔 {_escape(title)}</b>\n"
        f"<i>{format_date(start.isoformat())} → {format_date(end.isoformat())}"
        f" · {_escape(location_name)}</i>"
    )
    blocks = [header]

    for day in sorted(grouped):
        lines = [f"<b>{format_date(day)}</b>"]

        summary = ""
        for row in grouped[day]:
            summary = summary or panchangam_summary(row.get("panchangam"))
        if summary:
            lines.append(f"<i>{_escape(summary)}</i>")

        for row in order_day_rows(grouped[day]):
            alert_type = str(row.get("alert_type", ""))
            emoji = TYPE_EMOJI.get(alert_type, "•")
            name = _escape(row.get("event_name"))
            lines.append(f"{emoji} <b>{_escape(alert_type)}</b> — {name}")
            description = truncate(row.get("description"), max_description_chars)
            if description and description != "-":
                lines.append(f"    {_escape(description)}")

        blocks.append("\n".join(lines))

    return blocks


def build_messages(
    rows: Iterable[dict],
    start: date,
    end: date,
    location_name: str,
    title: str = "Nava Jyothisha — Vedic Alerts",
    max_description_chars: int = 240,
    max_chars: int = DEFAULT_MAX_CHARS,
    mode: str = "digest",
    panchangam_display: str = "",
    include_location_in_daily: bool = False,
) -> list[str]:
    """Build one or more Telegram messages.

    ``mode="weekly"`` gives the compact Sunday→Saturday overview,
    ``mode="daily"`` gives a single day with the detailed panchangam, and
    ``mode="digest"`` keeps the previous multi-day digest.
    """
    rows = list(rows)
    if mode == "weekly":
        blocks = [
            build_weekly_block(rows, start, end, location_name, title=title)
        ]
    elif mode == "daily":
        blocks = [
            build_daily_block(
                rows,
                start,
                panchangam_display=panchangam_display,
                max_description_chars=max_description_chars,
                location_name=location_name,
                include_location=include_location_in_daily,
            )
        ]
    else:
        blocks = build_blocks(
            rows,
            start,
            end,
            location_name,
            title=title,
            max_description_chars=max_description_chars,
        )
    return chunk_blocks(blocks, max_chars)


def send_message(
    token: str,
    chat_id: str,
    text: str,
    parse_mode: str = "HTML",
    disable_notification: bool = False,
    disable_web_page_preview: bool = True,
    timeout: int = 20,
) -> dict:
    """Send one message via the Telegram Bot API."""
    if not token:
        raise TelegramError("TELEGRAM_BOT_TOKEN is not set.")
    if not chat_id:
        raise TelegramError("TELEGRAM_CHAT_ID is not set.")
    if not text.strip():
        raise TelegramError("Refusing to send an empty message.")

    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": parse_mode,
        "disable_notification": bool(disable_notification),
        "disable_web_page_preview": bool(disable_web_page_preview),
    }
    try:
        response = requests.post(
            f"{TELEGRAM_API}/bot{token}/sendMessage",
            json=payload,
            timeout=timeout,
        )
    except requests.RequestException as exc:  # do not leak the token in the URL
        raise TelegramError(f"Could not reach Telegram ({exc.__class__.__name__}).") from None

    try:
        data = response.json()
    except ValueError:
        data = {}

    if response.status_code != 200 or not data.get("ok"):
        description = data.get("description") or response.text[:300]
        raise TelegramError(
            f"Telegram rejected the message (HTTP {response.status_code}): {description}"
        )
    return data


def send_messages(
    token: str,
    chat_id: str,
    messages: Sequence[str],
    parse_mode: str = "HTML",
    disable_notification: bool = False,
    disable_web_page_preview: bool = True,
    timeout: int = 20,
) -> list[dict]:
    """Send several messages in order; stop and raise on the first failure."""
    results = []
    for message in messages:
        results.append(
            send_message(
                token,
                chat_id,
                message,
                parse_mode=parse_mode,
                disable_notification=disable_notification,
                disable_web_page_preview=disable_web_page_preview,
                timeout=timeout,
            )
        )
    return results
