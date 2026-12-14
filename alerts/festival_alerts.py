from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from math import floor
from pathlib import Path
from zoneinfo import ZoneInfo

import swisseph as swe

# Panchanga constants (ported from the original FastAPI backend so this
# module stays fully self-contained for Streamlit deployment).
RASI_NAMES = (
    "Mesha",
    "Vrushaba",
    "Mithuna",
    "Kataka",
    "Simha",
    "Kanya",
    "Tula",
    "Vrischika",
    "Dhanu",
    "Makara",
    "Kumba",
    "Meena",
)
WEEKDAYS = (
    "Soma",
    "Mangala",
    "Budha",
    "Guru",
    "Shukra",
    "Shani",
    "Bhanu",
)
NAKSHATRAS = (
    "Ashwini",
    "Bharani",
    "Krittika",
    "Rohini",
    "Mrigashira",
    "Ardra",
    "Punarvasu",
    "Pushya",
    "Ashlesha",
    "Magha",
    "Purva Phalguni",
    "Uttara Phalguni",
    "Hasta",
    "Chitra",
    "Swati",
    "Vishakha",
    "Anuradha",
    "Jyeshtha",
    "Mula",
    "Purva Ashadha",
    "Uttara Ashadha",
    "Shravana",
    "Dhanishta",
    "Shatabhisha",
    "Purva Bhadrapada",
    "Uttara Bhadrapada",
    "Revati",
)
NAKSHATRA_SPAN = 360.0 / 27.0
TITHI_NAMES = (
    "Pratipat",
    "Dvitiya",
    "Tritiya",
    "Chaturthi",
    "Panchami",
    "Shashthi",
    "Saptami",
    "Ashtami",
    "Navami",
    "Dashami",
    "Ekadashi",
    "Dwadashi",
    "Trayodashi",
    "Chaturdashi",
    "Purnima",
    "Pratipat",
    "Dvitiya",
    "Tritiya",
    "Chaturthi",
    "Panchami",
    "Shashthi",
    "Saptami",
    "Ashtami",
    "Navami",
    "Dashami",
    "Ekadashi",
    "Dwadashi",
    "Trayodashi",
    "Chaturdashi",
    "Amavasya",
)
YOGA_NAMES = (
    "Vishkambha",
    "Priti",
    "Ayushman",
    "Saubhagya",
    "Shobhana",
    "Atiganda",
    "Sukarma",
    "Dhriti",
    "Shula",
    "Ganda",
    "Vriddhi",
    "Dhruva",
    "Vyaghata",
    "Harshana",
    "Vajra",
    "Siddhi",
    "Vyatipata",
    "Variyana",
    "Parigha",
    "Shiva",
    "Siddha",
    "Sadhya",
    "Shubha",
    "Shukla",
    "Brahma",
    "Indra",
    "Vaidhriti",
)
KARANA_MOVABLE = ("Bava", "Balava", "Kaulava", "Taitila", "Garaja", "Vanija", "Vishti")
KARANA_FIXED = {
    0: "Kimstughna",
    57: "Shakuni",
    58: "Chatushpada",
    59: "Naga",
}


def _panchanga(sun_longitude: float, moon_longitude: float) -> dict:
    elongation = (moon_longitude - sun_longitude) % 360.0
    tithi_index = min(floor(elongation / 12.0), 29)
    tithi_position = (elongation % 12.0) / 12.0
    yoga_longitude = (sun_longitude + moon_longitude) % 360.0
    yoga_index = min(floor(yoga_longitude / NAKSHATRA_SPAN), 26)
    yoga_position = (yoga_longitude % NAKSHATRA_SPAN) / NAKSHATRA_SPAN
    karana_index = min(floor(elongation / 6.0), 59)
    moon_nakshatra_index = min(floor(moon_longitude / NAKSHATRA_SPAN), 26)
    moon_nakshatra_position = (moon_longitude % NAKSHATRA_SPAN) / NAKSHATRA_SPAN
    paksha = "Shukla" if tithi_index < 15 else "Krishna"
    tithi_name = TITHI_NAMES[tithi_index]
    yoga_name = YOGA_NAMES[yoga_index]
    karana_name = KARANA_FIXED.get(
        karana_index,
        KARANA_MOVABLE[(karana_index - 1) % len(KARANA_MOVABLE)],
    )
    if karana_name == "Shakuni":
        karana_name = "Sakuna"
    return {
        "tithi": {
            "name": f"{paksha} {tithi_name}",
            "percent_left": round((1.0 - tithi_position) * 100.0, 2),
        },
        "nakshatra": {
            "name": NAKSHATRAS[moon_nakshatra_index],
            "percent_left": round((1.0 - moon_nakshatra_position) * 100.0, 2),
        },
        "yoga": {
            "name": yoga_name,
            "percent_left": round((1.0 - yoga_position) * 100.0, 2),
        },
        "karana": {
            "name": karana_name,
            "percent_left": round(
                (1.0 - (elongation % 6.0) / 6.0) * 100.0,
                2,
            ),
        },
    }


ALERTS_PATH = Path(__file__).resolve().parent / "data" / "festival-alerts.json"

TITHI_ALIASES = {
    "pratipada": "Pratipat",
    "pratipat": "Pratipat",
    "dwithiya": "Dvitiya",
    "dwitiya": "Dvitiya",
    "dvitiya": "Dvitiya",
    "trithiya": "Tritiya",
    "tritiya": "Tritiya",
    "chaturthi": "Chaturthi",
    "panchami": "Panchami",
    "shasthi": "Shashthi",
    "shashthi": "Shashthi",
    "sashti": "Shashthi",
    "saptami": "Saptami",
    "ashtami": "Ashtami",
    "navami": "Navami",
    "dashami": "Dashami",
    "ekadasi": "Ekadashi",
    "ekadashi": "Ekadashi",
    "dwadashi": "Dwadashi",
    "dvadasi": "Dwadashi",
    "thrayodashi": "Trayodashi",
    "trayodashi": "Trayodashi",
    "triayodashi": "Trayodashi",
    "triyodashi": "Trayodashi",
    "tryodashi": "Trayodashi",
    "chaturdashi": "Chaturdashi",
    "poornima": "Purnima",
    "purnima": "Purnima",
    "pournami": "Purnima",
    "poorinma": "Purnima",
    "poorinima": "Purnima",
    "amavasya": "Amavasya",
}

NAKSHATRA_ALIASES = {
    "kritika": "Krittika",
    "krithika": "Krittika",
    "p.bhadrapad": "Purva Bhadrapada",
    "u.bhadrapad": "Uttara Bhadrapada",
    "p.bhadrapada": "Purva Bhadrapada",
    "u.bhadrapada": "Uttara Bhadrapada",
    "purvabhadra": "Purva Bhadrapada",
    "uttarabhadra": "Uttara Bhadrapada",
}

VARA_ALIASES = {
    "sunday": "Bhanu",
    "monday": "Soma",
    "tuesday": "Mangala",
    "wednesday": "Budha",
    "thursday": "Guru",
    "friday": "Shukra",
    "saturday": "Shani",
    "bhanu": "Bhanu",
    "ravi": "Bhanu",
    "soma": "Soma",
    "mangala": "Mangala",
    "budha": "Budha",
    "guru": "Guru",
    "shukra": "Shukra",
    "shani": "Shani",
    "sani": "Shani",
}

# Amanta lunar month: name is determined by the Sun's sidereal sign at the
# Amavasya (new moon) that begins the lunar month. This keeps the month name
# stable across a sankranti that falls mid-month (the regular lunar month rule)
# and supports adhika (no sankranti) / kshaya/shoonya (two sankrantis) months.
AMANTA_MONTH_BY_SUN_SIGN = {
    0: "Chaitra",       # Sun in Mesha at Amavasya-start -> Chaitra
    1: "Vaishakha",     # Sun in Vrishabha
    2: "Jyeshtha",      # Sun in Mithuna
    3: "Ashadha",       # Sun in Karka
    4: "Shravana",      # Sun in Simha
    5: "Bhadrapada",    # Sun in Kanya
    6: "Ashwija",       # Sun in Tula (Ashwin/Aswayuja)
    7: "Kartika",       # Sun in Vrischika
    8: "Margashirsha",  # Sun in Dhanu
    9: "Pushya",        # Sun in Makara (Pausha)
    10: "Magha",        # Sun in Kumbha
    11: "Phalguna",     # Sun in Meena
}

MAASA_ALIASES = {
    "pausha": "Pushya",
    "pushya": "Pushya",
    "pousha": "Pushya",
    "ashwin": "Ashwija",
    "aswayuja": "Ashwija",
    "ashwin (aswayuja)": "Ashwija",
    "ashwija": "Ashwija",
    "asvija": "Ashwija",
    "margashirsha": "Margashirsha",
    "margasira": "Margashirsha",
    "margashira": "Margashirsha",
    "margasirsha": "Margashirsha",
    "shravana": "Shravana",
    "sravana": "Shravana",
    "vaishakha": "Vaishakha",
    "vaisakha": "Vaishakha",
    "visakha": "Vaishakha",
    "bhadrapada": "Bhadrapada",
    "badhrapada": "Bhadrapada",
}


