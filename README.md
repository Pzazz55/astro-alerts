# Nava Jyothisha — Vedic Alerts

A [Streamlit](https://streamlit.io) app for **Gochara** (planetary transits),
**Vrata** (observance days), and **Festival** alerts, calculated from the Swiss
Ephemeris panchang. It also sends a **daily alert** and a **weekly overview**
through GitHub Actions and can send the current report to Telegram from the UI.

## Features

- Date-range search (up to 366 days).
- Free location lookup: search any place by name and pick from all matching
  results, each with latitude, longitude, and IANA timezone. Coordinates remain
  editable for manual overrides.
- A location is required: searching before choosing a place (or entering
  coordinates) shows a clear error instead of using a silent default.
- Clear button resets the date range, location, alert types, and results.
- Alert-type filters: Gochara, Vrata, Festival.
- Results table with a daily panchangam summary (maasa, paksha, tithi, vara,
  nakshatra, karana, yoga).
- Detailed panchangam view and CSV download.
- **Telegram**: a daily alert with the detailed panchangam and a compact weekly
  overview (upcoming Sunday→Saturday), both scheduled by GitHub Actions at each
  location's own local time, plus a **Send these alerts to Telegram** button in
  the app. Every configured location receives its own message, with panchang
  and event times shown in that location's timezone (IST, EST, EDT, …).
- **Configurable locations and schedules**: add or remove places in
  `config.json`; each place sets its own timezone, daily send time, weekly day
  and time, and (optionally) its own Telegram chat.
- Results are cached in the session, so changing filters does not recompute.

## Project structure

```text
streamlit_app.py                 Streamlit UI (the app entrypoint)
send_telegram_alerts.py          CLI used by GitHub Actions
config.json                      Schedule, locations, and Telegram digest settings
alerts/
  __init__.py                    Public helpers
  festival_alerts.py             Panchang + alert engine
  locations.py                   Free location lookup (Open-Meteo geocoding)
  messaging.py                   Shared message formatting helpers
  telegram.py                    Telegram formatting + Bot API sender
  data/
    transit-alerts.json          Graha/Rasi/Nakshatra transit rules
    vrata-alerts.json            Vrata source rules
    family-alerts.json           Family occasion rules
    festival-alerts.json         Festival source rules
.github/workflows/daily-alerts.yml    Daily per-location Telegram workflow
.github/workflows/weekly-alerts.yml   Friday per-location weekly Telegram workflow
tests/test_scheduling.py         Per-location time/timezone/window tests
requirements.txt                 Python dependencies
.streamlit/config.toml           Theme and server settings
```

The JSON files in `alerts/data/` are the retained source data for the alerts
and are read at runtime. Edit them to add or change rules; the app re-reads
them on the next process start.

Rules in `transit-alerts.json` that list `Rasi` values fire **only on the day
the graha enters one of those signs** (the transit/sankranti day), not on every
day it stays in the sign. The message includes the punya kala window: 6 hours
24 minutes before and after the exact ingress moment (e.g. "between 3:57 AM -
4:45 PM").

Nakshatra rules also fire **only on the day the graha enters one of the listed
nakshatras**, never on every day it stays there. The message is just the rule's
recommendation. When the stay spans a month or more it also states the full
range during which the rule stays valid (e.g. "between [25 Jan 2027 - 25 Jun
2027]"), and a reminder with the same message is sent at the start of every
lunar month until the range ends (the last reminder is the lunar month that
starts just before the range ends).

Rules in `festival-alerts.json` can also use `Graha` + `Rasi`; they fire on the
day that graha enters the sign (e.g. Sun in `Dhanus` = Dhanurmasam Begins, Sun
in `Makara` = Makara Sankranti). An optional integer `Offset` shifts the alert
relative to the ingress day: `-1` is the day before, `1` the day after, and
`2` two days after. A rule may nest a `Related Festivals` list, each entry with
its own `Offset`, `Festival Name`, and `Recommendation`; these are emitted as
separate festival alerts relative to the same ingress day (for example Bhogi
`-1`, Kanuma `1`, and Mukkanuma `2` around Makara Sankranti).

Vara names are rendered in Sanskrit: Bhanu (Sunday), Soma (Monday), Mangala
(Tuesday), Budha (Wednesday), Guru (Thursday), Shukra (Friday), and Shani
(Saturday).

## Run locally

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
source .venv/bin/activate
pip install -r requirements.txt
streamlit run streamlit_app.py
```

Then open <http://localhost:8501>.

## Telegram setup

1. In Telegram, open [@BotFather](https://t.me/BotFather), send `/newbot`, and
   follow the prompts. Copy the **bot token**.
2. Create (or open) the **Telegram group** where alerts should land.
3. Add your new bot to that group as a **member**. For a channel, add it as an
   **administrator**.
4. In the group, send a message such as `/start@your_bot_username` so Telegram
   records the chat.
5. Find the group **chat id**: open
   `https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates` and read
   `"chat": {"id": ...}`. Group/supergroup ids are negative, for example
   `-1001234567890`.
   - Public channel alternative: use `@channelusername` instead of a numeric id.
6. Store the credentials as secrets — never commit them.

> **Group privacy:** bots can read `/commands` by default. A plain message in the
> group may not appear in `getUpdates` if privacy mode is on — `/start` and
> `/help` still work. For a channel, the bot only needs to be an admin.

### GitHub Actions secrets

In the GitHub repository, go to **Settings → Secrets and variables → Actions**
and add:

| Secret               | Value                             |
| -------------------- | --------------------------------- |
| `TELEGRAM_BOT_TOKEN` | token from BotFather              |
| `TELEGRAM_CHAT_ID`   | group id (e.g. `-1001234567890`)  |

### Streamlit Cloud secrets

To enable the in-app **Send these alerts to Telegram** button on Streamlit
Community Cloud, add this to the app's **Secrets**:

```toml
TELEGRAM_BOT_TOKEN = "123456:ABC..."
TELEGRAM_CHAT_ID = "-1001234567890"
```

Locally, the same values can be exported as environment variables or placed in
`.streamlit/secrets.toml` (gitignored).

## Telegram delivery (GitHub Actions)

Every configured location gets its own **daily** and **weekly** message. The
send time is chosen *in that location's timezone*, so Charlotte can receive at
6 AM Eastern while Visakhapatnam receives at 6 AM India time.

| Location | Daily | Weekly |
|---|---|---|
| Visakhapatnam, India | 06:00 IST (00:30 UTC) | Friday 08:00 IST (02:30 UTC) |
| Charlotte, NC, USA | 06:00 EST/EDT (11:00/10:00 UTC) | Friday 08:00 EST/EDT (13:00/12:00 UTC) |

The **daily** message lists the day's detailed panchangam (maasa, paksha,
tithi, vara, nakshatra, karana, yoga) followed by each alert and its
description. It always covers exactly one calendar day. The **weekly** message
is a compact overview of the upcoming **Sunday → Saturday**: one line per day
with the alert types and event names, without panchangam or descriptions.
Gochara lines in the weekly message include the transition time in the
location's timezone.

Each workflow also supports manual runs from **Actions → … → Run workflow**,
optionally with **dry_run** enabled to preview without sending. Scheduled runs
use `--due-only`, so a run triggered for one location does not send the other
location's message early.

### Configure locations, timezones, and send times

Edit `config.json` in the repository root. Every location controls its own
send times:

```json
{
  "schedule": {
    "include_today": true,
    "daily": { "time": "06:00" },
    "weekly": { "time": "08:00", "send_day": "friday" }
  },
  "locations": [
    {
      "name": "Visakhapatnam, India",
      "latitude": 17.6801,
      "longitude": 83.2016,
      "timezone": "Asia/Kolkata",
      "schedules": {
        "daily": { "time": "06:00" },
        "weekly": { "time": "08:00", "send_day": "friday" }
      }
    },
    {
      "name": "Charlotte, NC, USA",
      "latitude": 35.2271,
      "longitude": -80.8431,
      "timezone": "America/New_York",
      "schedules": {
        "daily": { "time": "06:00" },
        "weekly": { "time": "08:00", "send_day": "friday" }
      }
    }
  ],
  "message": {
    "title": "Nava Jyothisha — Vedic Alerts",
    "daily_include_location": true
  }
}
```

- `locations[].name` — label shown in the daily/weekly headers.
- `locations[].latitude` / `longitude` — coordinates used for the panchang and
  alert calculations.
- `locations[].timezone` — IANA zone used for that location's panchang,
  sunrise/sunset, event times, **and its send time**. Change this one value to
  move both the displayed times and the send time to another zone.
- `locations[].schedules.daily` / `.weekly` — when this location is sent:
  - `time` — local 24-hour `HH:MM` in the location's `timezone`.
  - `timezone` — optional override if the send time should use a different zone
    than the location's display timezone.
  - `send_day` — weekly only; local weekday, e.g. `friday`.
- `schedule.daily` / `schedule.weekly` — global fallback times for locations
  that omit their own `schedules`. A location still uses its own timezone by
  default.
- `schedule.include_today` — daily message includes today; otherwise tomorrow.
- `message.daily_include_location` — include `· Location` in the daily header
  (default `true`). Set it to `false` to match the sample daily message exactly.
- `message.send_when_empty` — weekly: send a "no alerts" message when nothing
  matches. The daily message is always sent because it contains the panchangam.

For example, to send Charlotte's daily alert at **7 AM Eastern** instead of
6 AM, change only `locations[1].schedules.daily.time` to `"07:00"`. Its times
remain in `America/New_York`. To add a third city, add another location object,
then regenerate the workflow crons (see below).

The daily window is always one day. The weekly window is the upcoming
Sunday → Saturday for each location. `--lookahead` is ignored in daily mode; it
only widens the weekly window for testing.

To send each location to a different Telegram chat, add a `chat_id_env` to a
location entry. The variable is read at run time and falls back to the global
`telegram.chat_id_env`:

```json
{
  "name": "Charlotte, NC, USA",
  "latitude": 35.2271,
  "longitude": -80.8431,
  "timezone": "America/New_York",
  "chat_id_env": "TELEGRAM_CHAT_ID_CHARLOTTE"
}
```

Then add `TELEGRAM_CHAT_ID_CHARLOTTE` as a GitHub Actions secret (and in
`.streamlit/secrets.toml` if you use the in-app send button). A location can
also override the bot token with `bot_token_env`.

### How local times reach GitHub Actions

GitHub Actions cron expressions are always in **UTC**. The helper converts each
location's local `time` + `timezone` into the UTC crons that go in the workflow
files. Because GitHub cron cannot follow daylight saving, a US location gets two
crons (one for EST, one for EDT). Scheduled jobs pass `--due-only`; the script
then sends only the location whose own local clock matches its configured send
time, so the extra cron never double-sends.

### First-time GitHub Actions checklist

1. Open **Settings → Actions → General** and choose **Allow all actions and
   reusable workflows**.
2. Open **Settings → Secrets and variables → Actions → New repository secret**
   and add:
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID`
3. Confirm both workflows are on the **default branch** (`main`). GitHub only
   schedules workflows from the default branch.
4. Open **Actions → Daily Telegram alerts → Run workflow**, set **dry_run** to
   `true`, and run it. Repeat for **Weekly Telegram alerts**.
5. Run again with **dry_run** unchecked to send real messages.
6. Check the crons whenever you change `config.json`:

   ```bash
   python send_telegram_alerts.py --mode daily --check-workflow-cron
   python send_telegram_alerts.py --mode weekly --check-workflow-cron
   ```

Scheduled GitHub Actions are not instant: a 06:00 run often starts a few
minutes late during busy periods. The due window allows up to an hour of delay.
Also keep the repository active — GitHub may disable scheduled workflows after
60 days without repository activity.

### Changing a run time

After editing a location's `schedules` (or the global fallback), print the new
UTC crons and let the helper rewrite the workflow files:

```bash
python send_telegram_alerts.py --mode daily --print-cron
python send_telegram_alerts.py --mode weekly --print-cron

python send_telegram_alerts.py --mode daily --sync-workflow
python send_telegram_alerts.py --mode weekly --sync-workflow
```

`--sync-workflow` rewrites the cron lines and adds or removes lines when you
add/remove a location. Commit the updated workflows. To verify without editing:

```bash
python send_telegram_alerts.py --mode daily --check-workflow-cron
python send_telegram_alerts.py --mode weekly --check-workflow-cron
```

The workflows run the same check before sending, so a mismatch fails the job
with the expected cron instead of silently running at the wrong time.

> Daylight saving changes the UTC time, not the local send time: Charlotte is
> always 6 AM local, which is 11:00 UTC in winter (EST) and 10:00 UTC in summer
> (EDT). Displayed panchang and event times use the same correct abbreviation
> (IST, EST, EDT) for the date being shown.

## Local preview and manual sends

```bash
# Preview today's daily message without sending
python send_telegram_alerts.py --mode daily --dry-run

# Preview this week's overview (upcoming Sunday → Saturday)
python send_telegram_alerts.py --mode weekly --dry-run --date 2026-12-11

# Preview a specific day
python send_telegram_alerts.py --mode daily --dry-run --date 2026-12-14

# Preview only one configured location (name substring, case-insensitive)
python send_telegram_alerts.py --mode weekly --dry-run --location Charlotte

# See which locations are due at a given UTC instant (testing aid)
python send_telegram_alerts.py --mode daily --due-only --now 2026-12-14T11:00:00Z --dry-run
python send_telegram_alerts.py --mode weekly --due-only --now 2026-12-18T13:00:00Z --dry-run

# Send now to every configured location (requires Telegram credentials)
python send_telegram_alerts.py --mode daily
```

`--date` anchors the window (the weekly mode finds the upcoming Sunday);
`--lookahead` widens the weekly window for testing and is ignored in daily mode.
`--dry-run` prints one labelled preview per configured location.
`--due-only` keeps only locations whose own local send time is due; `--now`
overrides the current UTC time so you can test that logic without waiting.

## Deploy to Streamlit Community Cloud

1. Push this repository to GitHub.
2. Go to <https://share.streamlit.io>, click **New app**, and select the repo.
3. Set **Main file path** to `streamlit_app.py`.
4. In **Advanced settings**, choose **Python 3.12** or **3.13** (both have
   prebuilt `pysweph` wheels).
5. Deploy.

## Notes

- Planetary positions come from the Swiss Ephemeris via
  [`pysweph`](https://pypi.org/project/pysweph/) (a drop-in build of
  `pyswisseph` with prebuilt wheels), using the Lahiri sidereal ayanamsa.
- Location lookup uses the free
  [Open-Meteo geocoding API](https://open-meteo.com/en/docs/geocoding-api)
  (GeoNames data). It needs no API key and returns the timezone with each
  match.
- If the optional Swiss Ephemeris data files are not present, the library
  automatically falls back to the built-in Moshier ephemeris. Results for the
  alert rules remain accurate to well within the tolerances needed here.
- The Telegram digest is plain HTML sent through the Bot API; long reports are
  split automatically to stay under Telegram's 4096-character limit.
- The original Next.js frontend and FastAPI backend were removed; this app
  contains only the Alerts functionality.
