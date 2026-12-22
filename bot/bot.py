"""Telegram bot: daily air quality forecast for Bishkek. Version for an own computer.

The public bot is bot/index.py on Vercel. Telegram allows only one of the two at a time,
so this program stops if the other one is connected.

Run from the project root (the bot works while this program is running):
    python bot/bot.py              normal mode
    python bot/bot.py --send-now   also send the daily forecast to all subscribers right away (for testing)

Needs TELEGRAM_BOT_TOKEN in .env and trained models (python src/forecast.py train).

Users press buttons at the bottom of the chat (forecast for today and for
tomorrow, now, subscribe or unsubscribe, about). The commands /start, /stop,
/forecast, /tomorrow, /now also work.

All slow work runs in the background, so the buttons answer right away:
  at start and every hour   forecasts for today and tomorrow are calculated and kept ready;
                            yesterday's sensor data is downloaded as soon as the archive
                            publishes it, then the forecasts are recalculated
  00:01 UTC                 forecasts for the new day
  14:00 Bishkek time        daily message to all subscribers
  Monday 03:00 Bishkek      weather history update and retraining on all data
"""
import asyncio
import json
import logging
import os
import sys
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv
from telegram import ReplyKeyboardMarkup, Update
from telegram.error import Forbidden
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bot import messages  # noqa: E402
from bot.messages import (BTN_ABOUT, BTN_FORECAST, BTN_NOW, BTN_SUB, BTN_TOMORROW,  # noqa: E402
                          BTN_UNSUB)
from src import fetch_pm, weather  # noqa: E402
from src.forecast import current_weather, forecast, utc_today  # noqa: E402
from src.forecast import train as train_models  # noqa: E402
from src.load_data import load_air  # noqa: E402

# ---------- Settings ----------
# The sensor archive publishes yesterday's data once a day in the morning (European time),
# so the broadcast must come after that: 14:00 in Bishkek is 09:00 in Central Europe.
SEND_AT = time(14, 0, tzinfo=ZoneInfo("Asia/Bishkek"))     # daily broadcast
RETRAIN_AT = time(3, 0, tzinfo=ZoneInfo("Asia/Bishkek"))   # weekly retraining, Monday night
NEW_DAY_AT = time(0, 1, tzinfo=timezone.utc)               # forecasts for the new UTC day
RETRY_DOWNLOAD_AFTER = timedelta(hours=1)
SUBSCRIBERS_FILE = ROOT / "bot" / "subscribers.json"      # not in Git

logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)  # hide one log line per Telegram request
log = logging.getLogger("bot")


# ---------- Subscribers ----------
def load_subscribers() -> set[int]:
    if SUBSCRIBERS_FILE.exists():
        return set(json.loads(SUBSCRIBERS_FILE.read_text()))
    return set()


def save_subscribers(subs: set[int]) -> None:
    SUBSCRIBERS_FILE.write_text(json.dumps(sorted(subs)))


def keyboard(chat_id: int) -> ReplyKeyboardMarkup:
    """Buttons under the message box. The subscribe button changes with the status."""
    sub_button = BTN_UNSUB if chat_id in load_subscribers() else BTN_SUB
    return ReplyKeyboardMarkup([[BTN_FORECAST, BTN_TOMORROW], [BTN_NOW, BTN_ABOUT], [sub_button]],
                               resize_keyboard=True, is_persistent=True)


async def reply(update: Update, text: str) -> None:
    """Every answer carries the buttons, so they always match the current status."""
    await update.message.reply_text(text, reply_markup=keyboard(update.effective_chat.id))


# ---------- Forecasts kept ready ----------
_ready: dict = {"day": None, "forecasts": {}}   # forecasts for today (0) and tomorrow (1)
_last_download_attempt: datetime | None = None


def data_is_fresh() -> bool:
    return load_air().index.max().date() >= utc_today() - timedelta(days=1)


