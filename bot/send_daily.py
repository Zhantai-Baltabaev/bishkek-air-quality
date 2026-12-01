"""Daily forecast message without a running bot. Used by GitHub Actions once a day.

Steps: download yesterday's sensor data, update the weather history, retrain the
models on all data, make forecasts for today and tomorrow, send one Telegram
message to every chat id in CHAT_IDS.

Needs two environment variables (in GitHub: repository secrets):
    TELEGRAM_BOT_TOKEN   the bot token
    CHAT_IDS             chat ids separated by commas, e.g. 123456789,987654321

Locally (reads .env if it exists):
    python bot/send_daily.py            calculate and send
    python bot/send_daily.py --dry-run  calculate and print, send nothing
"""
import os
import sys
from datetime import timedelta
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bot import messages  # noqa: E402
from src import fetch_pm, weather  # noqa: E402
from src.forecast import current_weather, forecast, train, utc_today  # noqa: E402

API = "https://api.telegram.org/bot{token}/sendMessage"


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
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_ids = [c.strip() for c in os.getenv("CHAT_IDS", "").split(",") if c.strip()]
    if not dry_run and (not token or not chat_ids):
        sys.exit("TELEGRAM_BOT_TOKEN and CHAT_IDS must be set")

    text = build_text()
    print("\n" + text + "\n")
    if dry_run:
        return
    if send(token, chat_ids, text):
        sys.exit("Some messages were not sent")


if __name__ == "__main__":
    main()