def _norm(value: object) -> str:
    if value is None:
        return ""
    v = str(value).strip()
    if not v or v.lower() == "n/a":
        return ""
    return v


def _norm_tithi(value: object) -> str:
    v = _norm(value)
    if not v:
        return ""
    if ". " in v:
        v = v.split(". ", 1)[1]
    return TITHI_ALIASES.get(v.strip().lower(), v.strip())


def _norm_nakshatra(value: object) -> str:
    v = _norm(value)
    if not v:
        return ""
    return NAKSHATRA_ALIASES.get(v.strip().lower(), v.strip())


def _norm_vara(value: object) -> str:
    v = _norm(value)
    if not v:
        return ""
    key = v.strip().lower()
    if key.endswith(" vara"):
        key = key[: -len(" vara")].strip()
    return VARA_ALIASES.get(key, v.strip())


RASI_ALIASES = {
    "dhanus": "Dhanu",
    "dhanu": "Dhanu",
    "vrishabha": "Vrushaba",
    "vrushaba": "Vrushaba",
    "karka": "Kataka",
    "kataka": "Kataka",
    "kumbha": "Kumba",
    "kumba": "Kumba",
}


def _norm_rasi(value: object) -> str:
    v = _norm(value)
    if not v:
        return ""
    key = v.strip().lower()
    for name in RASI_NAMES:
        if name.lower() == key:
            return name
    return RASI_ALIASES.get(key, v.strip())


def _as_int(value: object, default: int = 0) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


@lru_cache(maxsize=1)
def _load_rules() -> list[dict]:
    with ALERTS_PATH.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    rules: list[dict] = []
    for row in data:
        name = _norm(row.get("Festival Name"))
        if not name:
            continue
        related: list[dict] = []
        for rel in row.get("Related Festivals") or []:
            if not isinstance(rel, dict):
                continue
            rel_name = _norm(rel.get("Festival Name") or rel.get("Event Name"))
            if not rel_name:
                continue
            related.append(
                {
                    "festival": rel_name,
                    "offset": _as_int(rel.get("Offset")),
                    "recommendation": _norm(rel.get("Recommendation", "")),
                }
            )
        rules.append(
            {
                "festival": name,
                "paksha": _norm(row.get("Paksha")),
                "tithi": _norm_tithi(row.get("Tithi", "")),
                "vara": _norm_vara(row.get("Vara", "")),
                "nakshatra": _norm_nakshatra(row.get("Nakshatra", "")),
                "karana": _norm(row.get("Karna", row.get("Karana", ""))),
                "yoga": _norm(row.get("Yoga", "")),
                "maasa": _norm(row.get("Maasa", "")),
                "graha": _norm(row.get("Graha")),
                "rasis": _norm_list(row.get("Rasi"), _norm_rasi),
                "offset": _as_int(row.get("Offset")),
                "related": related,
                "recommendation": _norm(row.get("Recommendation", row.get("recommendation", ""))),
            }
        )
    return rules


def _sidereal_sun_moon(jd: float) -> tuple[float, float]:
    swe.set_sid_mode(swe.SIDM_LAHIRI)
    flags = swe.FLG_SWIEPH | swe.FLG_SPEED
    ayan = swe.get_ayanamsa_ut(jd)
    sun = (swe.calc_ut(jd, swe.SUN, flags)[0][0] - ayan) % 360.0
    moon = (swe.calc_ut(jd, swe.MOON, flags)[0][0] - ayan) % 360.0
    return sun, moon


def _tithi_angle(jd: float) -> float:
    sun, moon = _sidereal_sun_moon(jd)
    return (moon - sun) % 360.0


def _nakshatra_angle(jd: float) -> float:
    _, moon = _sidereal_sun_moon(jd)
    return moon % 360.0


def _yoga_angle(jd: float) -> float:
    sun, moon = _sidereal_sun_moon(jd)
    return (sun + moon) % 360.0


def _karana_angle(jd: float) -> float:
    sun, moon = _sidereal_sun_moon(jd)
    return (moon - sun) % 360.0


def _angle_in_span(jd: float, get_angle, span: float) -> float:
    # position within current span [0, span)
    return get_angle(jd) % span


def _rate_per_day(jd: float, get_angle, span: float) -> float:
    a0 = get_angle(jd) % 360.0
    a1 = get_angle(jd + 1.0 / 24.0) % 360.0
    delta = a1 - a0
    if delta < -180:
        delta += 360.0
    if delta > 180:
        delta -= 360.0
    rate = delta * 24.0  # degrees per day
    if rate <= 1e-6:
        # fallback to mean rates
        if get_angle is _nakshatra_angle:
            rate = 13.176
        elif get_angle is _yoga_angle:
            rate = 14.162
        else:
            rate = 12.1906
    return rate


def _bisect_boundary(jd_lo: float, jd_hi: float, get_angle, span: float, target_offset: float) -> float:
    # find jd where (get_angle(jd) % span) crosses target_offset (0 or span boundary)
    # target_offset is 0.0 for segment start, span for segment end (we compare to span via <)
    # We detect crossing by checking segment index change.
    for _ in range(40):
        mid = (jd_lo + jd_hi) / 2.0
        a_lo = get_angle(jd_lo) % 360.0
        a_mid = get_angle(mid) % 360.0
        a_hi = get_angle(jd_hi) % 360.0
        # normalize relative to target boundary
        # boundary at k*span
        k_lo = floor(a_lo / span)
        k_mid = floor(a_mid / span)
        k_hi = floor(a_hi / span)
        # handle 360 wrap: treat as continuous by unwrapping mid/hi near lo
        if k_hi != k_lo or (a_hi % span) < (a_lo % span):
            # boundary lies between lo and hi
            if k_mid != k_lo or (a_mid % span) < (a_lo % span):
                jd_hi = mid
            else:
                jd_lo = mid
        else:
            # no index change detected (shouldn't happen) - narrow toward hi
            jd_lo = mid
        if (jd_hi - jd_lo) * 24.0 * 60.0 < 1.0:  # < 1 minute
            break
    return (jd_lo + jd_hi) / 2.0


def _find_window(jd_noon: float, get_angle, span: float) -> tuple[float, float]:
    a0 = get_angle(jd_noon) % 360.0
    pos_in_span = a0 % span
    rate = _rate_per_day(jd_noon, get_angle, span)  # degrees per day
    # estimate start/end
    start_est = jd_noon - (pos_in_span / rate)
    end_est = jd_noon + ((span - pos_in_span) / rate)
    # clamp search range
    start_lo = start_est - 0.25
    start_hi = min(jd_noon, start_est + 0.25)
    end_lo = max(jd_noon, end_est - 0.25)
    end_hi = end_est + 0.25
    try:
        start_jd = _bisect_boundary(start_lo, start_hi, get_angle, span, 0.0)
    except Exception:
        start_jd = start_est
    try:
        end_jd = _bisect_boundary(end_lo, end_hi, get_angle, span, span)
    except Exception:
        end_jd = end_est
    # sanity
    if start_jd >= jd_noon:
        start_jd = start_est
    if end_jd <= jd_noon:
        end_jd = end_est
    return start_jd, end_jd


def _format_jd(jd: float, tz_name: str) -> str:
    # swe.jdut1_to_utc gives (year, month, day, hour, min, sec)
    y, m, d, h, mi, sec = swe.jdut1_to_utc(jd, swe.GREG_CAL)
    sec_int = int(floor(sec))
    micro = int(round((sec - sec_int) * 1_000_000))
    if micro >= 1_000_000:
        sec_int += 1
        micro = 0
    if sec_int >= 60:
        sec_int -= 60
        mi += 1
    if mi >= 60:
        mi -= 60
        h += 1
    dt_utc = datetime(y, m, d, h, mi, sec_int, micro, tzinfo=timezone.utc)
    local = dt_utc.astimezone(ZoneInfo(tz_name))
    day = local.day
    month = local.strftime("%b")
    year = local.year
    time_str = local.strftime("%I:%M %p").lstrip("0")
    return f"{day} {month} {year} {time_str}"


def _tz_abbr_jd(jd: float, tz_name: str) -> str:
    """Return the short timezone name (e.g. IST, EST) for a Julian Day."""
    try:
        return _jd_to_local_datetime(jd, tz_name).tzname() or ""
    except Exception:
        return ""


def _with_window(name: str, jd_noon: float, get_angle, span: float, tz_name: str) -> str:
    try:
        start_jd, end_jd = _find_window(jd_noon, get_angle, span)
        window = f"{_format_jd(start_jd, tz_name)} - {_format_jd(end_jd, tz_name)}"
        abbr = _tz_abbr_jd(end_jd, tz_name)
        if abbr:
            window = f"{window} {abbr}"
        return f"{name} [{window}]"
    except Exception:
        return name