def calculate_forecasts() -> None:
    """Forecasts for today and tomorrow with the data we have. One weather download for both."""
    today = utc_today()
    w = current_weather()
    ready = {days: forecast(today + timedelta(days=days), weather=w) for days in (0, 1)}
    _ready.update(day=today, forecasts=ready)
    log.info("forecasts ready for %s: today PM2.5 %.0f, tomorrow PM2.5 %.0f (data up to %s)",
             today, ready[0]["pm25"]["value"], ready[1]["pm25"]["value"], ready[0]["last_pm_data"])


def download_data_if_due() -> bool:
    """Try to download yesterday's data, at most once an hour. Returns True if new data came in."""
    global _last_download_attempt
    now = datetime.now(timezone.utc)
    if data_is_fresh():
        return False
    if _last_download_attempt and now - _last_download_attempt < RETRY_DOWNLOAD_AFTER:
        return False
    _last_download_attempt = now
    try:
        fetch_pm.update()
    except Exception:  # noqa: BLE001  a failed download must not stop the bot
        log.exception("data download failed, using the data we have")
        return False
    return data_is_fresh()


def refresh() -> None:
    """Background work: forecasts first (so buttons work), then new data, then forecasts again."""
    try:
        if _ready["day"] != utc_today():
            calculate_forecasts()
        if download_data_if_due():
            log.info("new sensor data downloaded")
            calculate_forecasts()
    except (Exception, SystemExit):  # noqa: BLE001  try again at the next run
        log.exception("background refresh failed")


def get_forecast(days_from_today: int) -> dict:
    """Ready forecast if there is one for today, otherwise calculate it now (slow, rare)."""
    if _ready["day"] != utc_today() or days_from_today not in _ready["forecasts"]:
        calculate_forecasts()
    return _ready["forecasts"][days_from_today]


async def refresh_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    await asyncio.to_thread(refresh)


def retrain() -> None:
    weather.main()   # weather history up to yesterday, needed to train on the new days
    train_models()
    calculate_forecasts()


async def weekly_retrain(context: ContextTypes.DEFAULT_TYPE) -> None:
    log.info("weekly retraining started")
    try:
        await asyncio.to_thread(retrain)
        log.info("weekly retraining done")
    except (Exception, SystemExit):  # noqa: BLE001  keep the old models if something fails
        log.exception("weekly retraining failed, old models are kept")


# ---------- Command and button handlers ----------
def last_full_day() -> dict | None:
    air = load_air()
    full = air[air["count_pm25"] >= 200][["pm25", "pm10"]].dropna()
    if full.empty:
        return None
    day = full.index.max()
    return {"day": str(day.date()), "pm25": full.loc[day, "pm25"], "pm10": full.loc[day, "pm10"]}


def now_message() -> str:
    try:
        live = messages.live_values()
    except Exception as e:  # noqa: BLE001  live API is optional, fall back to daily data
        log.warning("live values failed: %s", e)
        live = None
    return messages.now_text(live, last_full_day())


def subscribe_chat(chat_id: int) -> None:
    subs = load_subscribers()
    subs.add(chat_id)
    save_subscribers(subs)
    log.info("subscribed %s (%d total)", chat_id, len(subs))


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    subscribe_chat(update.effective_chat.id)
    await reply(update, messages.WELCOME.format(time=SEND_AT.strftime("%H:%M")))
    await forecast_cmd(update, context)


