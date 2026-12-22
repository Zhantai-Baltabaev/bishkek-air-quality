"""The bot that is always on. Runs on Vercel, no own computer needed.

Telegram calls this program for every message (this is called a webhook), it answers
and stops. It calculates nothing: the forecast is read from data/forecast.json, which
bot/send_daily.py makes on GitHub every day. Subscribers are in bot/storage.py.

On Vercel the folder bot/ is the root of the project. Environment variables there:
    TELEGRAM_BOT_TOKEN, UPSTASH_REDIS_REST_URL, UPSTASH_REDIS_REST_TOKEN
"""
import hashlib
import hmac
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from flask import Flask, request

sys.path.insert(0, str(Path(__file__).resolve().parent))
import messages  # noqa: E402
import storage  # noqa: E402

FORECAST_URL = ("https://raw.githubusercontent.com/Zhantai-Baltabaev/bishkek-air-quality/"
                "main/data/forecast.json")
BISHKEK = timezone(timedelta(hours=6))
SEND_TIME = "14:00"

app = Flask(__name__)


def webhook_secret(token: str) -> str:
    """Telegram sends this word with every call, so nobody else can pretend to be Telegram.
    It is made from the bot token and does not reveal it."""
    return hashlib.sha256(f"webhook:{token}".encode()).hexdigest()


def reply(chat_id: int, text: str, subscribed: bool) -> None:
    """Send a message with the buttons under it."""
    token = os.environ["TELEGRAM_BOT_TOKEN"].strip()
    sub_button = messages.BTN_UNSUB if subscribed else messages.BTN_SUB
    buttons = [[messages.BTN_FORECAST, messages.BTN_TOMORROW],
               [messages.BTN_NOW, messages.BTN_ABOUT], [sub_button]]
    r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage", timeout=(5, 15), json={
        "chat_id": chat_id, "text": text,
        "reply_markup": {"keyboard": buttons, "resize_keyboard": True, "is_persistent": True}})
    if not r.ok:
        print(f"Telegram did not accept the answer: {r.status_code} {r.text}")


def forecast_message(days_from_today: int) -> str:
    day = str(datetime.now(BISHKEK).date() + timedelta(days=days_from_today))
    try:
        r = requests.get(FORECAST_URL, timeout=(5, 10))
        r.raise_for_status()
        by_day = {f["day"]: f for f in r.json()["forecasts"]}
    except (requests.RequestException, ValueError, KeyError) as e:
        print(f"Could not read the forecast: {type(e).__name__}")
        return "Could not get the forecast right now. Please try again in a few minutes."
    if day not in by_day:
        return (f"There is no forecast for {messages.WHEN[days_from_today]} yet. "
                f"A new one is made every day at about {SEND_TIME} Bishkek time.")
    return messages.forecast_text(by_day[day], messages.WHEN[days_from_today])


def now_message() -> str:
    try:
        live = messages.live_values()
    except (requests.RequestException, ValueError, KeyError) as e:
        print(f"Could not read the sensor: {type(e).__name__}")
        live = None
    return messages.now_text(live, None)


def handle_message(chat_id: int, text: str) -> None:
    # "/start@air_pollution_MY_bot abc" -> "/start"
    word = text.split()[0].split("@")[0].lower() if text.startswith("/") else text

    if word in ("/start", messages.BTN_SUB):
        storage.add(chat_id)
        if word == "/start":
            reply(chat_id, messages.WELCOME.format(time=SEND_TIME), True)
            reply(chat_id, forecast_message(0), True)
        else:
            reply(chat_id, f"Done, you are subscribed. The forecast will arrive every day at "
                           f"{SEND_TIME} Bishkek time.", True)
        return
    if word in ("/stop", messages.BTN_UNSUB):
        storage.remove(chat_id)
        reply(chat_id, "You are unsubscribed. To get daily messages again, press \"Subscribe\".", False)
        return

    if word in ("/forecast", messages.BTN_FORECAST):
        answer = forecast_message(0)
    elif word in ("/tomorrow", messages.BTN_TOMORROW):
        answer = forecast_message(1)
    elif word in ("/now", messages.BTN_NOW):
        answer = now_message()
    elif word == messages.BTN_ABOUT:
        answer = messages.ABOUT
    else:
        answer = "I only understand the buttons at the bottom of the screen."
    reply(chat_id, answer, storage.is_subscribed(chat_id))


@app.get("/")
def home():
    missing = [name for name in ("TELEGRAM_BOT_TOKEN", "UPSTASH_REDIS_REST_URL",
                                 "UPSTASH_REDIS_REST_TOKEN") if not os.getenv(name)]
    return f"Settings missing: {', '.join(missing)}" if missing else "The bot is running."


@app.post("/webhook")
def webhook():
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    given = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not token or not hmac.compare_digest(given.encode(), webhook_secret(token).encode()):
        return "forbidden", 403

    update = request.get_json(silent=True) or {}
    chat_id = None
    try:
        if "my_chat_member" in update:       # someone blocked the bot or came back
            member = update["my_chat_member"]
            if member["new_chat_member"]["status"] in ("kicked", "left"):
                storage.remove(member["chat"]["id"])
        elif "message" in update:
            chat_id = update["message"]["chat"]["id"]
            handle_message(chat_id, (update["message"].get("text") or "").strip())
    except Exception as e:  # noqa: BLE001
        # Only the type of the error: its text can contain an address with the token
        print(f"Update failed: {type(e).__name__}")
        if chat_id is not None:
            try:
                reply(chat_id, "Something went wrong. Please try again in a minute.", True)
            except requests.RequestException:
                pass
    return "ok"      # always 200, otherwise Telegram sends the same message again and again
