"""Website with historical air pollution data for Bishkek.

Two pages: the data (charts) and a short guide for people who have never
heard of PM2.5 and PM10.

Run from the project root:
    python -m streamlit run app.py
"""
from datetime import timedelta

import requests

import altair as alt
import pandas as pd
import streamlit as st

from src.load_data import data_files, load_air, missing_days

# ---------- Settings ----------
LABEL = {"pm25": "PM2.5", "pm10": "PM10"}
UNITS = "µg/m³"
BOT_URL = "https://t.me/air_pollution_MY_bot"
BOT_NAME = "@air_pollution_MY_bot"
GITHUB_URL = "https://github.com/Zhantai-Baltabaev/bishkek-air-quality"
WHO_FACTS_URL = "https://www.who.int/news-room/fact-sheets/detail/ambient-(outdoor)-air-quality-and-health"
LIVE_URL = "https://data.sensor.community/airrohr/v1/sensor/52798/"
BISHKEK_UTC_OFFSET = pd.Timedelta(hours=6)
MIN_COUNT = 100  # a day with fewer sensor readings is not treated as a full day

# WHO 2021 air quality guidelines, 24-hour mean
WHO_LIMIT = {"pm25": 15, "pm10": 45}

# US EPA AQI categories, breakpoints in µg/m³ (24-hour).
# PM2.5 uses the 2024 revision.
CATEGORIES = ["Good", "Moderate", "Unhealthy for sensitive groups",
              "Unhealthy", "Very unhealthy", "Hazardous"]
BINS = {
    "pm25": [-1, 9.0, 35.4, 55.4, 125.4, 225.4, 1e9],
    "pm10": [-1, 54, 154, 254, 354, 424, 1e9],
}
COLORS = ["#35a853", "#e6bf00", "#f0751a", "#c8194a", "#8a3ab9", "#5c1630"]
# Text color to use on top of each category color
TEXT_ON = ["#ffffff", "#2b2b2b", "#2b2b2b", "#ffffff", "#ffffff", "#ffffff"]
INK = "#2b2b2b"
MUTED = "#5f6b7a"
ACCENT = "#2a78d6"

# What each category means for a person, in plain words.
# The last four are the same as in the Telegram bot (bot/messages.py).
MEANING = [
    "Air is clean. Any outdoor activity is fine.",
    "Acceptable for most people. Very sensitive people may want to take it easier outdoors.",
    "People with asthma, heart or lung disease, older adults and children should reduce "
    "long or heavy activity outdoors.",
    "Everyone should reduce long or heavy activity outdoors; sensitive groups should avoid it.",
    "Everyone should avoid long or heavy activity outdoors.",
    "Stay indoors and keep windows closed.",
]

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

COLOR_SCALE = alt.Scale(domain=CATEGORIES, range=COLORS)

PERIODS = ["Last 30 days", "Last 12 months", "All years", "Custom"]

st.set_page_config(page_title="Bishkek air quality", layout="wide")

st.markdown(
    """<style>
    .block-container {max-width: 1200px; padding-top: 2.5rem;}
    h1, h2, h3 {letter-spacing: -0.01em;}
    .hero {background: linear-gradient(135deg, #eaf2fd 0%, #f7fafe 100%);
           border-radius: 18px; padding: 26px 30px; margin-bottom: 8px;}
    .hero h1 {margin: 0 0 6px 0; padding: 0; font-size: 2.3rem;}
    .hero p {margin: 0; color: #4a5563; font-size: 1.05rem; line-height: 1.5;}
    .footer {color: #6b7480; font-size: 0.9rem; padding: 18px 0 8px 0;
             border-top: 1px solid #e6e9ee; margin-top: 28px;}
    .footer a {color: #2a78d6;}
    </style>""",
    unsafe_allow_html=True,
)


# ---------- Helpers ----------
def category(values, pollutant):
    return pd.cut(values, bins=BINS[pollutant], labels=CATEGORIES)


def category_index(value, pollutant):
    return CATEGORIES.index(category(pd.Series([value]), pollutant).iloc[0])


