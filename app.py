"""Website about air pollution in Bishkek. Three pages:

    Today      air right now, what you can do outside, forecast for today and tomorrow
    History    every day since 2020: calendar, trend, months, years, search by date
    Guide      what PM2.5 and PM10 are, for people who have never heard of them

HTML and colors are in web/blocks.py.

Run from the project root:
    python -m streamlit run app.py
"""
import json
import threading
from datetime import date, timedelta
from pathlib import Path

import altair as alt
import pandas as pd
import requests
import streamlit as st

from src.load_data import data_files, load_air
from web import blocks
from web.blocks import CATEGORIES, COLORS, LABEL, MONTHS, UNITS, WHO_LIMIT, cat_index

BOT_URL = "https://t.me/air_pollution_MY_bot"
BOT_NAME = "@air_pollution_MY_bot"
GITHUB_URL = "https://github.com/Zhantai-Baltabaev/bishkek-air-quality"
WHO_FACTS_URL = "https://www.who.int/news-room/fact-sheets/detail/ambient-(outdoor)-air-quality-and-health"
LIVE_URL = "https://data.sensor.community/airrohr/v1/sensor/52798/"
BISHKEK_UTC_OFFSET = pd.Timedelta(hours=6)
FORECAST_FILE = Path(__file__).parent / "data" / "forecast.json"
MIN_COUNT = 100                          # fewer sensor readings: not a full day
LIVE_MAX_AGE = pd.Timedelta(hours=1)     # an older reading is not called "now"

st.set_page_config(page_title="Bishkek air", page_icon=":material/air:", layout="wide")
st.markdown(blocks.CSS, unsafe_allow_html=True)


# ---------- Helpers ----------
def html(text):
    st.markdown(text, unsafe_allow_html=True)


def heading(css_class, level, title, text):
    html(f'<div class="{css_class}" role="heading" aria-level="{level}">{title}</div>'
         + (f'<div class="sub">{text}</div>' if text else ""))


def page_title(title, text=""):
    heading("title", 1, title, text)


def section(title, text=""):
    heading("sec", 2, title, text)


def panel(name):
    """White rounded panel."""
    return st.container(key=f"panel-{name}")


def choose(label, options, key, default, **kwargs):
    """Row of buttons where one option is always selected (a second click on the selected
    button would normally unselect it). The choice survives switching between pages."""
    memory = f"{key}_last"
    if st.session_state.get(memory) not in options:
        st.session_state[memory] = default
    if st.session_state.get(key) not in options:
        st.session_state[key] = st.session_state[memory]

    def keep_one():
        if st.session_state[key] is None:
            st.session_state[key] = st.session_state[memory]

    value = st.segmented_control(label, options, key=key, on_change=keep_one, **kwargs)
    value = value if value in options else st.session_state[memory]
    st.session_state[memory] = value
    return value


def bishkek_now():
    return pd.Timestamp.now(tz="UTC").tz_localize(None) + BISHKEK_UTC_OFFSET


def long_date(d):
    return f"{d.day} {d:%B %Y}"


def footer():
    html(blocks.one_line(f"""
        <div class="footer">Data: sensor 52798 of <a href="https://sensor.community/">
        sensor.community</a> on Gertsena St., open archive (DbCL license). Weather for the
        forecast: <a href="https://open-meteo.com/">Open-Meteo</a>. Student project by
        Zhantai Baltabaev, not an official air quality service.<br>
        <a href="{BOT_URL}">Telegram bot</a>, <a href="{GITHUB_URL}">code and model results</a>
        </div>"""))


# ---------- Data ----------
def fetch_live():
    """Latest reading of the sensor (the API keeps only the last few minutes), or None."""
    try:
        r = requests.get(LIVE_URL, timeout=(3, 5),
                         headers={"User-Agent": "air-quality-kg student project (Bishkek PM)"})
        r.raise_for_status()
        data = r.json()
    except (requests.RequestException, ValueError):
        return None
    readings = []
    for item in data or []:
        try:
            values = {v["value_type"]: v["value"] for v in item["sensordatavalues"]}
            readings.append({"time": pd.Timestamp(item["timestamp"]) + BISHKEK_UTC_OFFSET,
                             "pm25": float(values["P2"]), "pm10": float(values["P1"])})
        except (KeyError, ValueError, TypeError):
            continue
    return max(readings, key=lambda x: x["time"]) if readings else None


