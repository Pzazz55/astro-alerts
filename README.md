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
- **Telegram**: a daily alert with the detailed panchangam (every day at 6 AM
  IST) and a compact weekly overview (Friday 6 AM IST for the upcoming
  Sunday→Saturday), scheduled by GitHub Actions, plus a **Send these alerts to
  Telegram** button in the app. Every configured location receives its own
  message, with panchang times shown in that location's timezone (IST, EST, …).
- **Configurable locations**: add or remove places in `config.json`; each place
  can use its own timezone and, optionally, its own Telegram chat.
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
.github/workflows/daily-alerts.yml    Daily 6 AM Telegram workflow
.github/workflows/weekly-alerts.yml   Friday 6 AM weekly Telegram workflow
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

Two scheduled messages are sent for **every configured location**, both at
**06:00 Asia/Kolkata** (no DST):

| Message | Workflow | Cron (UTC) | Window |
|---|---|---|---|
| **Daily** | `.github/workflows/daily-alerts.yml` | `30 0 * * *` | that day |
| **Weekly** | `.github/workflows/weekly-alerts.yml` | `30 0 * * 5` (Friday) | upcoming Sunday → Saturday |

The **daily** message lists the day's detailed panchangam (maasa, paksha,
tithi, vara, nakshatra, karana, yoga) followed by each alert and its
description. The **weekly** message is a compact overview: one line per day
with the alert types and event names, without panchangam or descriptions.
Gochara lines in the weekly message include the transition time in the
location's timezone.

Each workflow also supports manual runs from **Actions → … → Run workflow**,
optionally with **dry_run** enabled to preview without sending.

### Configure the schedule and locations

Edit `config.json` in the repository root:

```json
{
  "schedule": {
    "time": "06:00",
    "timezone": "Asia/Kolkata",
    "include_today": true,
    "weekly_send_day": "friday"
  },
  "locations": [
    {
      "name": "Visakhapatnam, India",
      "latitude": 17.6801,
      "longitude": 83.2016,
      "timezone": "Asia/Kolkata"
    },
    {
      "name": "Charlotte, NC, USA",
      "latitude": 35.2271,
      "longitude": -80.8431,
      "timezone": "America/New_York"
    }
  ],
  "message": {
    "title": "Nava Jyothisha — Vedic Alerts",
    "daily_include_location": true
  }
}
```

- `schedule.time` / `schedule.timezone` — when both messages are sent. The
  default `06:00` / `Asia/Kolkata` means **6 AM IST** for every location.
- `schedule.include_today` — the daily message includes today; otherwise tomorrow.
- `schedule.weekly_send_day` — local weekday for the weekly cron (`friday`).
- `locations` — one entry per place. `name` is the label shown in the weekly
  header and the daily header (when enabled), and `timezone` is the IANA zone
  used for that place's panchang, sunrise/sunset, and event times.
- `message.daily_include_location` — include `· Location` in the daily header
  (default `true`). Set it to `false` to match the sample daily message exactly.
- `message.send_when_empty` — weekly: send a "no alerts" message when nothing
  matches. The daily message is always sent because it contains the panchangam.

The message *window* follows `schedule.timezone` (6 AM IST). All locations get
the same calendar dates; each location's panchang, sunrise/sunset, and event
times are calculated in that location's own `timezone`. Charlotte's daily
message is therefore for the same date as Visakhapatnam's, but its times are
shown in Eastern time (EST/EDT).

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
minutes late during busy periods. Also keep the repository active — GitHub may
disable scheduled workflows after 60 days without repository activity.

### Changing the run time

GitHub Actions cron expressions are always in **UTC**, while `config.json`
uses a local **time + timezone**. After changing `schedule.time`,
`schedule.timezone`, or `schedule.weekly_send_day`, let the helper rewrite the
workflow crons:

```bash
python send_telegram_alerts.py --mode daily --sync-workflow
python send_telegram_alerts.py --mode weekly --sync-workflow
```

Commit the updated workflows. To only print the cron without editing files:

```bash
python send_telegram_alerts.py --mode daily --print-cron   # 30 0 * * *
python send_telegram_alerts.py --mode weekly --print-cron  # 30 0 * * 5
```

The workflows run the same checks before sending, so a mismatch fails the job
with the expected cron instead of silently running at the wrong time.

> Timezones with daylight saving can shift the local *displayed* times by an
> hour during part of the year; times are always rendered with the correct
> abbreviation for that date (IST for India, EST/EDT for Charlotte). The send
> time itself stays at 06:00 Asia/Kolkata, which has no DST.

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

# Send now to every configured location (requires Telegram credentials)
python send_telegram_alerts.py --mode daily
```

`--date` anchors the window (the weekly mode finds the upcoming Sunday);
`--lookahead` widens the window for testing. `--dry-run` prints one labelled
preview per configured location.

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