def category_color(value, pollutant):
    i = category_index(value, pollutant)
    return COLORS[i], TEXT_ON[i], CATEGORIES[i]


def styled(chart):
    """Larger labels and a quiet grid for every chart."""
    return (chart
            .configure_axis(labelFontSize=13, titleFontSize=13, labelColor=INK,
                            titleColor=INK, gridColor="#ececec", domainColor="#cccccc")
            .configure_legend(labelFontSize=13, titleFontSize=13, orient="top",
                              labelLimit=300, symbolSize=150)
            .configure_view(stroke=None))


def card(title, value, note, bg, fg):
    st.markdown(
        f"""<div style="background:{bg};color:{fg};border-radius:14px;
        padding:16px 18px;height:100%">
        <div style="font-size:14px;opacity:.9">{title}</div>
        <div style="font-size:30px;font-weight:700;line-height:1.2">{value}</div>
        <div style="font-size:14px;opacity:.9">{note}</div></div>""",
        unsafe_allow_html=True,
    )


def chip(i, text):
    return (f'<span style="background:{COLORS[i]};color:{TEXT_ON[i]};padding:5px 10px;'
            f'border-radius:8px;margin:0 6px 6px 0;display:inline-block;font-size:14px">'
            f"{text}</span>")


def range_text(pollutant, i):
    lo, hi = BINS[pollutant][i], BINS[pollutant][i + 1]
    if i == 0:
        return f"0–{hi:g}"
    if hi > 1e8:
        return f"above {lo:g}"
    return f"{lo:g}–{hi:g}"


def footer():
    st.markdown(
        f"""<div class="footer">
        Data: sensor #52798 of <a href="https://sensor.community/">sensor.community</a>,
        open archive (DbCL license). Weather for the forecast: Open-Meteo.
        Student project, not an official air quality service.<br>
        Daily forecast in Telegram: <a href="{BOT_URL}">{BOT_NAME}</a> ·
        Code and model results: <a href="{GITHUB_URL}">GitHub</a>
        </div>""",
        unsafe_allow_html=True,
    )


@st.cache_data(ttl=300, show_spinner=False)
def live_values():
    """Latest reading of the sensor (the API keeps the last few minutes), or None.
    Cached for 5 minutes so the sensor API is not asked on every click."""
    try:
        r = requests.get(LIVE_URL, timeout=(5, 15),
                         headers={"User-Agent": "air-quality-kg student project (Bishkek PM)"})
        r.raise_for_status()
        data = r.json()
    except (requests.RequestException, ValueError):
        return None
    if not data:
        return None
    latest = max(data, key=lambda x: x["timestamp"])
    values = {v["value_type"]: float(v["value"]) for v in latest["sensordatavalues"]}
    if "P2" not in values or "P1" not in values:
        return None
    when = pd.Timestamp(latest["timestamp"]) + BISHKEK_UTC_OFFSET
    return {"time": when, "pm25": values["P2"], "pm10": values["P1"]}


@st.cache_data
def get_data(files_stamp):
    # files_stamp changes when files in data/raw change,
    # so after adding data it is enough to reload the page (F5)
    return load_air()


def latest_full_day(air):
    """Last day with enough sensor readings for both pollutants."""
    full = air.dropna(subset=["pm25", "pm10"])
    if "count_pm25" in full.columns:
        enough = full[full["count_pm25"].fillna(0) >= MIN_COUNT]
        if not enough.empty:
            full = enough
    if full.empty:
        return None
    return full.index.max()