@st.cache_resource
def _live_store():
    # Shared by all visitors of the site: the last good reading and when we last asked
    return {"reading": None, "asked": None}


def _update_live(store):
    fresh = fetch_live()
    if fresh is not None:
        store["reading"] = fresh


def live_values():
    """Last good sensor reading. The sensor is asked at most once a minute, in the
    background, so a slow or silent sensor never makes the page wait. Only when there is
    no reading yet (right after the site starts) the page waits up to 3 seconds for it."""
    store = _live_store()
    now = pd.Timestamp.now(tz="UTC")
    if store["asked"] is None or now - store["asked"] > pd.Timedelta(minutes=1):
        store["asked"] = now
        worker = threading.Thread(target=_update_live, args=(store,), daemon=True)
        worker.start()
        if store["reading"] is None:
            worker.join(timeout=3)
    return store["reading"]


@st.cache_data
def _read_forecasts(stamp):
    # stamp = file modification time: a new forecast file is read again automatically
    try:
        saved = json.loads(FORECAST_FILE.read_text())
        return {f["day"]: f for f in saved["forecasts"]}, saved.get("made_at_utc")
    except (OSError, ValueError, KeyError, TypeError):
        return {}, None


def get_forecasts():
    return _read_forecasts(FORECAST_FILE.stat().st_mtime if FORECAST_FILE.exists() else None)


@st.cache_data
def _read_air(files_stamp):
    # files_stamp changes when files in data/raw change, then the data is read again
    return load_air()


def get_air():
    return _read_air(tuple((f.name, f.stat().st_mtime) for f in data_files()))


def latest_full_day(air):
    """Last day with enough sensor readings for both pollutants."""
    full = air.dropna(subset=["pm25", "pm10"])
    enough = full[full["count_pm25"].fillna(0) >= MIN_COUNT]
    full = enough if not enough.empty else full
    return None if full.empty else full.index.max()


# ---------- Page 1: today ----------
def newest_values(air):
    """The best answer to "how is the air now": a fresh sensor reading, else the forecast
    for today, else the last measured day. The label always says which one it is."""
    now = bishkek_now()
    live = live_values()
    if live is not None and now - live["time"] <= LIVE_MAX_AGE:
        return {"pm25": live["pm25"], "pm10": live["pm10"], "about": False,
                "label": f"Bishkek right now, sensor reading at {live['time']:%H:%M}",
                "question": "What can I do right now?",
                "note": "One reading of one sensor on Gertsena St. It jumps during the day. "}
    today = get_forecasts()[0].get(str(now.date()))
    if today:
        return {"pm25": today["pm25"]["value"], "pm10": today["pm10"]["value"], "about": True,
                "label": "Bishkek today, forecast",
                "question": "What can I do today?",
                "note": "The sensor is not answering at the moment, so this is the forecast. "}
    day = latest_full_day(air)
    if day is None:
        return None
    return {"pm25": air.loc[day, "pm25"], "pm10": air.loc[day, "pm10"], "about": False,
            "label": f"Bishkek, last measured day: {long_date(day)}",
            "question": "What to do on a day like this",
            "note": "The sensor is not answering at the moment, so this is a daily median. "}


@st.fragment(run_every=120)      # this part of the page refreshes itself every 2 minutes
def now_part(air):
    x = newest_values(air)
    if x is None:
        st.info("No data yet.")
        return
    now = bishkek_now()
    svg = blocks.scene_svg(x["pm25"], now.hour + now.minute / 60, now.dayofyear)
    html(blocks.hero("scene-now", svg, x["label"], x["pm25"], x["pm10"],
                     x["note"] + "The haze in the picture follows PM2.5: the dirtier the air, "
                     "the less you see of the mountains.", x["about"]))

    section(x["question"])
    who = choose("Who is asking?", ["adult", "sensitive"], "who", "adult",
                 format_func={"adult": "Healthy adult", "sensitive": "Sensitive group"}.get)
    worst = max(cat_index(x["pm25"], "pm25"), cat_index(x["pm10"], "pm10"))
    html(blocks.advice(worst, who))
    st.caption("Sensitive group: children and teenagers, older adults, pregnant women, people with "
               "asthma, heart or lung disease. Sport and walks follow the US EPA activity guide for "
               "particle pollution, windows and masks are general advice. Not medical advice.")


