"""Connect the Telegram bot to its program on Vercel. Run once, on your computer.

    python bot/setup_webhook.py https://your-project.vercel.app
    python bot/setup_webhook.py --status    what Telegram knows about the connection
    python bot/setup_webhook.py --off       disconnect (then bot/bot.py works again)

Reads TELEGRAM_BOT_TOKEN, UPSTASH_REDIS_REST_URL and UPSTASH_REDIS_REST_TOKEN from .env.
At the first connection it also copies bot/subscribers.json to the online list.
"""
import hashlib
import json
import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bot import storage  # noqa: E402


def telegram(method: str, **params):
    token = os.environ["TELEGRAM_BOT_TOKEN"].strip()
    try:
        r = requests.post(f"https://api.telegram.org/bot{token}/{method}", json=params, timeout=30).json()
    except requests.RequestException as e:      # the full error text would show the token
        sys.exit(f"No connection to Telegram: {type(e).__name__}")
    if not r.get("ok"):
        sys.exit(f"Telegram says: {r.get('description')}")
    return r["result"]


def show_status() -> None:
    info = telegram("getWebhookInfo")
    print("Connected to:", info["url"] or "nothing (bot/bot.py can be used)")
    print("Messages waiting:", info["pending_update_count"])
    if info.get("last_error_message"):
        print("Last error (it can be an old one):", info["last_error_message"])


def copy_subscribers() -> None:
    file = ROOT / "bot" / "subscribers.json"
    if not storage.everyone() and file.exists():     # only once, so nobody is subscribed again
        for chat_id in json.loads(file.read_text()):
            storage.add(chat_id)
    print("Subscribers in the online list:", len(storage.everyone()))


def main() -> None:
    load_dotenv(ROOT / ".env")
    if not os.getenv("TELEGRAM_BOT_TOKEN"):
        sys.exit("TELEGRAM_BOT_TOKEN is not set in .env")
    arg = sys.argv[1] if len(sys.argv) > 1 else "--status"
    if arg == "--status":
        show_status()
        return
    if arg == "--off":
        telegram("deleteWebhook")
        show_status()
        return
    if not arg.startswith("https://"):
        sys.exit("Give the address of the project, for example https://my-bot.vercel.app")
    if not storage.configured():
        sys.exit("UPSTASH_REDIS_REST_URL and UPSTASH_REDIS_REST_TOKEN are not set in .env")

    address = arg.rstrip("/")
    page = requests.get(address, timeout=60)
    if page.text.strip() != "The bot is running.":
        sys.exit(f"The program on Vercel is not ready. {address} answers {page.status_code}: "
                 f"{page.text.strip()[:150]}")
    try:
        copy_subscribers()
    except requests.RequestException as e:
        sys.exit(f"The online list does not answer, check both UPSTASH values: {type(e).__name__}")

    token = os.environ["TELEGRAM_BOT_TOKEN"].strip()
    secret = hashlib.sha256(f"webhook:{token}".encode()).hexdigest()   # the same as in index.py
    telegram("setWebhook", url=f"{address}/webhook", secret_token=secret,
             allowed_updates=["message", "my_chat_member"])
    show_status()


if __name__ == "__main__":
    main()