# ---------- Page 1: data ----------
def data_page():
    stamp = tuple((f.name, f.stat().st_mtime) for f in data_files())
    air = get_data(stamp)

    # Header
    st.markdown(
        f"""<div class="hero">
        <h1>Air pollution in Bishkek</h1>
        <p>Daily PM2.5 and PM10 from a citizen sensor on Gertsena St., every day since
        {air.index.min():%B %Y}. Colors show how healthy the air was, from green (good)
        to dark red (hazardous).</p></div>""",
        unsafe_allow_html=True,
    )
    b1, _ = st.columns([1.3, 3.1])
    with b1:
        st.link_button("Get the daily forecast in Telegram", BOT_URL, type="primary",
                       use_container_width=True)
    st.caption(f"The bot {BOT_NAME} sends a forecast for today and tomorrow every day "
               "at 14:00 Bishkek time. Free, no registration.")

    # Right now
    live = live_values()
    with st.container(border=True):
        if live is None:
            st.markdown("**Right now:** the sensor has not sent data in the last minutes. "
                        "Try again later.")
        else:
            i25, i10 = category_index(live["pm25"], "pm25"), category_index(live["pm10"], "pm10")
            st.markdown(f"**Right now** (sensor reading at {live['time']:%H:%M}, Bishkek time)")
            n1, n2, n3 = st.columns([1, 1, 2])
            with n1:
                card("PM2.5", f"{live['pm25']:.0f} {UNITS}", CATEGORIES[i25],
                     COLORS[i25], TEXT_ON[i25])
            with n2:
                card("PM10", f"{live['pm10']:.0f} {UNITS}", CATEGORIES[i10],
                     COLORS[i10], TEXT_ON[i10])
            with n3:
                st.markdown(f"**What it means:** {MEANING[max(i25, i10)]}")
                st.caption("One reading over a couple of minutes, it jumps a lot during the day. "
                           "The categories are defined for daily averages, so for a single "
                           "reading they are only a rough guide. Values are in µg/m³, "
                           "not AQI points like on some other sites.")

    # Latest full day
    day = latest_full_day(air)
    if day is not None:
        v25, v10 = air.loc[day, "pm25"], air.loc[day, "pm10"]
        i25, i10 = category_index(v25, "pm25"), category_index(v10, "pm10")
        worst = max(i25, i10)
        with st.container(border=True):
            st.markdown(f"**Latest full day: {day:%d %B %Y}** (daily median; the archive "
                        "publishes each day the next morning, so this is yesterday or older)")
            s1, s2, s3 = st.columns([1, 1, 2])
            with s1:
                card("PM2.5", f"{v25:.0f} {UNITS}", CATEGORIES[i25], COLORS[i25], TEXT_ON[i25])
            with s2:
                card("PM10", f"{v10:.0f} {UNITS}", CATEGORIES[i10], COLORS[i10], TEXT_ON[i10])
            with s3:
                st.markdown(f"**What it means:** {MEANING[worst]}")
                st.caption("The day is rated by the worse of the two pollutants. "
                           "Values are daily medians; a single hour can be much higher or lower.")

    st.write("")

    # Controls
    first, last = air.index.min().date(), air.index.max().date()
    with st.container(border=True):
        c1, c2 = st.columns([1, 2.4])
        with c1:
            pollutant = st.segmented_control(
                "Pollutant", ["pm25", "pm10"], format_func=lambda k: LABEL[k], default="pm25")
        with c2:
            period = st.segmented_control("Period", PERIODS, default="Last 12 months")
        pollutant = pollutant or "pm25"   # None if the user clicks the selected option again
        period = period or "Last 12 months"

        if period == "Last 30 days":
            start, end = last - timedelta(days=29), last
        elif period == "Last 12 months":
            start, end = last - timedelta(days=364), last
        elif period == "All years":
            start, end = first, last
        else:
            start, end = st.slider("Choose dates", min_value=first, max_value=last,
                                   value=(last - timedelta(days=364), last),
                                   format="YYYY-MM-DD")
        start = max(start, first)

    name = LABEL[pollutant]
    limit = WHO_LIMIT[pollutant]
    part = air.loc[str(start):str(end), [pollutant]].dropna()
    if part.empty:
        st.warning("No data in the selected period.")
        footer()
        return

    part["Category"] = category(part[pollutant], pollutant)

    # Category scale
    st.markdown("".join(chip(i, f"{cat}: {range_text(pollutant, i)}")
                        for i, cat in enumerate(CATEGORIES)),
                unsafe_allow_html=True)

    # Cards
    mean_v = part[pollutant].mean()
    max_v = part[pollutant].max()
    worst_day = part[pollutant].idxmax()
    over = (part[pollutant] > limit).mean() * 100
    gaps = len(missing_days(air.loc[str(start):str(end)]))

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        bg, fg, cat = category_color(mean_v, pollutant)
        card(f"Mean {name}", f"{mean_v:.1f}", cat, bg, fg)
    with k2:
        bg, fg, cat = category_color(max_v, pollutant)
        card("Worst day", f"{max_v:.0f}", f"{worst_day:%Y-%m-%d}, {cat.lower()}", bg, fg)
    with k3:
        card(f"Days above WHO guideline ({limit})", f"{over:.0f}%",
             f"{(part[pollutant] > limit).sum()} of {len(part)}", ACCENT, "#ffffff")
    with k4:
        card("Days without data", f"{gaps}", f"{start:%Y-%m-%d} to {end:%Y-%m-%d}",
             "#eef4fc", INK)

    st.write("")

    # Daily
    with st.container(border=True):
        st.subheader(f"Daily {name}")
        st.caption("Each dot is one day, the color shows its category. "
                   "Scroll to zoom, double-click to reset.")
        daily = part.reset_index().rename(columns={"date": "Date", pollutant: "Value"})

        line = alt.Chart(daily).mark_line(color="#9ec5f4", strokeWidth=1).encode(
            x=alt.X("Date:T", title=None), y=alt.Y("Value:Q", title=UNITS))
        points = alt.Chart(daily).mark_circle(size=34, opacity=0.9).encode(
            x="Date:T", y="Value:Q",
            color=alt.Color("Category:N", scale=COLOR_SCALE, sort=CATEGORIES, title=None),
            tooltip=[alt.Tooltip("Date:T", format="%d.%m.%Y"),
                     alt.Tooltip("Value:Q", format=".1f", title=name),
                     "Category:N"],
        )
        who = pd.DataFrame({"y": [limit], "t": [f"WHO guideline {limit}"]})
        who_rule = alt.Chart(who).mark_rule(color=ACCENT, strokeDash=[6, 4],
                                            strokeWidth=2).encode(y="y:Q")
        who_text = alt.Chart(who).mark_text(align="left", dx=6, dy=-8, color=ACCENT,
                                            fontSize=13, fontWeight="bold").encode(
            x=alt.value(0), y="y:Q", text="t:N")
        st.altair_chart(styled((line + points + who_rule + who_text)
                               .properties(height=380).interactive(bind_y=False)),
                        use_container_width=True)

    # Months by year
    with st.container(border=True):
        st.subheader(f"Monthly mean {name} by year")
        st.caption("Winter months are the worst almost every year. "
                   "Cell color is the category of the monthly mean; an empty cell means no data.")
        heat = part.groupby([part.index.year.rename("Year"),
                             part.index.month.rename("MonthNum")])[pollutant].mean()
        heat = heat.rename("Mean").reset_index()
        heat["Month"] = heat["MonthNum"].map(lambda m: MONTHS[m - 1])
        heat["Category"] = category(heat["Mean"], pollutant)
        heat["TextColor"] = heat["Category"].map(
            lambda c: TEXT_ON[CATEGORIES.index(c)]).astype(str)
        heat["Year"] = heat["Year"].astype(str)

        base = alt.Chart(heat).encode(
            x=alt.X("Month:N", sort=MONTHS, title=None, axis=alt.Axis(labelAngle=0, orient="top")),
            y=alt.Y("Year:N", title=None),
        )
        cells = base.mark_rect(cornerRadius=6, stroke="white", strokeWidth=3).encode(
            color=alt.Color("Category:N", scale=COLOR_SCALE, sort=CATEGORIES, legend=None),
            tooltip=["Year", "Month", alt.Tooltip("Mean:Q", format=".1f"), "Category"],
        )
        labels = base.mark_text(fontSize=14, fontWeight="bold").encode(
            text=alt.Text("Mean:Q", format=".0f"),
            color=alt.Color("TextColor:N", scale=None),
        )
        st.altair_chart(styled((cells + labels)
                               .properties(height=max(60 * heat["Year"].nunique(), 140))),
                        use_container_width=True)

    # Share of days by year
    with st.container(border=True):
        st.subheader("How many days per year fell into each category")
        st.caption("Years cut by the selected period, and the first and last years of data, "
                   "are incomplete and should not be compared directly with the others.")
        share = part.groupby([part.index.year.rename("Year"), "Category"], observed=False).size()
        share = share.rename("Days").reset_index()
        share = share[share["Days"] > 0]
        share["Year"] = share["Year"].astype(str)
        share["Order"] = share["Category"].map(lambda c: CATEGORIES.index(c)).astype(int)
        share["Share"] = share["Days"] / share.groupby("Year")["Days"].transform("sum")

        stack = alt.Chart(share).mark_bar(stroke="white", strokeWidth=2, height=26).encode(
            y=alt.Y("Year:N", title=None),
            x=alt.X("Days:Q", stack="normalize", title=None, axis=alt.Axis(format="%")),
            color=alt.Color("Category:N", scale=COLOR_SCALE, sort=CATEGORIES, legend=None),
            order=alt.Order("Order:Q"),
            tooltip=["Year", "Category", "Days", alt.Tooltip("Share:Q", format=".0%")],
        )
        st.altair_chart(styled(stack.properties(height=max(60 * share["Year"].nunique(), 140))),
                        use_container_width=True)

    # Table and help
    with st.expander("Data table"):
        st.dataframe(air.loc[str(start):str(end)])

    with st.expander("How to add new data"):
        st.markdown(
            "Run `python src/fetch_pm.py`: it downloads the missing days from the "
            "sensor.community archive into `data/raw`. Then reload the page (F5). "
            "Any CSV in `data/raw` whose name starts with `pm25_` or `pm10_` and has the columns "
            "`date`, `median`, `count` is also read; if dates overlap, the newer file wins."
        )
        st.write("Loaded files:", ", ".join(f.name for f in data_files()))

    footer()