def _format_time_jd(jd: float, tz_name: str) -> str:
    y, m, d, h, mi, sec = swe.jdut1_to_utc(jd, swe.GREG_CAL)
    sec_int = int(floor(sec))
    micro = int(round((sec - sec_int) * 1_000_000))
    if micro >= 1_000_000:
        sec_int += 1
        micro = 0
    if sec_int >= 60:
        sec_int -= 60
        mi += 1
    if mi >= 60:
        mi -= 60
        h += 1
    dt_utc = datetime(y, m, d, h, mi, sec_int, micro, tzinfo=timezone.utc)
    local = dt_utc.astimezone(ZoneInfo(tz_name))
    return local.strftime("%I:%M %p").lstrip("0")


def _sunrise_jd(jd_noon: float, latitude: float, longitude: float) -> float | None:
    """Julian Day of sunrise for the local day at the given location."""
    geopos = (float(longitude), float(latitude), 0.0)
    flags = swe.FLG_SWIEPH
    try:
        res, tret = swe.rise_trans(jd_noon - 0.5, swe.SUN, swe.CALC_RISE, geopos, 0.0, 0.0, flags)
        if res == 0:
            return float(tret[0])
    except Exception:
        return None
    return None


def _sunset_jd(jd_noon: float, latitude: float, longitude: float) -> float | None:
    """Julian Day of sunset for the local day at the given location."""
    geopos = (float(longitude), float(latitude), 0.0)
    flags = swe.FLG_SWIEPH
    try:
        res, tret = swe.rise_trans(jd_noon - 0.5, swe.SUN, swe.CALC_SET, geopos, 0.0, 0.0, flags)
        if res == 0:
            return float(tret[0])
    except Exception:
        return None
    return None


def _sunrise_sunset(jd_noon: float, latitude: float, longitude: float, tz_name: str) -> tuple[str, str]:
    # Compute sunrise/sunset for the local day at the given location.
    sr = _sunrise_jd(jd_noon, latitude, longitude)
    ss = _sunset_jd(jd_noon, latitude, longitude)
    sunrise = _format_time_jd(sr, tz_name) if sr is not None else ""
    sunset = _format_time_jd(ss, tz_name) if ss is not None else ""
    return sunrise, sunset


def _sun_longitude(jd: float) -> float:
    sun, _ = _sidereal_sun_moon(jd)
    return sun % 360.0


def _find_prev_new_moon(jd: float) -> float:
    # New moon when tithi elongation (moon-sun)%360 crosses 0. Scanning (rather
    # than a linear-rate estimate) guarantees the root is actually bracketed.
    step = 0.5
    t = jd
    prev_t = jd
    prev_angle = _tithi_angle(jd)
    limit = jd - 40.0
    while t > limit:
        t -= step
        angle = _tithi_angle(t)
        if angle > prev_angle:  # going backwards, wrapped 0 -> 360
            lo, hi = t, prev_t
            for _ in range(60):
                mid = (lo + hi) / 2.0
                if _tithi_angle(mid) > 180.0:
                    lo = mid
                else:
                    hi = mid
                if (hi - lo) * 24 * 60 < 1.0:
                    break
            return (lo + hi) / 2.0
        prev_t = t
        prev_angle = angle
    return jd - 29.5


def _find_next_new_moon(jd: float) -> float:
    # New moon when tithi elongation (moon-sun)%360 crosses 0. Scan forward
    # until the angle wraps (360 -> 0), then bisect inside that bracket.
    step = 0.5
    t = jd
    prev_t = jd
    prev_angle = _tithi_angle(jd)
    limit = jd + 40.0
    while t < limit:
        t += step
        angle = _tithi_angle(t)
        if angle < prev_angle:  # wrapped 360 -> 0
            lo, hi = prev_t, t
            for _ in range(60):
                mid = (lo + hi) / 2.0
                if _tithi_angle(mid) > 180.0:
                    lo = mid
                else:
                    hi = mid
                if (hi - lo) * 24 * 60 < 1.0:
                    break
            return (lo + hi) / 2.0
        prev_t = t
        prev_angle = angle
    return jd + 29.5


def _find_sankranti_between(jd_start: float, jd_end: float) -> list[tuple[float, int]]:
    # Find sun sign ingresses (sankrantis) between jd_start and jd_end.
    results: list[tuple[float, int]] = []
    step = 0.5  # days
    t = jd_start
    prev_sign = int(floor(_sun_longitude(t) / 30.0)) % 12
    while t < jd_end:
        t2 = min(t + step, jd_end)
        sign2 = int(floor(_sun_longitude(t2) / 30.0)) % 12
        if sign2 != prev_sign:
            # bisection for crossing
            lo, hi = t, t2
            target_sign = sign2
            for _ in range(40):
                mid = (lo + hi) / 2.0
                s_mid = int(floor(_sun_longitude(mid) / 30.0)) % 12
                if s_mid == prev_sign:
                    lo = mid
                else:
                    hi = mid
                    target_sign = s_mid
                if (hi - lo) * 24 * 60 < 1.0:
                    break
            jd_cross = (lo + hi) / 2.0
            entered_sign = int(floor(_sun_longitude(jd_cross + 0.01) / 30.0)) % 12
            results.append((jd_cross, entered_sign))
            prev_sign = entered_sign
        else:
            prev_sign = sign2
        t = t2
    return results


def _amanta_maasa(jd: float) -> str:
    # Regular Amanta lunar month: named by the sankranti (sun sign ingress) that
    # occurs within the lunar month [prev amavasya, next amavasya).
    # - 1 sankranti => normal month name for that entered sign.
    # - 0 sankrantis => Adhika maasa (name of next sankranti's month).
    # - 2 sankrantis => Kshaya/shoonya maasa (a month is skipped; name by the
    #   second sankranti, flagged as Kshaya context by callers if needed).
    prev_am = _find_prev_new_moon(jd)
    next_am = _find_next_new_moon(jd)
    sankrantis = _find_sankranti_between(prev_am, next_am)

    if len(sankrantis) == 1:
        entered_sign = sankrantis[0][1]
        return AMANTA_MONTH_BY_SUN_SIGN[entered_sign]
    if len(sankrantis) == 0:
        # Adhika: no sankranti in this lunar month; name follows next sankranti
        next_sanks = _find_sankranti_between(next_am, next_am + 40.0)
        if next_sanks:
            return f"Adhika {AMANTA_MONTH_BY_SUN_SIGN[next_sanks[0][1]]}"
        # fallback to sun sign at midpoint
        sign = int(floor(_sun_longitude((prev_am + next_am) / 2.0) / 30.0)) % 12
        return f"Adhika {AMANTA_MONTH_BY_SUN_SIGN[sign]}"
    # 2+ sankrantis: kshaya/shoonya - two solar ingresses within one lunar month.
    # Use the primary (latter) sankranti for the month name and mark as Kshaya.
    entered_sign = sankrantis[-1][1]
    return f"Kshaya {AMANTA_MONTH_BY_SUN_SIGN[entered_sign]}"


def _jd_noon_local(day: datetime, tz_name: str) -> float:
    tz = ZoneInfo(tz_name)
    local_noon = day.replace(hour=12, minute=0, second=0, microsecond=0, tzinfo=tz)
    utc = local_noon.astimezone(timezone.utc)
    return swe.julday(
        utc.year,
        utc.month,
        utc.day,
        utc.hour + utc.minute / 60.0 + utc.second / 3600.0 + utc.microsecond / 3_600_000_000,
    )


def _jd_for_local_time(day: datetime, tz_name: str, hour: int, minute: int = 0, second: int = 0) -> float:
    tz = ZoneInfo(tz_name)
    local_dt = day.replace(hour=hour, minute=minute, second=second, microsecond=0, tzinfo=tz)
    utc = local_dt.astimezone(timezone.utc)
    return swe.julday(
        utc.year,
        utc.month,
        utc.day,
        utc.hour + utc.minute / 60.0 + utc.second / 3600.0 + utc.microsecond / 3_600_000_000,
    )


