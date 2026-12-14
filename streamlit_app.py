"""Nava Jyothisha — Vedic Alerts (Streamlit).

A single-purpose Streamlit app that retains the Alerts tab from the original
Nava Jyothisha workspace: Gochara, Vrata, and Festival alerts for a chosen
date range and location.

Run locally:
    streamlit run streamlit_app.py
"""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, available_timezones

import pandas as pd
import streamlit as st
from streamlit import column_config as colcfg

from alerts import search_all_alerts
from alerts.locations import search_locations
from alerts.telegram import (
    TelegramError,
    build_messages as build_telegram_messages,
    send_messages as send_telegram_messages,
)

# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #

st.set_page_config(
    page_title="Nava Jyothisha · Vedic Alerts",
    page_icon="🔔",
    layout="wide",
    initial_sidebar_state="collapsed",
)

ALERT_TYPES = ("Gochara", "Vrata", "Family", "Festival")

# Default location shown on first load.
DEFAULT_LOCATION = {
    "label": "Visakhapatnam, Andhra Pradesh, India",
    "latitude": 17.6801,
    "longitude": 83.2016,
    "timezone": "Asia/Kolkata",
}
DEFAULT_TIMEZONE = DEFAULT_LOCATION["timezone"]

TYPE_STYLE = {
    "Gochara": "background-color: #e0f2fe; color: #075985; font-weight: 600;",
    "Vrata": "background-color: #fef3c7; color: #92400e; font-weight: 600;",
    "Family": "background-color: #fce7f3; color: #9d174d; font-weight: 600;",
    "Festival": "background-color: #d1fae5; color: #065f46; font-weight: 600;",
}

# --------------------------------------------------------------------------- #
# Styling
# --------------------------------------------------------------------------- #

st.markdown(
    """
    <style>
      :root { --brand: #315efb; --ink: #22263b; --muted: #7d8499; }
      .block-container { padding-top: 2rem; padding-bottom: 2.5rem; max-width: 1200px; }
      .hero {
        background: linear-gradient(120deg, #315efb 0%, #6c8bff 100%);
        border-radius: 20px;
        padding: 1.6rem 1.9rem;
        color: #fff;
        box-shadow: 0 16px 40px rgba(49, 94, 251, 0.22);
        margin-bottom: 1.4rem;
      }
      .hero h1 { margin: 0; font-size: 1.75rem; font-weight: 800; letter-spacing: -0.02em; }
      .hero p { margin: 0.45rem 0 0; font-size: 0.92rem; opacity: 0.92; max-width: 60ch; }
      .hero .badge {
        display: inline-block; margin-bottom: 0.7rem; padding: 0.18rem 0.6rem;
        font-size: 0.7rem; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase;
        background: rgba(255,255,255,0.18); border: 1px solid rgba(255,255,255,0.35);
        border-radius: 999px;
      }
      .panel-title { font-size: 1.05rem; font-weight: 700; color: var(--ink); margin-bottom: 0.15rem; }
      .panel-sub { font-size: 0.82rem; color: var(--muted); margin-bottom: 0.4rem; }
      .footer { margin-top: 2rem; font-size: 0.75rem; color: var(--muted); text-align: center; }
      div[data-testid="stMetric"] {
        background: #fff; border: 1px solid #e6e8f0; border-radius: 14px;
        padding: 0.7rem 0.9rem; box-shadow: 0 6px 18px rgba(55, 62, 126, 0.05);
      }
      div[data-testid="stMetricValue"] { font-size: 1.5rem; }
    </style>
    """,
    unsafe_allow_html=True,
)

# --------------------------------------------------------------------------- #
# Header
# --------------------------------------------------------------------------- #

st.markdown(
    """
    <div class="hero">
      <span class="badge">Nava Jyothisha</span>
      <h1>Vedic Alerts</h1>
      <p>Gochara transits, Vratas, Family occasions, and Festivals for a date range at your chosen
      location — calculated from the Swiss Ephemeris panchang.</p>
    </div>
    """,
    unsafe_allow_html=True,
)

# --------------------------------------------------------------------------- #
# Session defaults
# --------------------------------------------------------------------------- #

