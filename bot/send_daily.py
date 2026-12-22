"""Daily forecast message without a running bot. Used by GitHub Actions once a day.

Steps: download yesterday's sensor data, update the weather history, retrain the
models on all data, make forecasts for today, tomorrow and the day after, save them
to data/forecast.json (the website shows them), send one Telegram message with
today and tomorrow to every subscriber.

Needs environment variables (in GitHub: repository secrets):
    TELEGRAM_BOT_TOKEN                                  the bot token
    UPSTASH_REDIS_REST_URL, UPSTASH_REDIS_REST_TOKEN    the online list of subscribers
    CHAT_IDS    used only if the two above are not set: chat ids separated by commas

Two guards, because GitHub can start a scheduled run many hours late:
- it sends only between SEND_FROM and SEND_UNTIL o'clock Bishkek time;
- it sends at most once per Bishkek day (the date is kept in data/last_sent.txt).

Locally (reads .env if it exists):
    python bot/send_daily.py            calculate and send (with the guards)
    python bot/send_daily.py --force    send even outside the hours or a second time today
    python bot/send_daily.py --dry-run  calculate and print, save and send nothing
"""
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bot import messages, storage  # noqa: E402
from src import fetch_pm, weather  # noqa: E402
from src.forecast import current_weather, forecast, train, utc_today  # noqa: E402

API = "https://api.telegram.org/bot{token}/sendMessage"
BISHKEK = ZoneInfo("Asia/Bishkek")
SEND_FROM, SEND_UNTIL = 12, 20     # hours, Bishkek time
LAST_SENT = ROOT / "data" / "last_sent.txt"
FORECAST_FILE = ROOT / "data" / "forecast.json"
DAYS_AHEAD = 3          # today, tomorrow, the day after: the site still has "tomorrow" after midnight


def bishkek_now() -> datetime:
    return datetime.now(BISHKEK)


def already_sent_today() -> bool:
    return LAST_SENT.exists() and LAST_SENT.read_text().strip() == bishkek_now().date().isoformat()


def mark_sent() -> None:
    LAST_SENT.write_text(bishkek_now().date().isoformat() + "\n")


def load_env() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(ROOT / ".env")


def build_forecasts() -> list[dict]:
    """Forecasts for today, tomorrow and the day after (UTC days), newest data first."""
    try:
        fetch_pm.update()
    except Exception as e:  # noqa: BLE001  old data still gives a forecast, only less accurate
        print(f"Sensor data download failed, using the data we have: {e}")
    weather.main()
    train()
    w = current_weather()
    today = utc_today()
    result = []
    for d in range(DAYS_AHEAD):
        try:
            result.append(forecast(today + timedelta(days=d), weather=w))
        except ValueError as e:
            if d < 2:
                raise            # today and tomorrow are needed for the message
            print(f"No forecast for {today + timedelta(days=d)}: {e}")
    return result


def save_forecasts(forecasts: list[dict]) -> None:
    data = {"made_at_utc": datetime.now(ZoneInfo("UTC")).strftime("%Y-%m-%d %H:%M"),
            "note": "Daily medians of the UTC day, sensor 52798 (Gertsena St., Bishkek)",
            "forecasts": forecasts}
    FORECAST_FILE.write_text(json.dumps(data, indent=2) + "\n")


def message_text(forecasts: list[dict]) -> str:
    return "\n\n".join(messages.forecast_text(forecasts[d], messages.WHEN[d]) for d in (0, 1))


def subscribers() -> list[str]:
    if storage.configured():
        return storage.everyone()
    return [c.strip() for c in os.getenv("CHAT_IDS", "").split(",") if c.strip()]


def send(token: str, chat_ids: list[str], text: str) -> int:
    failed = 0
    for chat_id in chat_ids:
        r = requests.post(API.format(token=token), data={"chat_id": chat_id, "text": text},
                          timeout=(10, 30))
        if r.ok:
            print(f"Sent to chat ...{chat_id[-3:]}")
        elif r.status_code == 403 and storage.configured():      # blocked the bot
            storage.remove(chat_id)
            print(f"Removed chat ...{chat_id[-3:]}: the person blocked the bot")
        else:
            failed += 1
            # r.text never contains the token, only Telegram's error description
            print(f"Could not send to chat ...{chat_id[-3:]}: {r.status_code} {r.text}")
    return failed


def main():
    load_env()
    dry_run = "--dry-run" in sys.argv
    force = "--force" in sys.argv

    forecasts = build_forecasts()
    text = message_text(forecasts)
    print("\n" + text + "\n")
    if dry_run:
        return
    save_forecasts(forecasts)   # always, also when no message goes out: the website needs it

    if not force:
        now = bishkek_now()
        if not SEND_FROM <= now.hour < SEND_UNTIL:
            print(f"It is {now:%H:%M} in Bishkek, outside {SEND_FROM}:00-{SEND_UNTIL}:00. "
                  "Forecast saved, no message sent.")
            return
        if already_sent_today():
            print("The forecast was already sent today. Forecast saved, no message sent.")
            return
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        sys.exit("TELEGRAM_BOT_TOKEN must be set")
    chat_ids = subscribers()
    if not chat_ids:
        print("No subscribers. Forecast saved, no message sent.")
        return
    failed = send(token, chat_ids, text)
    if failed < len(chat_ids):
        mark_sent()          # at least one person got it: do not send again today
    if failed:
        sys.exit("Some messages were not sent")


if __name__ == "__main__":
    main()