def _panchang_at_jd(day: datetime, jd: float, latitude: float, longitude: float, tz_name: str) -> dict:
    tz = ZoneInfo(tz_name)
    local_noon = day.replace(hour=12, minute=0, second=0, microsecond=0, tzinfo=tz)
    swe.set_sid_mode(swe.SIDM_LAHIRI)
    flags = swe.FLG_SWIEPH | swe.FLG_SPEED
    sun = (swe.calc_ut(jd, swe.SUN, flags)[0][0] - swe.get_ayanamsa_ut(jd)) % 360.0
    moon = (swe.calc_ut(jd, swe.MOON, flags)[0][0] - swe.get_ayanamsa_ut(jd)) % 360.0
    pan = _panchanga(sun, moon)
    tithi_name = pan["tithi"]["name"]  # e.g. "Shukla Pratipat"
    parts = tithi_name.split(" ", 1)
    paksha = parts[0] if len(parts) == 2 else ""
    tithi = parts[1] if len(parts) == 2 else tithi_name
    vara = WEEKDAYS[local_noon.weekday()]  # Monday=0
    maasa = _amanta_maasa(jd)

    tithi_full = _with_window(tithi, jd, _tithi_angle, 12.0, tz_name)
    nak_full = _with_window(pan["nakshatra"]["name"], jd, _nakshatra_angle, NAKSHATRA_SPAN, tz_name)
    yoga_full = _with_window(pan["yoga"]["name"], jd, _yoga_angle, NAKSHATRA_SPAN, tz_name)
    karana_full = _with_window(pan["karana"]["name"], jd, _karana_angle, 6.0, tz_name)
    jd_noon = _jd_noon_local(day, tz_name)
    sunrise, sunset = _sunrise_sunset(jd_noon, latitude, longitude, tz_name)
    tz_abbr = day.tzname() or ""
    tz_suffix = f" {tz_abbr}" if tz_abbr else ""
    vara_full = (
        f"{vara} [Sunrise {sunrise} - Sunset {sunset}{tz_suffix}]"
        if sunrise and sunset
        else vara
    )

    return {
        "paksha": paksha,
        "tithi": tithi,
        "nakshatra": pan["nakshatra"]["name"],
        "yoga": pan["yoga"]["name"],
        "karana": pan["karana"]["name"],
        "vara": vara,
        "maasa": maasa,
        "tithi_display": tithi_full,
        "nakshatra_display": nak_full,
        "yoga_display": yoga_full,
        "karana_display": karana_full,
        "vara_display": vara_full,
        "tz_abbr": tz_abbr,
    }


@lru_cache(maxsize=4096)
def _daily_panchang(day: datetime, latitude: float, longitude: float, tz_name: str) -> dict:
    jd = _jd_noon_local(day, tz_name)
    return _panchang_at_jd(day, jd, latitude, longitude, tz_name)


def _panchang_for_kala(day: datetime, latitude: float, longitude: float, tz_name: str, kala: str) -> dict:
    # Night: tithi should prevail in the night on that day (evaluated at 22:00 local).
    # Morning (default): tithi should prevail at sunrise (regular logic).
    k = (kala or "").strip().lower()
    jd_noon = _jd_noon_local(day, tz_name)
    if k == "night":
        jd = _jd_for_local_time(day, tz_name, 22, 0, 0)
    else:
        sr = _sunrise_jd(jd_noon, latitude, longitude)
        jd = sr if sr is not None else jd_noon
    return _panchang_at_jd(day, jd, latitude, longitude, tz_name)


def _canonical_maasa(name: str) -> str:
    n = name.lower().strip()
    # strip adhika/kshaya prefix for canonical comparison
    for prefix in ("adhika ", "kshaya ", "shoonya "):
        if n.startswith(prefix):
            n = n[len(prefix):].strip()
    return MAASA_ALIASES.get(n, name.strip())


def _maasa_matches(expected: str, actual: str) -> bool:
    exp_raw = expected.lower().strip()
    act_raw = actual.lower().strip()
    if not exp_raw:
        return True
    # solar-month rules like "Su in Mesha ..." are not matched by lunar month name
    if exp_raw.startswith("su in"):
        return False
    exp = _canonical_maasa(exp_raw).lower()
    act = _canonical_maasa(act_raw).lower()
    if exp == act:
        return True
    # handle explicit Adhika/Kshaya in config if present
    if exp_raw.startswith("adhika") and not act_raw.startswith("adhika"):
        return False
    if act_raw.startswith("adhika") and not exp_raw.startswith("adhika"):
        # a normal-month rule should not match an adhika month
        return False
    if act_raw.startswith("kshaya") and not exp_raw.startswith("kshaya"):
        return False
    return exp in act or act in exp


def _matches(rule: dict, p: dict) -> bool:
    checks = [
        ("paksha", p["paksha"]),
        ("tithi", p["tithi"]),
        ("vara", p["vara"]),
        ("nakshatra", p["nakshatra"]),
        ("karana", p["karana"]),
        ("yoga", p["yoga"]),
    ]
    matched_any = False
    for key, actual in checks:
        expected = rule.get(key, "")
        if not expected:
            continue
        if expected.lower() != str(actual).lower():
            return False
        matched_any = True

    maasa_expected = rule.get("maasa", "")
    if maasa_expected:
        # if it's a solar-ingress style maasa, only match when other panchang fields also matched
        if maasa_expected.lower().startswith("su in"):
            return False
        if not _maasa_matches(maasa_expected, p["maasa"]):
            return False
        matched_any = True

    return matched_any


PLANET_IDS = {
    "Sun": swe.SUN,
    "Moon": swe.MOON,
    "Mercury": swe.MERCURY,
    "Venus": swe.VENUS,
    "Mars": swe.MARS,
    "Jupiter": swe.JUPITER,
    "Saturn": swe.SATURN,
    "Rahu": swe.MEAN_NODE,
}

PLANET_ABBR = {
    "Sun": "Su",
    "Moon": "Mo",
    "Mercury": "Me",
    "Venus": "Ve",
    "Mars": "Ma",
    "Jupiter": "Ju",
    "Saturn": "Sa",
    "Rahu": "Ra",
    "Ketu": "Ke",
}

SIGN_CHANGE_PLANETS = ["Mercury", "Sun", "Venus", "Mars", "Jupiter", "Saturn", "Rahu", "Ketu"]
NAKSHATRA_CHANGE_PLANETS = ["Jupiter", "Saturn", "Rahu", "Ketu"]
RETRO_PLANETS = ["Jupiter", "Saturn", "Mars"]


@lru_cache(maxsize=8192)
def _planet_state(jd: float) -> dict[str, dict]:
    swe.set_sid_mode(swe.SIDM_LAHIRI)
    flags = swe.FLG_SWIEPH | swe.FLG_SPEED
    ayan = swe.get_ayanamsa_ut(jd)
    state: dict[str, dict] = {}
    for name, pid in PLANET_IDS.items():
        # `calc_ut` returns (xx, retflags) in pyswisseph and
        # (xx, retflags, errmsg) in pysweph; indexing [0] works for both.
        values = swe.calc_ut(jd, pid, flags)[0]
        lon = (values[0] - ayan) % 360.0
        speed = values[3]
        nak_index = min(int(floor(lon / NAKSHATRA_SPAN)), 26)
        nak_start = nak_index * NAKSHATRA_SPAN
        pada = int(floor((lon - nak_start) / (NAKSHATRA_SPAN / 4.0))) + 1
        pada = max(1, min(pada, 4))
        state[name] = {
            "lon": lon,
            "speed": speed,
            "retrograde": speed < 0,
            "sign": RASI_NAMES[int(floor(lon / 30.0)) % 12],
            "nakshatra": NAKSHATRAS[nak_index],
            "pada": pada,
        }
    rahu = state["Rahu"]
    ketu_lon = (rahu["lon"] + 180.0) % 360.0
    ketu_nak_index = min(int(floor(ketu_lon / NAKSHATRA_SPAN)), 26)
    ketu_nak_start = ketu_nak_index * NAKSHATRA_SPAN
    ketu_pada = int(floor((ketu_lon - ketu_nak_start) / (NAKSHATRA_SPAN / 4.0))) + 1
    ketu_pada = max(1, min(ketu_pada, 4))
    state["Ketu"] = {
        "lon": ketu_lon,
        "speed": -abs(rahu["speed"]),
        "retrograde": True,
        "sign": RASI_NAMES[int(floor(ketu_lon / 30.0)) % 12],
        "nakshatra": NAKSHATRAS[ketu_nak_index],
        "pada": ketu_pada,
    }
    return state


def _planet_sidereal_lon(jd: float, planet: str) -> float:
    """Sidereal (Lahiri) longitude of a single planet, in degrees."""
    swe.set_sid_mode(swe.SIDM_LAHIRI)
    if planet == "Ketu":
        rahu = swe.calc_ut(jd, swe.MEAN_NODE, swe.FLG_SWIEPH | swe.FLG_SPEED)[0]
        return ((rahu[0] - swe.get_ayanamsa_ut(jd)) + 180.0) % 360.0
    values = swe.calc_ut(jd, PLANET_IDS[planet], swe.FLG_SWIEPH | swe.FLG_SPEED)[0]
    return (values[0] - swe.get_ayanamsa_ut(jd)) % 360.0


PUNYA_KALA_HALF_WINDOW = timedelta(hours=6, minutes=24)


