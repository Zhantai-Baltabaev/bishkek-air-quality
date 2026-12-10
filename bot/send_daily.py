"""Daily forecast message without a running bot. Used by GitHub Actions once a day.

Steps: download yesterday's sensor data, update the weather history, retrain the
models on all data, make forecasts for today and tomorrow, send one Telegram
message to every chat id in CHAT_IDS.

Needs two environment variables (in GitHub: repository secrets):
    TELEGRAM_BOT_TOKEN   the bot token
    CHAT_IDS             chat ids separated by commas, e.g. 123456789,987654321

Two guards, because GitHub can start a scheduled run many hours late:
- it sends only between SEND_FROM and SEND_UNTIL o'clock Bishkek time;
- it sends at most once per Bishkek day (the date is kept in data/last_sent.txt).

Locally (reads .env if it exists):
    python bot/send_daily.py            calculate and send (with the guards)
    python bot/send_daily.py --force    send even outside the hours or a second time today
    python bot/send_daily.py --dry-run  calculate and print, send nothing
"""
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bot import messages  # noqa: E402
from src import fetch_pm, weather  # noqa: E402
from src.forecast import current_weather, forecast, train, utc_today  # noqa: E402

API = "https://api.telegram.org/bot{token}/sendMessage"
BISHKEK = ZoneInfo("Asia/Bishkek")
SEND_FROM, SEND_UNTIL = 12, 20     # hours, Bishkek time
LAST_SENT = ROOT / "data" / "last_sent.txt"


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


def build_text() -> str:
    try:
        fetch_pm.update()
    except Exception as e:  # noqa: BLE001  old data still gives a forecast, only less accurate
        print(f"Sensor data download failed, using the data we have: {e}")
    weather.main()
    train()
    w = current_weather()
    today = utc_today()
    parts = [messages.forecast_text(forecast(today + timedelta(days=d), weather=w),
                                    messages.WHEN[d]) for d in (0, 1)]
    return "\n\n".join(parts)


def send(token: str, chat_ids: list[str], text: str) -> int:
    failed = 0
    for chat_id in chat_ids:
        r = requests.post(API.format(token=token), data={"chat_id": chat_id, "text": text},
                          timeout=(10, 30))
        if r.ok:
            print(f"Sent to chat ...{chat_id[-3:]}")
        else:
            failed += 1
            # r.text never contains the token, only Telegram's error description
            print(f"Could not send to chat ...{chat_id[-3:]}: {r.status_code} {r.text}")
    return failed


def main():
    load_env()
    dry_run = "--dry-run" in sys.argv
    force = "--force" in sys.argv
    if not dry_run and not force:
        now = bishkek_now()
        if not SEND_FROM <= now.hour < SEND_UNTIL:
            print(f"It is {now:%H:%M} in Bishkek, outside {SEND_FROM}:00-{SEND_UNTIL}:00. "
                  "Nothing sent.")
            return
        if already_sent_today():
            print("The forecast was already sent today. Nothing sent.")
            return
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_ids = [c.strip() for c in os.getenv("CHAT_IDS", "").split(",") if c.strip()]
    if not dry_run and (not token or not chat_ids):
        sys.exit("TELEGRAM_BOT_TOKEN and CHAT_IDS must be set")

    text = build_text()
    print("\n" + text + "\n")
    if dry_run:
        return
    failed = send(token, chat_ids, text)
    if failed < len(chat_ids):
        mark_sent()          # at least one person got it: do not send again today
    if failed:
        sys.exit("Some messages were not sent")


if __name__ == "__main__":
    main()
