"""Send Vedic alert reports to WhatsApp via Meta's Cloud API.

Two delivery modes are supported:

``group``
    ``recipient_type="group"`` with a Groups API group id. This requires a
    WhatsApp Cloud API number with an **Official Business Account (OBA)**, and
    the group must have been created through Meta's Groups API. Ordinary
    consumer groups cannot be targeted by a bot.

``individual``
    A normal Cloud API recipient (E.164 phone number). Business-initiated
    messages outside the 24-hour service window require an approved template;
    this module sends free-form text, so it is best used right after the
    recipient messages the business.

Environment/secret contract (names configurable in ``config.json``):
    WHATSAPP_ACCESS_TOKEN      Permanent Cloud API access token
    WHATSAPP_PHONE_NUMBER_ID   Cloud API phone number id
    WHATSAPP_GROUP_ID          Groups API group id (group mode)
    WHATSAPP_TO                E.164 recipient number (individual mode)

Docs: https://developers.facebook.com/docs/whatsapp/cloud-api
"""

from __future__ import annotations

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

GRAPH_API = "https://graph.facebook.com"
DEFAULT_API_VERSION = "v27.0"
DEFAULT_MAX_CHARS = 3500  # WhatsApp text bodies are limited to 4096 characters.


class WhatsAppError(RuntimeError):
    """Raised when a message cannot be delivered to WhatsApp."""


def build_blocks(
    rows: Iterable[dict],
    start: date,
    end: date,
    location_name: str,
    title: str = "Nava Jyothisha — Vedic Alerts",
    max_description_chars: int = 240,
) -> list[str]:
    """Build WhatsApp text blocks (header + one block per date)."""
    grouped = group_by_date(rows)

    header = (
        f"🔔 *{title}*\n"
        f"_{format_date(start.isoformat())} → {format_date(end.isoformat())}"
        f" · {location_name}_"
    )
    blocks = [header]

    for day in sorted(grouped):
        lines = [f"*{format_date(day)}*"]

        summary = ""
        for row in grouped[day]:
            summary = summary or panchangam_summary(row.get("panchangam"))
        if summary:
            lines.append(f"_{summary}_")

        for row in order_day_rows(grouped[day]):
            alert_type = str(row.get("alert_type", ""))
            emoji = TYPE_EMOJI.get(alert_type, "•")
            name = str(row.get("event_name") or "")
            lines.append(f"{emoji} *{alert_type}* — {name}")
            description = truncate(row.get("description"), max_description_chars)
            if description and description != "-":
                lines.append(f"    {description}")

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
    phone_number_id: str,
    to: str,
    text: str,
    api_version: str = DEFAULT_API_VERSION,
    mode: str = "group",
    timeout: int = 20,
) -> dict:
    """Send one text message through the WhatsApp Cloud API."""
    if not token:
        raise WhatsAppError("WHATSAPP_ACCESS_TOKEN is not set.")
    if not phone_number_id:
        raise WhatsAppError("WHATSAPP_PHONE_NUMBER_ID is not set.")
    if not to:
        raise WhatsAppError("A WhatsApp group id or recipient number is required.")
    if not text.strip():
        raise WhatsAppError("Refusing to send an empty message.")

    mode = str(mode or "group").lower()
    if mode not in {"group", "individual"}:
        raise WhatsAppError(f"Unsupported WhatsApp mode: {mode}")

    payload: dict = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "text",
        "text": {"body": text},
    }
    if mode == "group":
        payload["recipient_type"] = "group"

    url = f"{GRAPH_API}/{api_version}/{phone_number_id}/messages"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    try:
        response = requests.post(url, json=payload, headers=headers, timeout=timeout)
    except requests.RequestException as exc:  # do not leak the token in the URL
        raise WhatsAppError(
            f"Could not reach WhatsApp ({exc.__class__.__name__})."
        ) from None

    try:
        data = response.json()
    except ValueError:
        data = {}

    error = data.get("error") if isinstance(data, dict) else None
    if response.status_code != 200 or error:
        description = ""
        if isinstance(error, dict):
            description = error.get("message") or error.get("error_user_msg") or ""
        description = description or response.text[:300]
        raise WhatsAppError(
            f"WhatsApp rejected the message (HTTP {response.status_code}): {description}"
        )
    return data


def send_messages(
    token: str,
    phone_number_id: str,
    to: str,
    messages: Sequence[str],
    api_version: str = DEFAULT_API_VERSION,
    mode: str = "group",
    timeout: int = 20,
) -> list[dict]:
    """Send several messages in order; stop and raise on the first failure."""
    return [
        send_message(
            token,
            phone_number_id,
            to,
            message,
            api_version=api_version,
            mode=mode,
            timeout=timeout,
        )
        for message in messages
    ]