def _sign_ingress_jd(
    planet: str, start_sign: str, end_sign: str, jd_before: float, jd_after: float
) -> float | None:
    """Return the JD when ``planet`` crosses from ``start_sign`` into ``end_sign``.

    ``jd_before``/``jd_after`` must bracket the crossing (typically local
    midnights on either side of the transit day). Returns ``None`` when the
    signs are identical or no crossing can be isolated.
    """
    if start_sign == end_sign or start_sign not in RASI_NAMES or end_sign not in RASI_NAMES:
        return None
    start_idx = RASI_NAMES.index(start_sign)
    end_idx = RASI_NAMES.index(end_sign)
    step = (end_idx - start_idx) % 12
    if step == 1:  # direct motion: enter through the lower boundary
        boundary = end_idx * 30.0
        direct = True
    elif step == 11:  # retrograde motion: enter through the upper boundary
        boundary = (end_idx + 1) * 30.0 % 360.0
        direct = False
    else:
        return None

    def distance(jd: float) -> float:
        lon = _planet_sidereal_lon(jd, planet)
        diff = (lon - boundary) % 360.0 if direct else (boundary - lon) % 360.0
        return diff - 360.0 if diff > 180.0 else diff

    lo, hi = jd_before, jd_after
    d_lo, d_hi = distance(lo), distance(hi)
    if d_lo > 0 or d_hi < 0:
        return None
    for _ in range(60):
        mid = (lo + hi) / 2.0
        if distance(mid) < 0:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def _jd_to_local_datetime(jd: float, tz_name: str) -> datetime:
    year, month, day, hour = swe.revjul(jd, swe.GREG_CAL)
    utc = datetime(year, month, day, tzinfo=timezone.utc) + timedelta(hours=hour)
    return utc.astimezone(ZoneInfo(tz_name))


def _fmt_time_12h(dt: datetime) -> str:
    hour = dt.hour % 12 or 12
    return f"{hour}:{dt.minute:02d} {dt.strftime('%p')}"


NAKSHATRA_RANGE_PAD_DAYS = 500
NAKSHATRA_EPISODE_GAP_DAYS = 45
NAKSHATRA_REMINDER_MIN_DAYS = 30


def _fmt_day_month_year(day: date) -> str:
    return f"{day.day} {day.strftime('%b %Y')}"


def _fmt_intervals(intervals: list[tuple[date, date]]) -> str:
    return " & ".join(
        f"[{_fmt_day_month_year(first)} - {_fmt_day_month_year(last)}]"
        for first, last in intervals
    )


def _group_date_intervals(
    intervals: list[tuple[date, date]], gap_days: int
) -> list[list[tuple[date, date]]]:
    """Group intervals into episodes.

    A gap joins two intervals only when it is short enough (``gap_days``) and
    shorter than the stay it follows. That keeps a slow graha's retrograde
    re-entry in one episode while treating a fast graha's recurring visits
    (e.g. the Moon every month) as separate episodes.
    """
    episodes: list[list[tuple[date, date]]] = []
    for first, last in intervals:
        if episodes:
            prev_first, prev_last = episodes[-1][-1]
            gap = (first - prev_last).days
            prev_len = (prev_last - prev_first).days
            if gap <= gap_days and gap <= prev_len:
                episodes[-1].append((first, last))
                continue
        episodes.append([(first, last)])
    return episodes


def _sunrise_tithi_name(
    day: date, latitude: float, longitude: float, tz_name: str
) -> str:
    tz = ZoneInfo(tz_name)
    local_noon = datetime(day.year, day.month, day.day, 12, tzinfo=tz)
    jd_noon = _jd_noon_local(local_noon, tz_name)
    sunrise = _sunrise_jd(jd_noon, latitude, longitude)
    jd = sunrise if sunrise is not None else jd_noon
    sun, moon = _sidereal_sun_moon(jd)
    return _panchanga(sun, moon)["tithi"]["name"]


def _lunar_month_starts(
    start_day: date,
    end_day: date,
    latitude: float,
    longitude: float,
    tz_name: str,
) -> list[date]:
    """Local dates on which each lunar month begins (Shukla Pratipat at sunrise)."""
    tz = ZoneInfo(tz_name)
    start_dt = datetime(start_day.year, start_day.month, start_day.day, 12, tzinfo=tz)
    end_dt = datetime(end_day.year, end_day.month, end_day.day, 12, tzinfo=tz)
    jd = _jd_for_local_time(start_dt, tz_name, 12, 0, 0) - 10.0
    limit = _jd_for_local_time(end_dt, tz_name, 12, 0, 0) + 10.0
    starts: list[date] = []
    while jd < limit:
        new_moon = _find_next_new_moon(jd)
        if new_moon is None or new_moon > limit:
            break
        new_moon_day = _jd_to_local_datetime(new_moon, tz_name).date()
        month_start = None
        for delta in (0, 1, 2):
            candidate = new_moon_day + timedelta(days=delta)
            if _sunrise_tithi_name(candidate, latitude, longitude, tz_name) == "Shukla Pratipat":
                month_start = candidate
                break
        if month_start is None:
            month_start = new_moon_day + timedelta(days=1)
        if not starts or month_start > starts[-1]:
            starts.append(month_start)
        jd = new_moon + 1.0
    return starts


def _nakshatra_intervals(
    days: list[date],
    states: dict[date, dict[str, dict]],
    planet: str,
    targets: set[str],
) -> list[tuple[date, date]]:
    """Contiguous date ranges where ``planet`` is in one of ``targets``."""
    intervals: list[tuple[date, date]] = []
    first: date | None = None
    last: date | None = None
    for day in days:
        if states[day][planet]["nakshatra"].lower() in targets:
            if first is None:
                first = day
            last = day
        elif first is not None and last is not None:
            intervals.append((first, last))
            first = None
            last = None
    if first is not None and last is not None:
        intervals.append((first, last))
    return intervals


def _resolve_planets(grahas: list[str], state: dict[str, dict]) -> list[str]:
    planets: list[str] = []
    for graha in grahas:
        planet = ABBR_TO_PLANET.get(graha) or (graha if graha in state else None)
        if not planet:
            for name in state:
                if name.lower() == graha.lower() or PLANET_ABBR.get(name, "").lower() == graha.lower():
                    planet = name
                    break
        if planet and planet in state and planet not in planets:
            planets.append(planet)
    return planets


def _pos_str(s: dict) -> str:
    return f"{s['sign']} ({s['nakshatra']} {s['pada']})"


def _fmt_date_local(dt: datetime) -> str:
    return dt.strftime("%d %b %Y")


def _panchangam_display(p: dict) -> str:
    return (
        f"{p['maasa']} {p['paksha']} Paksha\n"
        f"Tithi: {p['tithi_display']}\n"
        f"Vara: {p['vara_display']}\n"
        f"Nakshatra: {p['nakshatra_display']}\n"
        f"Karana: {p['karana_display']}\n"
        f"Yoga: {p['yoga_display']}"
    )


def panchangam_details(
    day: str,
    latitude: float,
    longitude: float,
    timezone_name: str,
) -> dict:
    """Return the detailed panchangam for one local date (``YYYY-MM-DD``).

    Includes a ``display`` field with the multi-line block used by the daily
    Telegram message.
    """
    tz = ZoneInfo(timezone_name)
    local = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=tz)
    return _panchangam_obj(_daily_panchang(local, latitude, longitude, timezone_name))


def _panchangam_obj(p: dict) -> dict:
    summary = (
        f"{p['maasa']} Maasa . {p['paksha']} Paksha . {p['tithi']} Tithi . "
        f"{p['vara']} Vara . {p['nakshatra']} Nakshatra . {p['karana']} Karana . {p['yoga']} Yoga"
    )
    return {
        "maasa": p["maasa"],
        "paksha": p["paksha"],
        "tithi": p["tithi_display"],
        "tithi_name": p["tithi"],
        "vara": p["vara_display"],
        "vara_name": p["vara"],
        "nakshatra": p["nakshatra_display"],
        "nakshatra_name": p["nakshatra"],
        "karana": p["karana_display"],
        "karana_name": p["karana"],
        "yoga": p["yoga_display"],
        "yoga_name": p["yoga"],
        "tz_abbr": p.get("tz_abbr", ""),
        "summary": summary,
        "display": _panchangam_display(p),
    }


def _find_transition_jd(jd_start: float, jd_end: float, predicate) -> float:
    # predicate(jd) returns False before transition and True after.
    lo, hi = jd_start, jd_end
    for _ in range(40):
        mid = (lo + hi) / 2.0
        if predicate(mid):
            hi = mid
        else:
            lo = mid
        if (hi - lo) * 24 * 60 < 1.0:
            break
    return (lo + hi) / 2.0


def _sign_transition_time(prev_state, state, planet: str, prev_jd: float, jd: float, tz_name: str) -> str:
    prev_sign = prev_state[planet]["sign"]
    now_sign = state[planet]["sign"]
    def changed(xjd):
        return _planet_state(xjd)[planet]["sign"] != prev_sign
    try:
        t = _find_transition_jd(prev_jd, jd, changed)
        return _format_time_jd(t, tz_name)
    except Exception:
        return ""


def _nakshatra_transition_time(prev_state, state, planet: str, prev_jd: float, jd: float, tz_name: str) -> str:
    prev_nak = prev_state[planet]["nakshatra"]
    def changed(xjd):
        return _planet_state(xjd)[planet]["nakshatra"] != prev_nak
    try:
        t = _find_transition_jd(prev_jd, jd, changed)
        return _format_time_jd(t, tz_name)
    except Exception:
        return ""