async def subscribe(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    subscribe_chat(update.effective_chat.id)
    await reply(update, f"Done, you are subscribed. The forecast will arrive every day at "
                        f"{SEND_AT.strftime('%H:%M')} Bishkek time.")


async def stop(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    subs = load_subscribers()
    subs.discard(update.effective_chat.id)
    save_subscribers(subs)
    await reply(update, "You are unsubscribed. To get daily messages again, press \"Subscribe\".")


async def send_forecast(update: Update, days_from_today: int) -> None:
    ready = _ready["day"] == utc_today() and days_from_today in _ready["forecasts"]
    if not ready:
        await reply(update, "Calculating the forecast, this takes a few seconds...")
    try:
        f = await asyncio.to_thread(get_forecast, days_from_today)
        text = messages.forecast_text(f, messages.WHEN[days_from_today])
    except (Exception, SystemExit) as e:  # noqa: BLE001
        log.exception("forecast failed")
        text = f"Could not calculate the forecast: {e}"
    await reply(update, text)


async def forecast_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await send_forecast(update, 0)


async def tomorrow_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await send_forecast(update, 1)


async def now_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await reply(update, await asyncio.to_thread(now_message))


async def about(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await reply(update, messages.ABOUT)


async def unknown(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await reply(update, "I only understand the buttons at the bottom of the screen.")


# ---------- Daily broadcast ----------
async def daily(context: ContextTypes.DEFAULT_TYPE) -> None:
    subs = load_subscribers()
    log.info("daily broadcast to %d subscribers", len(subs))
    if not subs:
        return
    try:
        await asyncio.to_thread(refresh)  # make sure the newest data is in
        parts = [messages.forecast_text(await asyncio.to_thread(get_forecast, days), messages.WHEN[days])
                 for days in (0, 1)]
        text = "\n\n".join(parts)
    except (Exception, SystemExit):  # noqa: BLE001
        log.exception("daily forecast failed, nothing sent")
        return
    for chat_id in list(subs):
        try:
            await context.bot.send_message(chat_id, text)
        except Forbidden:  # the user blocked the bot
            subs.discard(chat_id)
            log.info("removed %s (blocked the bot)", chat_id)
        except Exception:  # noqa: BLE001  one failed chat must not stop the others
            log.exception("could not send to %s", chat_id)
    save_subscribers(subs)


def main() -> None:
    load_dotenv(ROOT / ".env")
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not token:
        sys.exit("TELEGRAM_BOT_TOKEN is not set. Put it into the .env file.")

    # Starting here would silently disconnect the bot on Vercel
    try:
        info = requests.get(f"https://api.telegram.org/bot{token}/getWebhookInfo", timeout=30).json()
    except requests.RequestException as e:      # the full error text would show the token
        sys.exit(f"No connection to Telegram: {type(e).__name__}")
    if info.get("result", {}).get("url"):
        sys.exit("The bot already runs on Vercel, there is no need to start it here.\n"
                 "To use this version instead: python bot/setup_webhook.py --off")

    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("stop", stop))
    app.add_handler(CommandHandler("forecast", forecast_cmd))
    app.add_handler(CommandHandler("tomorrow", tomorrow_cmd))
    app.add_handler(CommandHandler("now", now_cmd))
    app.add_handler(MessageHandler(filters.Text([BTN_FORECAST]), forecast_cmd))
    app.add_handler(MessageHandler(filters.Text([BTN_TOMORROW]), tomorrow_cmd))
    app.add_handler(MessageHandler(filters.Text([BTN_NOW]), now_cmd))
    app.add_handler(MessageHandler(filters.Text([BTN_SUB]), subscribe))
    app.add_handler(MessageHandler(filters.Text([BTN_UNSUB]), stop))
    app.add_handler(MessageHandler(filters.Text([BTN_ABOUT]), about))
    # Any other text: show the buttons again (added last, so the buttons above win)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, unknown))

    jobs = app.job_queue
    jobs.run_repeating(refresh_job, interval=3600, first=1, name="refresh")
    jobs.run_daily(refresh_job, time=NEW_DAY_AT, name="new-day")
    jobs.run_daily(daily, time=SEND_AT, name="daily")
    jobs.run_daily(weekly_retrain, time=RETRAIN_AT, days=(1,), name="weekly-retrain")
    if "--send-now" in sys.argv:
        jobs.run_once(daily, when=5, name="send-now")

    log.info("Bot is running. Daily forecast at %s Bishkek time. Press Ctrl+C to stop.",
             SEND_AT.strftime("%H:%M"))
    app.run_polling()


if __name__ == "__main__":
    main()
