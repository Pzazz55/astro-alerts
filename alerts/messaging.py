"""Shared helpers for building alert messages."""

from __future__ import annotations

from datetime import datetime
from typing import Iterable, Sequence

from .festival_alerts import WEEKDAYS

TYPE_EMOJI = {
    "Gochara": "🪐",
    "Vrata": "🌙",
    "Family": "👨‍👩‍👧‍👦",
    "Festival": "🎉",
}
TYPE_ORDER = {"Festival": 0, "Gochara": 1, "Vrata": 2, "Family": 3}

ENGLISH_WEEKDAYS = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)


def format_date(value: str) -> str:
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return str(value)
    return f"{parsed.strftime('%d %b %Y')} ({WEEKDAYS[parsed.weekday()]} Vara)"


def format_day(value: str) -> str:
    """Format a date as ``13 Dec 2026 (Sunday)`` for Telegram headers."""
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return str(value)
    return f"{parsed.strftime('%d %b %Y')} ({ENGLISH_WEEKDAYS[parsed.weekday()]})"


def truncate(value: object, limit: int) -> str:
    text = " ".join(str(value or "").split())
    if limit and len(text) > limit:
        return text[: max(1, limit - 1)].rstrip() + "…"
    return text


def panchangam_summary(panchangam: object) -> str:
    if not isinstance(panchangam, dict):
        return ""
    return " ".join(str(panchangam.get("summary") or "").split())


def group_by_date(rows: Iterable[dict]) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for row in rows:
        grouped.setdefault(str(row.get("date", "")), []).append(row)
    return grouped


def order_day_rows(rows: Iterable[dict]) -> list[dict]:
    return sorted(
        rows,
        key=lambda row: (
            TYPE_ORDER.get(str(row.get("alert_type")), 9),
            str(row.get("event_name", "")),
        ),
    )


def chunk_blocks(blocks: Sequence[str], max_chars: int) -> list[str]:
    """Pack text blocks into messages that stay under ``max_chars``."""
    if max_chars < 200:
        raise ValueError("max_chars must be at least 200")

    messages: list[str] = []
    current = ""
    for block in blocks:
        # A single oversized block is split on line boundaries.
        parts: list[str] = []
        if len(block) > max_chars:
            line_buffer = ""
            for line in block.splitlines():
                candidate = f"{line_buffer}\n{line}" if line_buffer else line
                if len(candidate) > max_chars and line_buffer:
                    parts.append(line_buffer)
                    line_buffer = line
                else:
                    line_buffer = candidate
            if line_buffer:
                parts.append(line_buffer)
        else:
            parts = [block]

        for part in parts:
            candidate = f"{current}\n\n{part}" if current else part
            if len(candidate) > max_chars and current:
                messages.append(current)
                current = part
            else:
                current = candidate

    if current:
        messages.append(current)
    return messages