def today_page():
    air = get_air()
    now_part(air)

    # Forecast
    by_day, made = get_forecasts()
    today = bishkek_now().date()
    tomorrow = today + timedelta(days=1)
    f0, f1 = by_day.get(str(today)), by_day.get(str(tomorrow))
    section("Forecast", blocks.compare_days(f0, f1))
    left, right = st.columns(2)
    with left:
        html(blocks.ticket("Today", f"{today.day} {today:%B}", f0))
    with right:
        html(blocks.ticket("Tomorrow", f"{tomorrow.day} {tomorrow:%B}", f1))
    made_text = f" Made {made} UTC." if made else ""
    st.caption(f"Values in {UNITS}, median of the day from 06:00 to 06:00 Bishkek time. The white "
               "mark is the forecast, the thin line above it shows the average error of such "
               f"forecasts in past winters. Ridge regression on sensor history and weather.{made_text}")

    html(blocks.telegram_strip(BOT_URL, BOT_NAME, f1))

    # Last measured day against the same month of all years
    day = latest_full_day(air)
    if day is not None:
        value = air.loc[day, "pm25"]
        month = air.loc[air.index.month == day.month, "pm25"].dropna()
        lower = (month < value).mean() * 100
        section(f"Is this normal for {day:%B}?",
                f"The last measured day, {long_date(day)}, against {len(month)} {day:%B} days "
                f"since {air.index.min().year}.")
        html(blocks.facts([
            (f"{value:.0f} {UNITS}", f"PM2.5 on {day.day} {day:%B}"),
            (f"{month.median():.0f} {UNITS}", f"a typical {day:%B} day"),
            (f"{lower:.0f}%", f"of {day:%B} days were cleaner")]))
    st.page_link(HISTORY, label="Explore every day since 2020", icon=":material/calendar_month:")
    footer()


# ---------- Page 2: history ----------
def view_calendar(data, pollutant):
    years = sorted(data.index.year.unique().tolist(), reverse=True)
    year = choose("Year", years, "cal_year", years[0])
    part = data[data.index.year == year]
    good = sum(cat_index(v, pollutant) == 0 for v in part)
    bad = sum(cat_index(v, pollutant) >= 2 for v in part)
    html(blocks.facts([
        (f"{good}", "days with good air"),
        (f"{bad}", "unhealthy days, orange or worse"),
        (f"{part.max():.0f} {UNITS}", f"worst day, {part.idxmax().day} {part.idxmax():%B}"),
        (f"{len(part)}", "days with data")]))
    html(blocks.calendar({(d.month, d.day): v for d, v in part.items()}, year, pollutant))
    st.caption("One square is one day. Point at it or tap it to see the value. Grey: no data.")