def _default_filters() -> dict:
    """Initial state for every filter and result."""
    return {
        "latitude": DEFAULT_LOCATION["latitude"],
        "longitude": DEFAULT_LOCATION["longitude"],
        "timezone": DEFAULT_LOCATION["timezone"],
        "alert_types": list(ALERT_TYPES),
        "start_date": date.today(),
        "end_date": date.today() + timedelta(days=30),
        "results": None,
        "search_meta": None,
        "search_error": "",
        "location_query": "",
        "location_results": [],
        "location_options": [],
        "location_choice": None,
        "location_error": "",
        "location_searched": False,
        "location_label": DEFAULT_LOCATION["label"],
    }


for _key, _value in _default_filters().items():
    st.session_state.setdefault(_key, _value)


def _clear_filters() -> None:
    """Reset every filter and result back to its initial state."""
    for key, value in _default_filters().items():
        st.session_state[key] = value


def _telegram_credentials() -> tuple[str, str]:
    """Read Telegram credentials from the environment or Streamlit secrets."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    try:
        token = token or str(st.secrets.get("TELEGRAM_BOT_TOKEN", "")).strip()
        chat_id = chat_id or str(st.secrets.get("TELEGRAM_CHAT_ID", "")).strip()
    except Exception:  # no secrets file / not configured
        pass
    return token, chat_id


def _apply_location(location: dict) -> None:
    """Copy a looked-up location into the editable coordinate fields."""
    st.session_state["latitude"] = float(location["latitude"])
    st.session_state["longitude"] = float(location["longitude"])
    st.session_state["timezone"] = location["timezone"]
    st.session_state["location_label"] = location.get("label", "")


def _on_location_change() -> None:
    """Apply the selected lookup result to the coordinate fields."""
    choice = st.session_state.get("location_choice")
    for location in st.session_state.get("location_results", []):
        if location["option"] == choice:
            _apply_location(location)
            break


_tz_options = sorted(available_timezones())
if st.session_state["timezone"] not in _tz_options:
    _tz_options.insert(0, st.session_state["timezone"])

# --------------------------------------------------------------------------- #
# Search form
# --------------------------------------------------------------------------- #

st.markdown('<div class="panel-title">Search filters</div>', unsafe_allow_html=True)
st.markdown(
    '<div class="panel-sub">Choose a date range, a location, and the alert types to include.</div>',
    unsafe_allow_html=True,
)

date_col_1, date_col_2 = st.columns(2)
with date_col_1:
    start_date = st.date_input("Start date", key="start_date")
with date_col_2:
    end_date = st.date_input("End date", key="end_date")

lookup_col, lookup_button_col = st.columns([3.4, 1])
with lookup_col:
    st.text_input(
        "Location lookup",
        key="location_query",
        placeholder="Search any place — e.g. Pune, London, New York…",
        help="Uses the free Open-Meteo geocoding API (no API key required).",
    )
with lookup_button_col:
    st.markdown("<div style='height: 1.75rem'></div>", unsafe_allow_html=True)
    lookup_clicked = st.button("Search locations", width="stretch")

if lookup_clicked:
    query = st.session_state["location_query"].strip()
    if not query:
        st.session_state["location_error"] = "Enter a place name to look up."
    else:
        try:
            with st.spinner("Looking up locations…"):
                found = list(search_locations(query))
        except Exception as exc:  # noqa: BLE001 - surface network/API errors
            st.session_state["location_results"] = []
            st.session_state["location_options"] = []
            st.session_state["location_choice"] = None
            st.session_state["location_error"] = f"Could not look up locations: {exc}"
        else:
            st.session_state["location_error"] = ""
            st.session_state["location_searched"] = True
            st.session_state["location_results"] = found
            st.session_state["location_options"] = [loc["option"] for loc in found]
            if found:
                st.session_state["location_choice"] = found[0]["option"]
                _apply_location(found[0])
            else:
                st.session_state["location_choice"] = None

if st.session_state["location_error"]:
    st.warning(st.session_state["location_error"])
elif st.session_state["location_searched"] and not st.session_state["location_options"]:
    st.info("No matching locations found. Try a different spelling or a nearby larger town.")

location_options = st.session_state["location_options"]
if location_options:
    if st.session_state["location_choice"] not in location_options:
        st.session_state["location_choice"] = location_options[0]
    st.selectbox(
        "Select location",
        options=location_options,
        key="location_choice",
        on_change=_on_location_change,
        help="Choose the place. Coordinates and timezone update automatically.",
    )

location_label = st.session_state.get("location_label")
if location_label and st.session_state.get("latitude") is not None and st.session_state.get("longitude") is not None:
    st.caption(f"📍 {location_label}")

alert_types = st.multiselect(
    "Alert types",
    options=list(ALERT_TYPES),
    key="alert_types",
    help="Gochara = planetary transits, Vrata = observance days, Festival = festivals.",
)

coord_col_1, coord_col_2, coord_col_3 = st.columns([1, 1, 1.3])
with coord_col_1:
    latitude = st.number_input(
        "Latitude",
        min_value=-90.0,
        max_value=90.0,
        step=0.0001,
        format="%.4f",
        key="latitude",
    )
with coord_col_2:
    longitude = st.number_input(
        "Longitude",
        min_value=-180.0,
        max_value=180.0,
        step=0.0001,
        format="%.4f",
        key="longitude",
    )
with coord_col_3:
    timezone = st.selectbox("Timezone", options=_tz_options, key="timezone")

if latitude is None or longitude is None:
    st.caption("📍 Enter latitude and longitude, or search for a place above.")

search_col, clear_col = st.columns([3, 1])
with search_col:
    search_clicked = st.button("🔎 Search", type="primary", width="stretch")
with clear_col:
    st.button("🧹 Clear", width="stretch", on_click=_clear_filters)


def _validate(
    start: date,
    end: date,
    lat: float | None,
    lon: float | None,
    tz: str,
) -> str:
    if lat is None or lon is None:
        return (
            "Location details are required. Look up a place and pick a match, "
            "or enter latitude and longitude before searching."
        )
    if not alert_types:
        return "Select at least one alert type."
    if start > end:
        return "The start date must be before or equal to the end date."
    if (end - start).days > 366:
        return "The date range cannot exceed 366 days."
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return "Latitude must be between -90 and 90 and longitude between -180 and 180."
    try:
        ZoneInfo(tz)
    except Exception:
        return f"Unknown timezone: {tz}"
    return ""


if search_clicked:
    lat_value = None if latitude is None else float(latitude)
    lon_value = None if longitude is None else float(longitude)
    error = _validate(start_date, end_date, lat_value, lon_value, timezone)
    if error:
        st.session_state["search_error"] = error
    else:
        st.session_state["search_error"] = ""
        started = datetime.now()
        try:
            with st.spinner("Calculating panchang and transits… this can take a few moments."):
                results = search_all_alerts(
                    start_date.isoformat(),
                    end_date.isoformat(),
                    lat_value,
                    lon_value,
                    timezone,
                )
        except Exception as exc:  # noqa: BLE001 - surface engine errors to the user
            st.session_state["results"] = None
            st.session_state["search_meta"] = None
            st.session_state["search_error"] = f"Could not calculate alerts: {exc}"
        else:
            st.session_state["results"] = results
            st.session_state["search_meta"] = {
                "start": start_date,
                "end": end_date,
                "latitude": lat_value,
                "longitude": lon_value,
                "timezone": timezone,
                "elapsed": (datetime.now() - started).total_seconds(),
            }

if st.session_state["search_error"]:
    st.error(st.session_state["search_error"])

# --------------------------------------------------------------------------- #
# Results
# --------------------------------------------------------------------------- #

results = st.session_state["results"]
if results is None:
    st.info("Set your filters and select **Search** to see results.")
else:
    meta = st.session_state["search_meta"]
    selected = set(st.session_state["alert_types"])
    filtered = [row for row in results if row.get("alert_type") in selected]

    st.divider()
    st.markdown('<div class="panel-title">Results</div>', unsafe_allow_html=True)

    if meta:
        tz_label = meta["timezone"]
        from alerts.festival_alerts import _daily_panchang

        def _panchang_label(d: date, lat: float, lon: float, tz: str) -> str:
            p = _daily_panchang(datetime.combine(d, datetime.min.time()), lat, lon, tz)
            return f"{d:%d %b %Y} - {p['maasa']} Maasa . {p['paksha']} Paksha . {p['tithi']}"

        start_label = _panchang_label(meta["start"], meta["latitude"], meta["longitude"], tz_label)
        end_label = _panchang_label(meta["end"], meta["latitude"], meta["longitude"], tz_label)
        if meta["start"] == meta["end"]:
            range_label = start_label
        else:
            range_label = f"{start_label}  >>  {end_label}"
        location_name = st.session_state.get("location_label") or f"{meta['latitude']:.4f}, {meta['longitude']:.4f}"
        st.caption(range_label)
        st.caption(f"{location_name} [{meta['latitude']:.4f} - {meta['longitude']:.4f}] {tz_label}")

    counts = {t: sum(1 for row in filtered if row.get("alert_type") == t) for t in ALERT_TYPES}
    metric_cols = st.columns(5)
    metric_cols[0].metric("Total alerts", len(filtered))
    metric_cols[1].metric("Gochara", counts["Gochara"])
    metric_cols[2].metric("Vrata", counts["Vrata"])
    metric_cols[3].metric("Family", counts["Family"])
    metric_cols[4].metric("Festival", counts["Festival"])

    if not filtered:
        st.info(
            "No alerts found for the selected date range, location, and alert types. "
            "Try widening the date range or selecting more alert types."
        )
    else:
        table_rows = []
        for row in filtered:
            panchangam = row.get("panchangam") or {}
            try:
                display_date = datetime.strptime(row["date"], "%Y-%m-%d").strftime("%d %b %Y")
            except (KeyError, ValueError):
                display_date = row.get("date", "")
            table_rows.append(
                {
                    "Date": display_date,
                    "Alert Type": row.get("alert_type", ""),
                    "Event Name": row.get("event_name", ""),
                    "Description": row.get("description") or "-",
                    "Panchangam": panchangam.get("summary") or "-",
                }
            )

        df = pd.DataFrame(table_rows)

        def _style_type(value: str) -> str:
            return TYPE_STYLE.get(value, "")

        styler = df.style.set_properties(
            subset=["Event Name", "Description", "Panchangam"],
            **{"white-space": "pre-wrap", "overflow-wrap": "anywhere"},
        )
        try:
            styler = styler.map(_style_type, subset=["Alert Type"])
        except AttributeError:  # pandas < 2.1
            styler = styler.applymap(_style_type, subset=["Alert Type"])

        st.dataframe(
            styler,
            hide_index=True,
            width="stretch",
            row_height=150,
            column_config={
                "Date": colcfg.TextColumn("Date", width=100),
                "Alert Type": colcfg.TextColumn("Alert Type", width=80),
                "Event Name": colcfg.TextColumn("Event Name", width=200),
                "Description": colcfg.TextColumn("Event Description", width=240),
                "Panchangam": colcfg.TextColumn("Panchangam", width=240),
            },
        )

        st.download_button(
            "⬇️ Download CSV",
            data=df.to_csv(index=False).encode("utf-8"),
            file_name=f"vedic-alerts-{meta['start']}_{meta['end']}.csv"
            if meta
            else "vedic-alerts.csv",
            mime="text/csv",
        )

        telegram_token, telegram_chat_id = _telegram_credentials()
        if meta and telegram_token and telegram_chat_id:
            if st.button(
                "📨 Send these alerts to Telegram",
                width="stretch",
                key="send_telegram",
            ):
                try:
                    with st.spinner("Sending to Telegram…"):
                        telegram_messages = build_telegram_messages(
                            filtered,
                            meta["start"],
                            meta["end"],
                            (
                                f"{meta['latitude']:.4f}, {meta['longitude']:.4f}"
                                f" · {meta['timezone']}"
                            ),
                        )
                        send_telegram_messages(telegram_token, telegram_chat_id, telegram_messages)
                except TelegramError as exc:
                    st.error(f"Could not send to Telegram: {exc}")
                else:
                    st.success(f"Sent {len(telegram_messages)} Telegram message(s).")
        elif meta:
            st.caption(
                "Tip: add `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` to your "
                "environment or `.streamlit/secrets.toml` to enable "
                "**Send to Telegram** here. The same secrets power the daily "
                "GitHub Actions alert."
            )

        with st.expander("View detailed panchangam"):
            for row in filtered:
                p = row.get("panchangam") or {}
                st.markdown(
                    f"**{row.get('date', '')} · {row.get('alert_type', '')} · "
                    f"{row.get('event_name', '')}**"
                )
                st.text(p.get("display") or p.get("summary") or "—")
                st.markdown("---")

st.markdown(
    '<div class="footer">Sources: <code>alerts/data/transit-alerts.json</code>, '
    '<code>alerts/data/vrata-alerts.json</code>, <code>alerts/data/family-alerts.json</code>, '
    'and <code>alerts/data/festival-alerts.json</code> · '
    'Positions: Swiss Ephemeris (Lahiri sidereal)</div>',
    unsafe_allow_html=True,
)