def _retro_transition_time(prev_state, state, planet: str, prev_jd: float, jd: float, tz_name: str) -> str:
    prev_retro = prev_state[planet]["retrograde"]
    def changed(xjd):
        return _planet_state(xjd)[planet]["retrograde"] != prev_retro
    try:
        t = _find_transition_jd(prev_jd, jd, changed)
        return _format_time_jd(t, tz_name)
    except Exception:
        return ""


def _event_time(when: str, panchangam: dict) -> str:
    """Combine a transition time with the local timezone abbreviation."""
    when = str(when or "").strip()
    if not when:
        return ""
    abbr = str((panchangam or {}).get("tz_abbr") or "").strip()
    return f"{when} {abbr}".strip()


def search_gochara_alerts(
    start_date: str,
    end_date: str,
    latitude: float,
    longitude: float,
    timezone_name: str,
) -> list[dict]:
    tz = ZoneInfo(timezone_name)
    start = datetime.strptime(start_date, "%Y-%m-%d").replace(tzinfo=tz)
    end = datetime.strptime(end_date, "%Y-%m-%d").replace(tzinfo=tz)
    if end < start:
        raise ValueError("start_date must be before or equal to end_date")
    if (end - start).days > 366:
        raise ValueError("Date range cannot exceed 366 days")

    alerts: list[dict] = []
    cur = start
    prev_day = start - timedelta(days=1)
    prev_noon = prev_day.replace(hour=12, minute=0, second=0, microsecond=0)
    prev_utc = prev_noon.astimezone(timezone.utc)
    prev_jd = swe.julday(prev_utc.year, prev_utc.month, prev_utc.day, prev_utc.hour + prev_utc.minute / 60.0 + prev_utc.second / 3600.0)
    prev_state = _planet_state(prev_jd)

    while cur <= end:
        local_noon = cur.replace(hour=12, minute=0, second=0, microsecond=0)
        utc_dt = local_noon.astimezone(timezone.utc)
        jd = swe.julday(utc_dt.year, utc_dt.month, utc_dt.day, utc_dt.hour + utc_dt.minute / 60.0 + utc_dt.second / 3600.0)
        state = _planet_state(jd)
        date_str = cur.date().isoformat()
        p = _daily_panchang(cur, latitude, longitude, timezone_name)
        panchangam = _panchangam_obj(p)

        for planet in RETRO_PLANETS:
            was_retro = prev_state[planet]["retrograde"]
            now_retro = state[planet]["retrograde"]
            if was_retro != now_retro:
                when = _retro_transition_time(prev_state, state, planet, prev_jd, jd, timezone_name)
                direction_word = "direct" if not now_retro else "retrograde"
                abbr = PLANET_ABBR.get(planet, planet)
                event_name = f"{abbr} changes motion"
                when_text = f"{planet} becomes {direction_word} in {_pos_str(state[planet])} at {when}" if when else f"{planet} becomes {direction_word} in {_pos_str(state[planet])}"
                alerts.append({
                    "date": date_str,
                    "alert_type": "Gochara",
                    "planet": planet,
                    "event": event_name,
                    "event_name": event_name,
                    "description": when_text,
                    "details": when_text,
                    "type": "retrograde",
                    "event_time": _event_time(when, panchangam),
                    "panchangam": panchangam,
                })

        for planet in SIGN_CHANGE_PLANETS:
            prev_sign = prev_state[planet]["sign"]
            now_sign = state[planet]["sign"]
            sign_changed = prev_sign != now_sign
            prev_nak = prev_state[planet]["nakshatra"]
            now_nak = state[planet]["nakshatra"]
            nak_changed = prev_nak != now_nak
            # Emit nakshatra-only alerts only for configured planets (slow movers),
            # but always merge sign+nakshatra when both change on the same day.
            nak_only_enabled = planet in NAKSHATRA_CHANGE_PLANETS

            abbr = PLANET_ABBR.get(planet, planet)
            if sign_changed and nak_changed:
                when_sign = _sign_transition_time(prev_state, state, planet, prev_jd, jd, timezone_name)
                when_nak = _nakshatra_transition_time(prev_state, state, planet, prev_jd, jd, timezone_name)
                when = when_sign or when_nak
                event_name = f"{abbr} transits Rasi/Nakshatra"
                when_text = f"{planet} moves from {_pos_str(prev_state[planet])} to {_pos_str(state[planet])} at {when}" if when else f"{planet} moves from {_pos_str(prev_state[planet])} to {_pos_str(state[planet])}"
                alerts.append({
                    "date": date_str,
                    "alert_type": "Gochara",
                    "planet": planet,
                    "event": event_name,
                    "event_name": event_name,
                    "description": when_text,
                    "details": when_text,
                    "type": "sign_nakshatra_change",
                    "event_time": _event_time(when, panchangam),
                    "panchangam": panchangam,
                })
            elif sign_changed:
                when = _sign_transition_time(prev_state, state, planet, prev_jd, jd, timezone_name)
                event_name = f"{abbr} transits Rasi"
                when_text = f"{planet} moves from {_pos_str(prev_state[planet])} to {_pos_str(state[planet])} at {when}" if when else f"{planet} moves from {_pos_str(prev_state[planet])} to {_pos_str(state[planet])}"
                alerts.append({
                    "date": date_str,
                    "alert_type": "Gochara",
                    "planet": planet,
                    "event": event_name,
                    "event_name": event_name,
                    "description": when_text,
                    "details": when_text,
                    "type": "sign_change",
                    "event_time": _event_time(when, panchangam),
                    "panchangam": panchangam,
                })
            elif nak_changed and nak_only_enabled:
                when = _nakshatra_transition_time(prev_state, state, planet, prev_jd, jd, timezone_name)
                event_name = f"{abbr} transits Nakshatra"
                when_text = f"{planet} moves from {_pos_str(prev_state[planet])} to {_pos_str(state[planet])} at {when}" if when else f"{planet} moves from {_pos_str(prev_state[planet])} to {_pos_str(state[planet])}"
                alerts.append({
                    "date": date_str,
                    "alert_type": "Gochara",
                    "planet": planet,
                    "event": event_name,
                    "event_name": event_name,
                    "description": when_text,
                    "details": when_text,
                    "type": "nakshatra_change",
                    "event_time": _event_time(when, panchangam),
                    "panchangam": panchangam,
                })

        prev_state = state
        prev_jd = jd
        cur += timedelta(days=1)

    seen = set()
    uniq = []
    for a in alerts:
        k = (a["date"], a["planet"], a["event"], a["description"])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(a)
    uniq.sort(key=lambda x: (x["date"], x["planet"], x["type"]))
    return uniq


VRATA_ALERTS_PATH = Path(__file__).resolve().parent / "data" / "vrata-alerts.json"
TRANSIT_ALERTS_PATH = Path(__file__).resolve().parent / "data" / "transit-alerts.json"
FAMILY_ALERTS_PATH = Path(__file__).resolve().parent / "data" / "family-alerts.json"

ABBR_TO_PLANET = {abbr: name for name, abbr in PLANET_ABBR.items()}


def _as_list(value: object) -> list[str]:
    """Normalize a field that may be a string, a list, or N/A into a clean list."""
    if value is None:
        return []
    if isinstance(value, list):
        items = [str(v).strip() for v in value]
    else:
        raw = str(value).strip()
        if not raw or raw.lower() == "n/a":
            return []
        if raw.startswith("[") and raw.endswith("]"):
            try:
                parsed = json.loads(raw.replace("'", '"'))
                if isinstance(parsed, list):
                    items = [str(v).strip() for v in parsed]
                else:
                    items = [raw]
            except Exception:
                items = [raw]
        else:
            items = [raw]
    return [i for i in items if i and i.lower() != "n/a"]


def _norm_list(values: object, normalizer=_norm) -> list[str]:
    return [normalizer(v) for v in _as_list(values) if normalizer(v)]


def _load_panchang_rules(path: Path, name_keys: tuple[str, ...]) -> list[dict]:
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    rules: list[dict] = []
    for row in data:
        name = ""
        for key in name_keys:
            name = _norm(row.get(key))
            if name:
                break
        if not name:
            continue
        rules.append(
            {
                "event_name": name,
                "paksha": _norm(row.get("Paksha")),
                "tithi": _norm_tithi(row.get("Tithi", "")),
                "vara": _norm_vara(row.get("Vara", "")),
                "nakshatra": _norm_nakshatra(row.get("Nakshatra", "")),
                "karana": _norm(row.get("Karna", row.get("Karana", ""))),
                "yoga": _norm(row.get("Yoga", "")),
                "maasa": _norm(row.get("Maasa", "")),
                "kala": _norm(row.get("Kala", "")),
                "recommendation": _norm(row.get("Recommendation", "")),
            }
        )
    return rules


@lru_cache(maxsize=1)
def _load_vrata_rules() -> list[dict]:
    return _load_panchang_rules(VRATA_ALERTS_PATH, ("Event Name", "Festival Name"))


@lru_cache(maxsize=1)
def _load_family_rules() -> list[dict]:
    return _load_panchang_rules(FAMILY_ALERTS_PATH, ("Festival Name", "Event Name"))