def view_trend(data, pollutant):
    first, last = data.index.min().date(), data.index.max().date()
    period = choose("Period", ["30 days", "12 months", "All", "Dates"], "period", "12 months")
    start, end = {"30 days": (last - timedelta(days=29), last),
                  "12 months": (last - timedelta(days=364), last)}.get(period, (first, last))
    if period == "Dates":
        start, end = st.slider("Dates", min_value=first, max_value=last,
                               value=(max(first, last - timedelta(days=180)), last),
                               format="YYYY-MM-DD")
    part = data.loc[str(start):str(end)]
    if part.empty:
        st.info("No data for these dates. Choose a longer period.")
        return
    limit = WHO_LIMIT[pollutant]
    over = int((part > limit).sum())
    html(blocks.facts([
        (f"{part.mean():.0f} {UNITS}", "mean"),
        (f"{part.max():.0f} {UNITS}", f"worst day, {long_date(part.idxmax())}"),
        (f"{over * 100 / len(part):.0f}%",
         f"of days above the WHO guideline of {limit} ({over} of {len(part)})")]))

    daily = pd.DataFrame({"Date": part.index, "Value": part.to_numpy(),
                          "Category": [CATEGORIES[cat_index(v, pollutant)] for v in part]})
    line = alt.Chart(daily).mark_line(color="#a9bfd8", strokeWidth=1).encode(
        x=alt.X("Date:T", title=None), y=alt.Y("Value:Q", title=UNITS))
    points = alt.Chart(daily).mark_circle(size=40, opacity=0.95).encode(
        x="Date:T", y="Value:Q",
        color=alt.Color("Category:N", scale=alt.Scale(domain=CATEGORIES, range=COLORS), legend=None),
        tooltip=[alt.Tooltip("Date:T", format="%d %b %Y"),
                 alt.Tooltip("Value:Q", format=".1f", title=LABEL[pollutant]), "Category:N"])
    who = pd.DataFrame({"y": [limit], "t": [f"WHO guideline {limit}"]})
    rule = alt.Chart(who).mark_rule(color="#1f5fb3", strokeDash=[6, 4], strokeWidth=2).encode(y="y:Q")
    text = alt.Chart(who).mark_text(align="left", dx=6, dy=-8, color="#1f5fb3", fontSize=13,
                                    fontWeight="bold").encode(x=alt.value(0), y="y:Q", text="t:N")
    # configure() replaces all settings made before it, so it goes first
    chart = ((line + points + rule + text).properties(height=380)
             .configure(background="#ffffff")
             .configure_axis(labelFontSize=13, titleFontSize=13, labelColor="#33425a",
                             titleColor="#33425a", gridColor="#e8edf3", domainColor="#c5d0dc")
             .configure_view(stroke=None))
    st.altair_chart(chart, width="stretch")


def view_months(data, pollutant):
    groups = data.groupby([data.index.year, data.index.month])
    table = {key: (g.mean(), len(g)) for key, g in groups}
    html(blocks.month_table(table, sorted({y for y, _ in table}), pollutant))
    st.caption(f"Monthly mean, {UNITS}. A smaller cell: fewer than 15 days of data. Grey: no data.")


def view_years(data, pollutant):
    counts = {}
    for year, g in data.groupby(data.index.year):
        cats = [cat_index(v, pollutant) for v in g]
        counts[year] = [cats.count(i) for i in range(len(CATEGORIES))]
    html(blocks.year_bars(counts))
    st.caption("Numbers are days. The first and the last year are not complete, and some years "
               "have gaps, so compare shares with care.")


def view_day(data, pollutant):
    first, last = data.index.min().date(), data.index.max().date()
    picked = st.date_input("Pick any day, for example a birthday", value=last,
                           min_value=first, max_value=last, format="DD/MM/YYYY")
    if not isinstance(picked, date):
        return
    stamp = pd.Timestamp(picked)
    if stamp in data.index:
        v = data.loc[stamp]
        i = cat_index(v, pollutant)
        html(f'<div class="facts"><div class="fact"><b>{v:.0f} {UNITS}</b>'
             f"<span>{long_date(picked)}</span></div>"
             f'<div style="align-self:center">{blocks.chip(i, CATEGORIES[i])}</div></div>')
    else:
        st.info(f"The sensor has no data for {long_date(picked)}.")
    rows = []
    for year in range(first.year, last.year + 1):
        try:
            other = pd.Timestamp(year=year, month=picked.month, day=picked.day)
        except ValueError:       # 29 February
            continue
        if not data.index.min() <= other <= data.index.max():
            continue             # the sensor did not exist yet, or the day has not come
        rows.append((year, float(data.loc[other]) if other in data.index else None))
    st.markdown(f"**{picked.day} {MONTHS[picked.month - 1]} in every year**")
    html(blocks.day_bars(rows, pollutant, picked.year))


VIEWS = {"Calendar": view_calendar, "Trend": view_trend, "Months": view_months,
         "Years": view_years, "Find a day": view_day}