# ---------- Page 2: guide ----------
def guide_page():
    st.page_link(DATA, label="Back to the data", icon=":material/arrow_back:")

    st.markdown(
        """<div class="hero">
        <h1>What are PM2.5 and PM10?</h1>
        <p>A two-minute guide for people who have never heard of them.
        After reading it you will understand every chart on this site.</p></div>""",
        unsafe_allow_html=True,
    )

    with st.container(border=True):
        st.subheader("1. Tiny dust you breathe in")
        st.markdown(
            "**PM** means *particulate matter*: tiny pieces of dust, soot, smoke and liquid "
            "droplets floating in the air. The number is their size in micrometres "
            "(one micrometre is a thousandth of a millimetre).\n\n"
            "- **PM10**: particles up to 10 micrometres. Road dust, construction dust, pollen. "
            "They get into the nose, throat and airways.\n"
            "- **PM2.5**: particles up to 2.5 micrometres, mostly from burning: coal, wood, "
            "car engines. They reach deep into the lungs, and the smallest ones pass into "
            "the blood. That is why PM2.5 is usually the more dangerous of the two.\n\n"
            "PM2.5 is part of PM10, so PM10 is always the larger number."
        )
        scale = pd.DataFrame({
            "Object": ["Human hair", "PM10 particle", "PM2.5 particle"],
            "Size": [70, 10, 2.5],
        })
        bars = alt.Chart(scale).mark_bar(cornerRadiusEnd=4, height=22, color=ACCENT).encode(
            y=alt.Y("Object:N", sort=None, title=None),
            x=alt.X("Size:Q", title="Diameter, micrometres"),
            tooltip=["Object", "Size"],
        )
        text = bars.mark_text(align="left", dx=6, color=INK, fontSize=13).encode(
            text=alt.Text("Size:Q", format="g"))
        st.altair_chart(styled((bars + text).properties(height=130)), use_container_width=True)
        st.caption("A human hair is about 70 micrometres thick, so a PM2.5 particle is "
                   "roughly 30 times thinner than a hair. You cannot see single particles; "
                   "you see smog only when there are billions of them.")

    with st.container(border=True):
        st.subheader("2. Why it matters")
        st.markdown(
            "Breathing polluted air day after day raises the risk of asthma attacks, "
            "lung disease, heart attacks and strokes. One bad day will not make a healthy "
            "person ill, but children, older people, pregnant women and people with asthma "
            "or heart disease feel it sooner. More in the "
            f"[WHO fact sheet]({WHO_FACTS_URL})."
        )

    with st.container(border=True):
        st.subheader("3. How to read the numbers")
        st.markdown(
            f"Values are in **{UNITS}**: micrograms of particles in one cubic metre of air. "
            "This site uses two yardsticks:\n\n"
            "- The **WHO guideline** (2021): the daily average should stay below "
            "**15** for PM2.5 and **45** for PM10. It is a health target, not a danger line; "
            "it is the dashed blue line on the charts.\n"
            "- The **six colored categories** of the US Environmental Protection Agency. "
            "They tell you what to do on a given day:"
        )
        rows = "".join(
            f"""<tr>
            <td style="padding:8px 10px">{chip(i, cat)}</td>
            <td style="padding:8px 10px;white-space:nowrap">{range_text("pm25", i)}</td>
            <td style="padding:8px 10px;white-space:nowrap">{range_text("pm10", i)}</td>
            <td style="padding:8px 10px">{MEANING[i]}</td></tr>"""
            for i, cat in enumerate(CATEGORIES)
        )
        st.markdown(
            f"""<table style="border-collapse:collapse;width:100%;font-size:15px">
            <tr style="text-align:left;color:{MUTED};border-bottom:1px solid #e6e9ee">
            <th style="padding:8px 10px">Category</th><th style="padding:8px 10px">PM2.5</th>
            <th style="padding:8px 10px">PM10</th><th style="padding:8px 10px">What to do</th></tr>
            {rows}</table>""",
            unsafe_allow_html=True,
        )
        st.caption(f"Daily averages in {UNITS}. PM2.5 limits follow the 2024 EPA revision.")

    with st.container(border=True):
        st.subheader("4. Why Bishkek has bad air in winter")
        st.markdown(
            "On the monthly chart almost every winter is orange or red, and summers are "
            "green or yellow. In the cold season a lot of coal and other fuel is burned for "
            "heating. On cold days with little wind the smoky air stays close to the ground "
            "instead of mixing upwards, so pollution builds up over several days."
        )

    with st.container(border=True):
        st.subheader("5. What you can do on a bad day")
        st.markdown(
            "- Check the forecast in the morning: the Telegram bot "
            f"[{BOT_NAME}]({BOT_URL}) sends it every day at 14:00 Bishkek time.\n"
            "- Move sport and long walks indoors, or to a day with better air.\n"
            "- Keep windows closed while the air is bad; air the room when it improves.\n"
            "- An air purifier with a HEPA filter cleans the air in one room.\n"
            "- Outdoors, a well-fitting FFP2 or N95 respirator filters fine particles; "
            "a cloth or surgical mask does much less."
        )

    with st.container(border=True):
        st.subheader("6. Limits of this data")
        st.markdown(
            "All numbers come from **one low-cost sensor** in one place, not from an official "
            "monitoring station. Air in other districts can be cleaner or dirtier. The sensor "
            "is not calibrated and usually reads too high in fog and very humid weather. "
            "It is good for seeing which days and seasons are worse, less good for exact values."
        )

    st.write("")
    st.page_link(DATA, label="Back to the data", icon=":material/arrow_back:")
    footer()


# ---------- Navigation ----------
DATA = st.Page(data_page, title="Data", icon=":material/bar_chart:",
               url_path="data", default=True)
GUIDE = st.Page(guide_page, title="What is PM2.5?", icon=":material/help:",
                url_path="guide")

st.navigation([DATA, GUIDE], position="top").run()
