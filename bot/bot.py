"""Telegram bot: daily air quality forecast for Bishkek.

Run from the project root (the bot works while this program is running):
    python bot/bot.py              normal mode
    python bot/bot.py --send-now   also send the daily forecast to all subscribers right away (for testing)

Needs TELEGRAM_BOT_TOKEN in .env and a trained model (python src/forecast.py train).

While it runs, the bot keeps itself up to date:
  every hour       downloads yesterday's sensor data as soon as the archive publishes it
  every Monday     updates the weather history and retrains the models on all data

Users press buttons at the bottom of the chat (forecast for today and for
tomorrow, now, subscribe or unsubscribe, about). The commands /start, /stop,
/forecast, /tomorrow, /now also work.
"""
import asyncio
import json
import logging
import os
import sys
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from telegram import ReplyKeyboardMarkup, Update
from telegram.error import Forbidden
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bot import messages  # noqa: E402
from src import fetch_pm, weather  # noqa: E402
from src.forecast import forecast, utc_today  # noqa: E402
from src.forecast import train as train_models  # noqa: E402
from src.load_data import load_air  # noqa: E402

# ---------- Settings ----------
# The sensor archive publishes yesterday's data once a day in the morning (European time),
# so the broadcast must come after that: 14:00 in Bishkek is 09:00 in Central Europe.
SEND_AT = time(14, 0, tzinfo=ZoneInfo("Asia/Bishkek"))  # daily broadcast time
RETRAIN_AT = time(3, 0, tzinfo=ZoneInfo("Asia/Bishkek"))  # weekly retraining, Monday night
SUBSCRIBERS_FILE = ROOT / "bot" / "subscribers.json"     # not in Git

# Button labels
BTN_FORECAST = "Forecast for today"
BTN_TOMORROW = "Forecast for tomorrow"
BTN_NOW = "Now"
BTN_SUB = "Subscribe"
BTN_UNSUB = "Unsubscribe"
BTN_ABOUT = "About"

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


# ---------- Forecast (slow work runs in a thread so the bot keeps answering) ----------
_cache: dict = {}
# The archive publishes yesterday's data once a day in the morning (European time).
# Before that every download attempt fails, and the server can be slow, so after a
# failed attempt the bot waits an hour before trying again instead of trying on every request.
RETRY_DOWNLOAD_AFTER = timedelta(hours=1)
_last_download_attempt: datetime | None = None


def update_data_if_due() -> None:
    global _last_download_attempt
    now = datetime.now(timezone.utc)
    if _last_download_attempt and now - _last_download_attempt < RETRY_DOWNLOAD_AFTER:
        return
    _last_download_attempt = now
    try:
        fetch_pm.update()
    except Exception:  # noqa: BLE001  a failed download must not stop the forecast
        log.exception("data download failed, using the data we have")


def make_forecast(days_from_today: int = 0) -> tuple[dict, bool]:
    """Forecast for today (0) or tomorrow (1), UTC days. Updates PM data if needed.

    Returns the forecast and whether the PM data is stale (yesterday not published yet).
    Cached per day once yesterday's data is in.
    """
    today = utc_today()
    key = (today, days_from_today)
    if key in _cache:
        return _cache[key], False
    yesterday = today - timedelta(days=1)
    if load_air().index.max().date() < yesterday:
        update_data_if_due()
    try:
        f = forecast(today + timedelta(days=days_from_today))
    except SystemExit as e:  # some helpers exit with a message when a file is missing
        raise RuntimeError(str(e)) from None
    stale = f["last_pm_data"] < str(yesterday)
    # Only cache once yesterday's data is in: otherwise the next request retries the download
    if not stale:
        _cache[key] = f
    return f, stale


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


# ---------- Command handlers ----------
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
    await reply(update, "Calculating the forecast, this takes a few seconds...")
    try:
        f, stale = await asyncio.to_thread(make_forecast, days_from_today)
        text = messages.forecast_text(f, messages.WHEN[days_from_today], stale)
    except Exception as e:  # noqa: BLE001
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


# ---------- Keeping the data and models fresh ----------
def data_is_fresh() -> bool:
    return load_air().index.max().date() >= utc_today() - timedelta(days=1)


async def hourly_data(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Download yesterday's data as soon as it is published (at most one try per hour)."""
    if await asyncio.to_thread(data_is_fresh):
        return
    await asyncio.to_thread(update_data_if_due)
    if await asyncio.to_thread(data_is_fresh):
        _cache.clear()  # forecasts made with older data are replaced on the next request
        log.info("new sensor data downloaded")


def retrain() -> None:
    weather.main()   # weather history up to yesterday, needed to train on the new days
    train_models()


async def weekly_retrain(context: ContextTypes.DEFAULT_TYPE) -> None:
    log.info("weekly retraining started")
    try:
        await asyncio.to_thread(retrain)
        _cache.clear()
        log.info("weekly retraining done")
    except (Exception, SystemExit):  # noqa: BLE001  keep the old models if something fails
        log.exception("weekly retraining failed, old models are kept")


# ---------- Daily broadcast ----------
async def daily(context: ContextTypes.DEFAULT_TYPE) -> None:
    subs = load_subscribers()
    log.info("daily broadcast to %d subscribers", len(subs))
    if not subs:
        return
    try:
        parts = []
        for days in (0, 1):
            f, stale = await asyncio.to_thread(make_forecast, days)
            parts.append(messages.forecast_text(f, messages.WHEN[days], stale))
        text = "\n\n".join(parts)
    except Exception:  # noqa: BLE001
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
    app.job_queue.run_daily(daily, time=SEND_AT, name="daily")
    app.job_queue.run_repeating(hourly_data, interval=3600, first=60, name="hourly-data")
    app.job_queue.run_daily(weekly_retrain, time=RETRAIN_AT, days=(1,), name="weekly-retrain")
    if "--send-now" in sys.argv:
        app.job_queue.run_once(daily, when=5, name="send-now")

    log.info("Bot is running. Daily forecast at %s Bishkek time. Press Ctrl+C to stop.",
             SEND_AT.strftime("%H:%M"))
    app.run_polling()


if __name__ == "__main__":
    main()
