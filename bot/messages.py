"""Texts the bot sends to people (in Russian, for residents of Bishkek).

Kept separate from bot.py so they can be tested without Telegram.
"""
import requests

SENSOR_ID = 52798
LIVE_URL = f"https://data.sensor.community/airrohr/v1/sensor/{SENSOR_ID}/"
HEADERS = {"User-Agent": "air-quality-kg student project (Bishkek PM forecast)"}

CATEGORY_RU = {
    "Good": "хорошо",
    "Moderate": "умеренно",
    "Unhealthy for sensitive groups": "вредно для чувствительных групп",
    "Unhealthy": "вредно",
    "Very unhealthy": "очень вредно",
    "Hazardous": "опасно",
}
BAD = ["Unhealthy for sensitive groups", "Unhealthy", "Very unhealthy", "Hazardous"]

ADVICE = {
    "Unhealthy for sensitive groups": "Людям с астмой и болезнями сердца или лёгких, пожилым и детям "
                                      "лучше сократить долгие нагрузки на улице.",
    "Unhealthy": "Всем лучше сократить долгие нагрузки на улице, чувствительным группам избегать их.",
    "Very unhealthy": "Всем лучше избегать долгих нагрузок на улице.",
    "Hazardous": "Лучше оставаться в помещении и не проветривать.",
}

ABOUT = (
    "Это учебный проект. Данные с одного недорогого датчика sensor.community на ул. Герцена, "
    "он не откалиброван и во влажную погоду обычно завышает значения. "
    "Прогноз делает линейная модель. Прогноз на сегодня зимой ошибается в среднем примерно на 17 мкг/м³ по PM2.5, на завтра больше."
)

WELCOME = (
    "Привет! Я присылаю прогноз загрязнения воздуха в Бишкеке (PM2.5 и PM10) каждый день в {time} "
    "по Бишкеку. Вы уже подписаны.\n\n"
    "Кнопки внизу экрана:\n"
    "«Прогноз на сегодня» и «Прогноз на завтра»\n"
    "«Сейчас»: последнее измерение датчика\n"
    "«Отписаться» или «Подписаться»: управление рассылкой\n"
    "«О проекте»: откуда данные и насколько точен прогноз"
)


def fmt_date(iso: str) -> str:
    y, m, d = iso.split("-")
    return f"{d}.{m}.{y}"


WHEN = {0: "сегодня", 1: "завтра"}


def forecast_text(f: dict, when: str = "", stale: bool = False) -> str:
    """f: dict from src.forecast.forecast(); when: "сегодня" or "завтра";
    stale: the newest sensor data is older than yesterday."""
    pm25, pm10 = f["pm25"], f["pm10"]
    title = f"на {when}, {fmt_date(f['day'])}" if when else f"на {fmt_date(f['day'])}"
    lines = [
        f"Прогноз воздуха {title}, Бишкек, ул. Герцена",
        "",
        f"PM2.5: около {pm25['value']:.0f} мкг/м³, {CATEGORY_RU[pm25['category']]}",
        f"PM10: около {pm10['value']:.0f} мкг/м³, {CATEGORY_RU[pm10['category']]}",
    ]
    # Alerts are based on PM2.5 only: PM10 bad days are not caught reliably (see README)
    if pm25["category"] in BAD:
        advice = ADVICE[pm25["category"]]
        lines += ["", f"Внимание: {advice[0].lower()}{advice[1:]}"]
    if stale:
        lines += ["", f"Данные датчика пока есть только до {fmt_date(f['last_pm_data'])}, "
                      "поэтому прогноз менее точный, чем обычно."]
    err = f.get("expected_mae", {}).get("pm25")
    if err is not None:
        lines += ["", f"Прогноз примерный: у такого прогноза средняя ошибка зимой около "
                      f"{err:.0f} мкг/м³ по PM2.5."]
    else:
        lines += ["", "Прогноз примерный: точность такого прогноза ещё не проверена."]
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
        return (f"Последнее измерение датчика ({live['time']} UTC):\n"
                f"PM2.5: {live['pm25']:.0f} мкг/м³\nPM10: {live['pm10']:.0f} мкг/м³\n\n"
                "Это одно измерение за пару минут, оно сильно скачет. "
                "Для сравнения с нормами лучше смотреть среднее за день в /forecast.")
    if last_day:
        return (f"Свежих измерений сейчас нет. Медиана за последний полный день "
                f"({fmt_date(last_day['day'])}):\n"
                f"PM2.5: {last_day['pm25']:.0f} мкг/м³\nPM10: {last_day['pm10']:.0f} мкг/м³")
    return "Сейчас не получается получить данные датчика. Попробуйте позже."
