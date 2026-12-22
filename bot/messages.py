"""Texts the bot sends to people.

Used by both versions of the bot: index.py (always on, Vercel) and bot.py (own computer).
"""
import requests

SENSOR_ID = 52798
LIVE_URL = f"https://data.sensor.community/airrohr/v1/sensor/{SENSOR_ID}/"
HEADERS = {"User-Agent": "air-quality-kg student project (Bishkek PM forecast)"}
UNITS = "µg/m³"

# Button labels
BTN_FORECAST = "Forecast for today"
BTN_TOMORROW = "Forecast for tomorrow"
BTN_NOW = "Now"
BTN_SUB = "Subscribe"
BTN_UNSUB = "Unsubscribe"
BTN_ABOUT = "About"

CATEGORY_TEXT = {
    "Good": "good",
    "Moderate": "moderate",
    "Unhealthy for sensitive groups": "unhealthy for sensitive groups",
    "Unhealthy": "unhealthy",
    "Very unhealthy": "very unhealthy",
    "Hazardous": "hazardous",
}
BAD = ["Unhealthy for sensitive groups", "Unhealthy", "Very unhealthy", "Hazardous"]

ADVICE = {
    "Unhealthy for sensitive groups": "People with asthma, heart or lung disease, older adults and "
                                      "children should reduce long or heavy activity outdoors.",
    "Unhealthy": "Everyone should reduce long or heavy activity outdoors; sensitive groups should avoid it.",
    "Very unhealthy": "Everyone should avoid long or heavy activity outdoors.",
    "Hazardous": "Stay indoors and keep windows closed.",
}

ABOUT = (
    "This is a student project. The data come from one low-cost sensor of the sensor.community "
    "network on Gertsena St. It is not calibrated and usually reads too high in humid weather. "
    "The forecast is made by a linear model. In winter the forecast for today is off by about "
    f"17 {UNITS} of PM2.5 on average, the forecast for tomorrow by more.\n\n"
    "Charts of all data since 2020: https://bishkek-air-quality.streamlit.app\n"
    "Code and results: https://github.com/Zhantai-Baltabaev/bishkek-air-quality"
)

WELCOME = (
    "Hi! I send a forecast of air pollution in Bishkek (PM2.5 and PM10) every day at {time} "
    "Bishkek time. You are subscribed.\n\n"
    "Buttons at the bottom of the screen:\n"
    "\"Forecast for today\" and \"Forecast for tomorrow\"\n"
    "\"Now\": the latest sensor reading\n"
    "\"Unsubscribe\" or \"Subscribe\": daily messages on or off\n"
    "\"About\": where the data come from and how accurate the forecast is"
)

WHEN = {0: "today", 1: "tomorrow"}


def fmt_date(iso: str) -> str:
    y, m, d = iso.split("-")
    return f"{d}.{m}.{y}"


def forecast_text(f: dict, when: str = "", stale: bool = False) -> str:
    """f: dict from src.forecast.forecast(); when: "today" or "tomorrow".

    stale (the newest sensor data is older than yesterday) is not shown as a separate
    note: the error line already uses the error of the horizon that was actually used."""
    pm25, pm10 = f["pm25"], f["pm10"]
    title = f"for {when}, {fmt_date(f['day'])}" if when else f"for {fmt_date(f['day'])}"
    lines = [
        f"Air quality forecast {title}, Bishkek, Gertsena St.",
        "",
        f"PM2.5: about {pm25['value']:.0f} {UNITS}, {CATEGORY_TEXT[pm25['category']]}",
        f"PM10: about {pm10['value']:.0f} {UNITS}, {CATEGORY_TEXT[pm10['category']]}",
    ]
    # Alerts are based on PM2.5 only: PM10 bad days are not caught reliably (see README)
    if pm25["category"] in BAD:
        lines += ["", f"Warning: {ADVICE[pm25['category']]}"]
    err = f.get("expected_mae", {}).get("pm25")
    if err is not None:
        lines += ["", f"This is an estimate: in winter this kind of forecast is off by about "
                      f"{err:.0f} {UNITS} of PM2.5 on average."]
    else:
        lines += ["", "This is an estimate: the accuracy of this kind of forecast has not been measured yet."]
    return "\n".join(lines)


def live_values() -> dict | None:
    """Latest readings of the sensor (last few minutes), or None if unavailable."""
    r = requests.get(LIVE_URL, headers=HEADERS, timeout=(10, 30))
    r.raise_for_status()
    data = r.json()
    if not data:
        return None
    latest = max(data, key=lambda x: x["timestamp"])
    values = {v["value_type"]: float(v["value"]) for v in latest["sensordatavalues"]}
    if "P2" not in values or "P1" not in values:
        return None
    return {"time": latest["timestamp"], "pm25": values["P2"], "pm10": values["P1"]}


def now_text(live: dict | None, last_day: dict | None) -> str:
    """live: from live_values(); last_day: {'day', 'pm25', 'pm10'} daily medians as fallback."""
    if live:
        return (f"Latest sensor reading ({live['time']} UTC):\n"
                f"PM2.5: {live['pm25']:.0f} {UNITS}\nPM10: {live['pm10']:.0f} {UNITS}\n\n"
                "This is a single reading over a couple of minutes and it jumps a lot. "
                "To compare with health guidelines, use the daily forecast.")
    if last_day:
        return (f"No fresh readings right now. Median of the last full day "
                f"({fmt_date(last_day['day'])}):\n"
                f"PM2.5: {last_day['pm25']:.0f} {UNITS}\nPM10: {last_day['pm10']:.0f} {UNITS}")
    return "Could not get the sensor data right now. Please try again later."
