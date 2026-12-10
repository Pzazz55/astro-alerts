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
    chunk_blocks,
    format_date,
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
) -> list[str]:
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
