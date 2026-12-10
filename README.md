# Nava Jyothisha — Vedic Alerts

A [Streamlit](https://streamlit.io) app for **Gochara** (planetary transits),
**Vrata** (observance days), and **Festival** alerts, calculated from the Swiss
Ephemeris panchang. It also sends a **daily Telegram digest** through GitHub
Actions and can send the current report to Telegram from the UI.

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
- **Telegram**: a daily digest of the next 7 days of events, scheduled by GitHub
  Actions, plus a **Send these alerts to Telegram** button in the app.
- Results are cached in the session, so changing filters does not recompute.

## Project structure

```text
streamlit_app.py                 Streamlit UI (the app entrypoint)
send_telegram_alerts.py          CLI used by GitHub Actions
config.json                      Schedule, location, and Telegram digest settings
alerts/
  __init__.py                    Public helpers
  festival_alerts.py             Panchang + alert engine
  locations.py                   Free location lookup (Open-Meteo geocoding)
  messaging.py                   Shared message formatting helpers
  telegram.py                    Telegram formatting + Bot API sender
  data/
    astro-alerts.json            Vrata source rules
    festival-alerts.json         Festival source rules
.github/workflows/daily-alerts.yml   Daily 6 AM Telegram workflow
requirements.txt                 Python dependencies
.streamlit/config.toml           Theme and server settings
```

The two JSON files in `alerts/data/` are the retained source data for the
alerts and are read at runtime. Edit them to add or change rules; the app
re-reads them on the next process start.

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

## Daily Telegram digest (GitHub Actions)

The workflow `.github/workflows/daily-alerts.yml` runs every day at
**06:00 Asia/Kolkata** (`30 0 * * *` UTC). It:

1. Checks out the repo and installs `requirements.txt`.
2. Verifies the workflow cron matches `config.json`.
3. Calculates the alert window (next 7 days by default) and sends the Telegram
   digest.

You can also trigger it manually from **Actions → Daily Telegram alerts → Run
workflow**, optionally with **dry_run** enabled to preview without sending.

### Configure the schedule and digest

Edit `config.json` in the repository root:

```json
{
  "schedule": {
    "time": "06:00",
    "timezone": "Asia/Kolkata",
    "lookahead_days": 7,
    "include_today": true
  },
  "location": {
    "name": "Bengaluru, India",
    "latitude": 12.9716,
    "longitude": 77.5946
  },
  "alert_types": ["Gochara", "Vrata", "Festival"],
  "message": {
    "title": "Nava Jyothisha — Vedic Alerts",
    "max_description_chars": 240,
    "max_message_chars": 3800,
    "send_when_empty": false
  },
  "telegram": {
    "bot_token_env": "TELEGRAM_BOT_TOKEN",
    "chat_id_env": "TELEGRAM_CHAT_ID",
    "parse_mode": "HTML",
    "disable_notification": false,
    "disable_web_page_preview": true
  }
}
```

- `schedule.time` / `schedule.timezone` — when the digest should be sent.
- `schedule.lookahead_days` — number of days in the digest window.
- `schedule.include_today` — include today; otherwise start tomorrow.
- `location` — coordinates used for the panchang (the `name` is only a label).
- `message.send_when_empty` — send a "no alerts" message when nothing matches.

### First-time GitHub Actions checklist

1. Open **Settings → Actions → General** and choose **Allow all actions and
   reusable workflows**.
2. Open **Settings → Secrets and variables → Actions → New repository secret**
   and add:
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID`
3. Confirm `.github/workflows/daily-alerts.yml` is on the **default branch**
   (`main`). GitHub only schedules workflows from the default branch.
4. Open **Actions → Daily Telegram alerts → Run workflow**, set **dry_run** to
   `true`, and run it. Check that the preview contains the expected alerts.
5. Run it again with **dry_run** unchecked to send a real message.
6. Check the cron whenever you change `config.json`:

   ```bash
   python send_telegram_alerts.py --check-workflow-cron
   ```

Scheduled GitHub Actions are not instant: a 06:00 run often starts a few
minutes late during busy periods. Also keep the repository active — GitHub may
disable scheduled workflows after 60 days without repository activity.

### Changing the run time

GitHub Actions cron expressions are always in **UTC**, while `config.json`
uses a local **time + timezone**. After changing `schedule.time` or
`schedule.timezone`, let the helper rewrite the workflow cron:

```bash
python send_telegram_alerts.py --sync-workflow
# Updated .github/workflows/daily-alerts.yml cron to: 30 0 * * *
```

Commit the updated workflow. To only print the cron without editing files:

```bash
python send_telegram_alerts.py --print-cron
# e.g. 30 0 * * *
```

Verify everything matches with:

```bash
python send_telegram_alerts.py --check-workflow-cron
```

The workflow runs the same check before sending, so a mismatch fails the job
with the expected cron instead of silently running at the wrong time.

> Timezones with daylight saving can shift the local send time by an hour
> during part of the year. India (Asia/Kolkata) has no DST, so the default
> 06:00 stays exact.

## Local preview and manual sends

```bash
# Preview the next 7 days without sending
python send_telegram_alerts.py --dry-run

# Preview a specific window
python send_telegram_alerts.py --dry-run --date 2026-12-10 --lookahead 7

# Send now (requires Telegram credentials)
python send_telegram_alerts.py
```

`--date` and `--lookahead` are useful for testing; the scheduled run uses the
values from `config.json`.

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