@lru_cache(maxsize=1)
def _load_transit_rules() -> list[dict]:
    with TRANSIT_ALERTS_PATH.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    rules: list[dict] = []
    for row in data:
        name = _norm(row.get("Event Name") or row.get("Festival Name"))
        if not name:
            continue
        grahas = _norm_list(row.get("Graha"), _norm)
        rasis = _norm_list(row.get("Rasi"), _norm_rasi)
        nakshatras = _norm_list(row.get("Nakshatra"), _norm_nakshatra)
        if not (grahas or rasis or nakshatras):
            continue
        rules.append(
            {
                "event_name": name,
                "grahas": grahas,
                "rasis": rasis,
                "nakshatras": nakshatras,
                "recommendation": _norm(row.get("Recommendation", "")),
            }
        )
    return rules


def _match_rule(rule: dict, p: dict) -> bool:
    checks = [
        ("paksha", p["paksha"]),
        ("tithi", p["tithi"]),
        ("vara", p["vara"]),
        ("nakshatra", p["nakshatra"]),
        ("karana", p["karana"]),
        ("yoga", p["yoga"]),
    ]
    matched_any = False
    for key, actual in checks:
        expected = rule.get(key, "")
        if not expected:
            continue
        if expected.lower() != str(actual).lower():
            return False
        matched_any = True

    maasa_expected = rule.get("maasa", "")
    if maasa_expected:
        if not _maasa_matches(maasa_expected, p["maasa"]):
            return False
        matched_any = True
    return matched_any


def _search_panchang_alerts(
    start_date: str,
    end_date: str,
    latitude: float,
    longitude: float,
    timezone_name: str,
    rules: list[dict],
    alert_type: str,
) -> list[dict]:
    tz = ZoneInfo(timezone_name)
    start = datetime.strptime(start_date, "%Y-%m-%d").replace(tzinfo=tz)
    end = datetime.strptime(end_date, "%Y-%m-%d").replace(tzinfo=tz)
    if end < start:
        raise ValueError("start_date must be before or equal to end_date")
    if (end - start).days > 366:
        raise ValueError("Date range cannot exceed 366 days")

    results: list[dict] = []
    seen: set[tuple[str, str]] = set()
    cur = start
    while cur <= end:
        # Cache panchang per kala for this day (morning=sunrise, night=22:00 local).
        p_cache: dict[str, dict] = {}
        for rule in rules:
            kala = (rule.get("kala") or "").strip().lower()
            kala_key = "night" if kala == "night" else "morning"
            if kala_key not in p_cache:
                p_cache[kala_key] = _panchang_for_kala(cur, latitude, longitude, timezone_name, kala_key)
            p = p_cache[kala_key]
            if not _match_rule(rule, p):
                continue
            key = (cur.date().isoformat(), rule["event_name"])
            if key in seen:
                continue
            seen.add(key)
            recommendation = rule.get("recommendation", "") or "-"
            results.append(
                {
                    "date": cur.date().isoformat(),
                    "alert_type": alert_type,
                    "event_name": rule["event_name"],
                    "description": recommendation,
                    "recommendation": recommendation,
                    "panchangam": _panchangam_obj(p),
                }
            )
        cur += timedelta(days=1)

    results.sort(key=lambda x: (x["date"], x["event_name"]))
    return results


def search_vrata_alerts(
    start_date: str,
    end_date: str,
    latitude: float,
    longitude: float,
    timezone_name: str,
) -> list[dict]:
    """Vrata alerts from vrata-alerts.json."""
    return _search_panchang_alerts(
        start_date, end_date, latitude, longitude, timezone_name, _load_vrata_rules(), "Vrata"
    )


def search_family_alerts(
    start_date: str,
    end_date: str,
    latitude: float,
    longitude: float,
    timezone_name: str,
) -> list[dict]:
    """Family alerts from family-alerts.json."""
    return _search_panchang_alerts(
        start_date, end_date, latitude, longitude, timezone_name, _load_family_rules(), "Family"
    )


def search_transit_rule_alerts(
    start_date: str,
    end_date: str,
    latitude: float,
    longitude: float,
    timezone_name: str,
) -> list[dict]:
    """Graha/rasi/nakshatra based transit alerts from transit-alerts.json.

    Rasi-based rules fire only on the day the graha *enters* one of the listed
    rasis (the transit/sankranti day), not on every day it remains in that
    sign. The message includes the punya kala window around the exact ingress
    moment.

    Nakshatra-based rules fire only on the day the graha enters one of the
    listed nakshatras and state the full range during which the alert stays
    valid. When that range spans more than a month, the same alert is repeated
    on the first day of every lunar month until the range ends.
    """
    tz = ZoneInfo(timezone_name)
    start = datetime.strptime(start_date, "%Y-%m-%d").replace(tzinfo=tz)
    end = datetime.strptime(end_date, "%Y-%m-%d").replace(tzinfo=tz)
    if end < start:
        raise ValueError("start_date must be before or equal to end_date")
    if (end - start).days > 366:
        raise ValueError("Date range cannot exceed 366 days")

    rules = _load_transit_rules()
    results: list[dict] = []
    seen: set[tuple[str, str, str]] = set()
    start_day = start.date()
    end_day = end.date()

    # --- Rasi rules: fire only on the sign-ingress day ---------------------
    rasi_rules = [rule for rule in rules if rule.get("rasis")]
    if rasi_rules:
        cur = start
        prev_jd = _jd_for_local_time(start, timezone_name, 0, 0, 0)
        prev_state = _planet_state(prev_jd)
        while cur <= end:
            next_day = cur + timedelta(days=1)
            end_jd = _jd_for_local_time(next_day, timezone_name, 0, 0, 0)
            end_state = _planet_state(end_jd)
            for rule in rasi_rules:
                rasis = [r.lower() for r in rule.get("rasis", [])]
                for planet in _resolve_planets(rule.get("grahas", []), end_state):
                    day_start = prev_state[planet]
                    day_end = end_state[planet]
                    if day_start["sign"].lower() == day_end["sign"].lower():
                        continue
                    if day_end["sign"].lower() not in rasis:
                        continue
                    ingress_jd = _sign_ingress_jd(
                        planet, day_start["sign"], day_end["sign"], prev_jd, end_jd
                    )
                    window_text = ""
                    if ingress_jd is not None:
                        ingress_local = _jd_to_local_datetime(ingress_jd, timezone_name)
                        start_local = ingress_local - PUNYA_KALA_HALF_WINDOW
                        end_local = ingress_local + PUNYA_KALA_HALF_WINDOW
                        window_text = (
                            f", between {_fmt_time_12h(start_local)} - {_fmt_time_12h(end_local)}"
                        )
                    key = (cur.date().isoformat(), rule["event_name"], planet)
                    if key in seen:
                        continue
                    seen.add(key)
                    recommendation = rule.get("recommendation", "") or "-"
                    if recommendation != "-":
                        base = recommendation.rstrip()
                        if window_text and base.endswith("."):
                            base = base[:-1]
                        description = f"{base}{window_text}"
                    else:
                        description = window_text.lstrip(", ") or "-"
                    results.append(
                        {
                            "date": cur.date().isoformat(),
                            "alert_type": "Gochara",
                            "event_name": rule["event_name"],
                            "description": description,
                            "details": description,
                            "recommendation": recommendation,
                            "panchangam": _panchangam_obj(
                                _daily_panchang(cur, latitude, longitude, timezone_name)
                            ),
                        }
                    )
            prev_state = end_state
            prev_jd = end_jd
            cur = next_day

    # --- Nakshatra rules: trigger day + monthly lunar reminders ------------
    nakshatra_rules = [
        rule for rule in rules if rule.get("nakshatras") and not rule.get("rasis")
    ]
    if nakshatra_rules:
        scan_start = start_day - timedelta(days=NAKSHATRA_RANGE_PAD_DAYS)
        scan_end = end_day + timedelta(days=NAKSHATRA_RANGE_PAD_DAYS)
        days: list[date] = []
        states: dict[date, dict[str, dict]] = {}
        day = scan_start
        while day <= scan_end:
            noon = datetime(day.year, day.month, day.day, 12, tzinfo=tz)
            states[day] = _planet_state(_jd_for_local_time(noon, timezone_name, 12, 0, 0))
            days.append(day)
            day += timedelta(days=1)

        for rule in nakshatra_rules:
            targets = {nak.lower() for nak in rule.get("nakshatras", [])}
            recommendation = rule.get("recommendation", "") or "-"
            base = recommendation.rstrip()
            if base.endswith("."):
                base = base[:-1]
            for planet in _resolve_planets(rule.get("grahas", []), states[days[0]]):
                intervals = _nakshatra_intervals(days, states, planet, targets)
                if not intervals:
                    continue
                for episode in _group_date_intervals(intervals, NAKSHATRA_EPISODE_GAP_DAYS):
                    trigger_day = episode[0][0]
                    episode_end = episode[-1][1]
                    if episode_end < start_day or trigger_day > end_day:
                        continue
                    span_days = (episode_end - trigger_day).days
                    # Only multi-month alerts state how long they stay valid;
                    # short stays (e.g. the Moon in a nakshatra) just show the
                    # recommendation on the trigger day.
                    if span_days >= NAKSHATRA_REMINDER_MIN_DAYS:
                        interval_text = _fmt_intervals(episode)
                        if base not in ("", "-"):
                            description = f"{base}, between {interval_text}"
                        else:
                            description = f"Between {interval_text}"
                    else:
                        description = recommendation

                    emit_days: set[date] = set()
                    # Alert 1: the day the event actually triggers.
                    if start_day <= trigger_day <= end_day:
                        emit_days.add(trigger_day)
                    # Subsequent reminders: start of every lunar month inside
                    # the episode (only for episodes longer than a month).
                    if span_days >= NAKSHATRA_REMINDER_MIN_DAYS:
                        for month_start in _lunar_month_starts(
                            trigger_day, episode_end, latitude, longitude, timezone_name
                        ):
                            if month_start <= trigger_day or month_start > episode_end:
                                continue
                            if start_day <= month_start <= end_day:
                                emit_days.add(month_start)

                    for emit_day in sorted(emit_days):
                        key = (emit_day.isoformat(), rule["event_name"], planet)
                        if key in seen:
                            continue
                        seen.add(key)
                        noon = datetime(
                            emit_day.year, emit_day.month, emit_day.day, 12, tzinfo=tz
                        )
                        p = _daily_panchang(noon, latitude, longitude, timezone_name)
                        results.append(
                            {
                                "date": emit_day.isoformat(),
                                "alert_type": "Gochara",
                                "event_name": rule["event_name"],
                                "description": description,
                                "details": description,
                                "recommendation": recommendation,
                                "panchangam": _panchangam_obj(p),
                            }
                        )

    results.sort(key=lambda x: (x["date"], x["event_name"]))
    return results