def history_page():
    air = get_air()
    page_title("Every day since " + str(air.index.min().year),
            "Daily medians of one sensor on Gertsena St. Winters are heavy, summers are light.")
    with panel("history"):
        c1, c2 = st.columns([1, 2.6])
        with c1:
            pollutant = choose("Pollutant", ["pm25", "pm10"], "pollutant", "pm25",
                               format_func=LABEL.get)
        with c2:
            view = choose("View", list(VIEWS), "view", "Calendar")
        html(blocks.legend(pollutant))
        data = air[pollutant].dropna()
        if data.empty:
            st.info("No data yet.")
        else:
            VIEWS[view](data, pollutant)

    with st.expander("Table and download"):
        table = air.rename(columns={"pm25": "PM2.5", "pm10": "PM10",
                                    "count_pm25": "Readings PM2.5", "count_pm10": "Readings PM10"})
        st.download_button("Download CSV", table.to_csv().encode("utf-8"),
                           file_name="bishkek_pm_daily.csv", mime="text/csv")
        st.dataframe(table.sort_index(ascending=False))
    footer()


# ---------- Page 3: guide ----------
@st.fragment
def try_part():
    section("Try it", "Move the slider and watch what happens to the mountains.")
    pm25 = st.slider(f"PM2.5, {UNITS}", 0, 300, 20, step=5)
    html(blocks.hero("scene-try", blocks.scene_svg(pm25), "If the daily PM2.5 was", pm25, None,
                     blocks.MEANING[cat_index(pm25, "pm25")]))


def guide_page():
    page_title("What are PM2.5 and PM10?",
               "PM means particulate matter: tiny pieces of dust, soot and smoke in the air. "
               "The number is their size in micrometres, thousandths of a millimetre.")
    with panel("sizes"):
        left, right = st.columns([1.5, 1], gap="large", vertical_alignment="center")
        with left:
            html(blocks.sizes())
        with right:
            st.markdown("**PM10** is everything up to 10 micrometres: road and construction dust, "
                        "pollen, and PM2.5 as well. It gets into the nose, throat and airways.")
            st.markdown("**PM2.5** is the finest part. It comes mostly from burning coal, wood and "
                        "fuel, reaches deep into the lungs, and the smallest particles pass into "
                        "the blood. That makes it the more dangerous of the two.")
    st.caption("The circles are drawn to scale.")

    try_part()

    section("What the colors mean",
            "Six categories of the US Environmental Protection Agency, for daily averages in "
            f"{UNITS}. Other sites often show AQI points instead, so their numbers look different.")
    with panel("table"):
        html(blocks.category_table())

    left, right = st.columns(2)
    with left:
        section("The WHO line")
        st.markdown("The World Health Organization is stricter: a daily average above **15** for "
                    "PM2.5 or **45** for PM10 should happen on no more than 3 or 4 days a year. "
                    "So a day can be yellow here and still be above the WHO line. "
                    f"[WHO fact sheet]({WHO_FACTS_URL})")
        section("Why it matters")
        st.markdown("Breathing dirty air for a long time raises the risk of asthma attacks, lung "
                    "disease, heart attacks and strokes. Children, older people, pregnant women "
                    "and people with asthma or heart disease feel it sooner.")
    with right:
        section("Why winter is worse")
        st.markdown("In the cold months a lot of coal and other fuel is burned for heating. On cold "
                    "days with little wind the smoke stays near the ground instead of rising, and "
                    "builds up for several days.")
        section("What this site cannot tell you")
        st.markdown("All numbers come from **one low-cost sensor** in one place. Other districts can "
                    "be cleaner or dirtier. It is not calibrated and usually reads too high in fog. "
                    "It shows well which days are worse, less well the exact value.")
    st.page_link(TODAY, label="See the air right now", icon=":material/arrow_back:")
    footer()


# ---------- Navigation ----------
TODAY = st.Page(today_page, title="Today", icon=":material/air:", default=True)
HISTORY = st.Page(history_page, title="History", icon=":material/calendar_month:", url_path="history")
GUIDE = st.Page(guide_page, title="What is PM2.5/PM10", icon=":material/help:", url_path="guide")

st.navigation([TODAY, HISTORY, GUIDE], position="top").run()