def search_all_alerts(
    start_date: str,
    end_date: str,
    latitude: float,
    longitude: float,
    timezone_name: str,
) -> list[dict]:
    festivals = search_festivals(start_date, end_date, latitude, longitude, timezone_name)
    gochara = search_gochara_alerts(start_date, end_date, latitude, longitude, timezone_name)
    transit_rules = search_transit_rule_alerts(start_date, end_date, latitude, longitude, timezone_name)
    vrata = search_vrata_alerts(start_date, end_date, latitude, longitude, timezone_name)
    family = search_family_alerts(start_date, end_date, latitude, longitude, timezone_name)
    all_items = []
    for g in gochara:
        all_items.append({
            "date": g["date"],
            "alert_type": "Gochara",
            "event_name": g.get("event_name") or g.get("event", ""),
            "event_time": g.get("event_time", ""),
            "description": g.get("details") or g.get("description", ""),
            "panchangam": g.get("panchangam"),
        })
    for g in transit_rules:
        all_items.append({
            "date": g["date"],
            "alert_type": "Gochara",
            "event_name": g.get("event_name", ""),
            "event_time": g.get("event_time", ""),
            "description": g.get("details") or g.get("description") or g.get("recommendation", "-"),
            "panchangam": g.get("panchangam"),
        })
    for v in vrata:
        all_items.append({
            "date": v["date"],
            "alert_type": "Vrata",
            "event_name": v.get("event_name", ""),
            "description": v.get("description") or v.get("recommendation", "-"),
            "panchangam": v.get("panchangam"),
        })
    for f in family:
        all_items.append({
            "date": f["date"],
            "alert_type": "Family",
            "event_name": f.get("event_name", ""),
            "description": f.get("description") or f.get("recommendation", "-"),
            "panchangam": f.get("panchangam"),
        })
    for f in festivals:
        all_items.append({
            "date": f["date"],
            "alert_type": "Festival",
            "event_name": f.get("event_name") or f.get("festival", ""),
            "description": f.get("description") or f.get("recommendation", "") or f.get("festival", ""),
            "panchangam": f.get("panchangam"),
        })
    # sort by date then type
    order = {"Gochara": 0, "Vrata": 1, "Family": 2, "Festival": 3}
    all_items.sort(key=lambda x: (x["date"], order.get(x["alert_type"], 9), x["event_name"]))
    return all_items


def search_festivals(
    start_date: str,
    end_date: str,
    latitude: float,
    longitude: float,
    timezone_name: str,
) -> list[dict]:
    tz = ZoneInfo(timezone_name)
    start = datetime.strptime(start_date, "%Y-%m-%d").replace(tzinfo=tz)
    end = datetime.strptime(end_date, "%Y-%m-%d").replace(tzinfo=tz)
    if end < start:
        raise ValueError("start_date must be before or equal to end_date")
    if (end - start).days > 366:
        raise ValueError("Date range cannot exceed 366 days")

    rules = _load_rules()
    panchang_rules = [rule for rule in rules if not rule.get("rasis")]
    ingress_rules = [rule for rule in rules if rule.get("rasis")]
    results: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def record(when: datetime, rule: dict, panchang: dict) -> None:
        key = (when.date().isoformat(), rule["festival"])
        if key in seen:
            return
        seen.add(key)
        results.append(
            {
                "date": when.date().isoformat(),
                "alert_type": "Festival",
                "event_name": rule["festival"],
                "festival": rule["festival"],
                "description": rule.get("recommendation", "") or f"Celebrate {rule['festival']}",
                "recommendation": rule.get("recommendation", ""),
                "paksha": panchang["paksha"],
                "tithi": panchang["tithi_display"],
                "vara": panchang["vara_display"],
                "nakshatra": panchang["nakshatra_display"],
                "karana": panchang["karana_display"],
                "yoga": panchang["yoga_display"],
                "maasa": panchang["maasa"],
                "panchangam": _panchangam_obj(panchang),
            }
        )

    # Panchang (tithi/nakshatra/etc.) based rules.
    cur = start
    while cur <= end:
        p = _daily_panchang(cur, latitude, longitude, timezone_name)
        for rule in panchang_rules:
            if _matches(rule, p):
                record(cur, rule, p)
        cur += timedelta(days=1)

    # Graha/Rasi rules fire on the day the graha enters the sign. An optional
    # "Offset" shifts the alert relative to the ingress day (e.g. Bhogi = -1,
    # Kanuma = +1, Mukkanuma = +2 days from Makara Sankranti).
    if ingress_rules:
        offsets = [rule.get("offset", 0) for rule in ingress_rules]
        for rule in ingress_rules:
            offsets.extend(rel.get("offset", 0) for rel in rule.get("related", []))
        scan_start = start - timedelta(days=max(0, max(offsets)))
        scan_end = end + timedelta(days=max(0, -min(offsets)))
        prev_jd = _jd_for_local_time(scan_start, timezone_name, 0, 0, 0)
        prev_state = _planet_state(prev_jd)
        cur = scan_start
        while cur <= scan_end:
            next_day = cur + timedelta(days=1)
            end_jd = _jd_for_local_time(next_day, timezone_name, 0, 0, 0)
            end_state = _planet_state(end_jd)
            for rule in ingress_rules:
                graha = rule.get("graha", "")
                planet = ABBR_TO_PLANET.get(graha) or (graha if graha in end_state else None)
                if not planet:
                    for name in end_state:
                        if name.lower() == graha.lower() or PLANET_ABBR.get(name, "").lower() == graha.lower():
                            planet = name
                            break
                if not planet or planet not in end_state:
                    continue
                day_start = prev_state[planet]
                day_end = end_state[planet]
                if day_start["sign"].lower() == day_end["sign"].lower():
                    continue
                rasis = [r.lower() for r in rule.get("rasis", [])]
                if day_end["sign"].lower() not in rasis:
                    continue
                ingress_jd = _sign_ingress_jd(
                    planet, day_start["sign"], day_end["sign"], prev_jd, end_jd
                )
                if ingress_jd is None:
                    continue
                ingress_day = _jd_to_local_datetime(ingress_jd, timezone_name).date()
                target_day = ingress_day + timedelta(days=rule.get("offset", 0))
                if start.date() <= target_day <= end.date():
                    target = datetime(
                        target_day.year, target_day.month, target_day.day, tzinfo=tz
                    )
                    record(
                        target,
                        rule,
                        _daily_panchang(target, latitude, longitude, timezone_name),
                    )
                for rel in rule.get("related", []):
                    rel_day = target_day + timedelta(days=rel["offset"])
                    if not (start.date() <= rel_day <= end.date()):
                        continue
                    rel_dt = datetime(
                        rel_day.year, rel_day.month, rel_day.day, tzinfo=tz
                    )
                    rel_rule = {
                        "festival": rel["festival"],
                        "recommendation": rel["recommendation"],
                    }
                    record(
                        rel_dt,
                        rel_rule,
                        _daily_panchang(rel_dt, latitude, longitude, timezone_name),
                    )
            prev_state = end_state
            prev_jd = end_jd
            cur = next_day

    results.sort(key=lambda x: (x["date"], x["festival"]))
    return results
