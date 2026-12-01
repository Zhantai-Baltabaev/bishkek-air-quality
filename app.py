"""Website with historical air pollution data for Bishkek.

Run from the project root:
    python -m streamlit run app.py
"""
import altair as alt
import pandas as pd
import streamlit as st

from src.load_data import data_files, load_air, missing_days

# ---------- Settings ----------
LABEL = {"pm25": "PM2.5", "pm10": "PM10"}
UNITS = "µg/m³"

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
ACCENT = "#2a78d6"

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

COLOR_SCALE = alt.Scale(domain=CATEGORIES, range=COLORS)

st.set_page_config(page_title="Bishkek air quality", layout="wide")


def category(values, pollutant):
    return pd.cut(values, bins=BINS[pollutant], labels=CATEGORIES)


def category_color(value, pollutant):
    i = CATEGORIES.index(category(pd.Series([value]), pollutant).iloc[0])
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
        f"""<div style="background:{bg};color:{fg};border-radius:12px;
        padding:16px 18px;height:100%">
        <div style="font-size:14px;opacity:.9">{title}</div>
        <div style="font-size:30px;font-weight:700;line-height:1.2">{value}</div>
        <div style="font-size:14px;opacity:.9">{note}</div></div>""",
        unsafe_allow_html=True,
    )


@st.cache_data
def get_data(files_stamp):
    # files_stamp changes when files in data/raw change,
    # so after adding data it is enough to reload the page (F5)
    return load_air()


stamp = tuple((f.name, f.stat().st_mtime) for f in data_files())
air = get_data(stamp)

# ---------- Header ----------
st.title("Air pollution in Bishkek")
st.markdown(
    f"Low-cost citizen sensor on Gertsena St., [sensor.community](https://sensor.community/) "
    f"sensor #52798, raw readings from the [open archive](https://archive.sensor.community/). "
    f"Each daily value is the median of all readings of that UTC day, in {UNITS}. "
    f"Data from **{air.index.min():%Y-%m-%d}** to **{air.index.max():%Y-%m-%d}**. "
    f"Forecast and code: [GitHub](https://github.com/Zhantai-Baltabaev/bishkek-air-quality)."
)

col_a, col_b = st.columns([1, 3])
with col_a:
    pollutant = st.radio("Pollutant", ["pm25", "pm10"],
                         format_func=lambda k: LABEL[k], horizontal=True)
with col_b:
    first, last = air.index.min().date(), air.index.max().date()
    start, end = st.slider("Period", min_value=first, max_value=last,
                           value=(first, last), format="YYYY-MM-DD")

name = LABEL[pollutant]
limit = WHO_LIMIT[pollutant]
part = air.loc[str(start):str(end), [pollutant]].dropna()
if part.empty:
    st.warning("No data in the selected period.")
    st.stop()

part["Category"] = category(part[pollutant], pollutant)

# ---------- Category scale ----------
bins = BINS[pollutant]
chips = []
for i, cat in enumerate(CATEGORIES):
    lo, hi = bins[i], bins[i + 1]
    rng = f"up to {hi:g}" if i == 0 else (f"above {lo:g}" if hi > 1e8 else f"{lo:g}–{hi:g}")
    chips.append(
        f'<span style="background:{COLORS[i]};color:{TEXT_ON[i]};padding:5px 10px;'
        f'border-radius:8px;margin:0 6px 6px 0;display:inline-block;font-size:14px">'
        f"{cat}: {rng}</span>"
    )
st.markdown("".join(chips), unsafe_allow_html=True)

# ---------- Cards ----------
mean_v = part[pollutant].mean()
max_v = part[pollutant].max()
worst = part[pollutant].idxmax()
over = (part[pollutant] > limit).mean() * 100
gaps = len(missing_days(air.loc[str(start):str(end)]))

c1, c2, c3, c4 = st.columns(4)
with c1:
    bg, fg, cat = category_color(mean_v, pollutant)
    card(f"Mean {name}", f"{mean_v:.1f}", cat, bg, fg)
with c2:
    bg, fg, cat = category_color(max_v, pollutant)
    card("Worst day", f"{max_v:.0f}", f"{worst:%Y-%m-%d}, {cat.lower()}", bg, fg)
with c3:
    card(f"Days above WHO guideline ({limit})", f"{over:.0f}%",
         f"{(part[pollutant] > limit).sum()} of {len(part)}", ACCENT, "#ffffff")
with c4:
    card("Days without data", f"{gaps}", "in the selected period", "#eef4fc", INK)

st.write("")

# ---------- Daily ----------
st.subheader(f"Daily {name}")
st.caption("Each dot is one day, the color shows its category. "
           "Scroll to zoom, double-click to reset.")
daily = part.reset_index().rename(columns={"date": "Date", pollutant: "Value"})

line = alt.Chart(daily).mark_line(color="#9ec5f4", strokeWidth=1).encode(
    x=alt.X("Date:T", title=None), y=alt.Y("Value:Q", title=UNITS))
points = alt.Chart(daily).mark_circle(size=28, opacity=0.9).encode(
    x="Date:T", y="Value:Q",
    color=alt.Color("Category:N", scale=COLOR_SCALE, sort=CATEGORIES, title=None),
    tooltip=[alt.Tooltip("Date:T", format="%d.%m.%Y"),
             alt.Tooltip("Value:Q", format=".1f", title=name),
             "Category:N"],
)
who = pd.DataFrame({"y": [limit], "t": [f"WHO guideline {limit}"]})
who_rule = alt.Chart(who).mark_rule(color=ACCENT, strokeDash=[6, 4], strokeWidth=2).encode(y="y:Q")
who_text = alt.Chart(who).mark_text(align="left", dx=6, dy=-8, color=ACCENT,
                                    fontSize=13, fontWeight="bold").encode(
    x=alt.value(0), y="y:Q", text="t:N")
st.altair_chart(styled((line + points + who_rule + who_text)
                       .properties(height=380).interactive(bind_y=False)))

# ---------- Months by year ----------
st.subheader(f"Monthly mean {name} by year")
st.caption("Cell color is the category of the monthly mean. An empty cell means no data.")
heat = part.groupby([part.index.year.rename("Year"), part.index.month.rename("MonthNum")])[pollutant].mean()
heat = heat.rename("Mean").reset_index()
heat["Month"] = heat["MonthNum"].map(lambda m: MONTHS[m - 1])
heat["Category"] = category(heat["Mean"], pollutant)
heat["TextColor"] = heat["Category"].map(lambda c: TEXT_ON[CATEGORIES.index(c)]).astype(str)
heat["Year"] = heat["Year"].astype(str)

base = alt.Chart(heat).encode(
    x=alt.X("Month:N", sort=MONTHS, title=None, axis=alt.Axis(labelAngle=0, orient="top")),
    y=alt.Y("Year:N", title=None),
)
cells = base.mark_rect(cornerRadius=6, stroke="white", strokeWidth=3).encode(
    color=alt.Color("Category:N", scale=COLOR_SCALE, sort=CATEGORIES, title=None),
    tooltip=["Year", "Month", alt.Tooltip("Mean:Q", format=".1f"), "Category"],
)
labels = base.mark_text(fontSize=14, fontWeight="bold").encode(
    text=alt.Text("Mean:Q", format=".0f"),
    color=alt.Color("TextColor:N", scale=None),
)
st.altair_chart(styled((cells + labels).properties(height=60 * heat["Year"].nunique() + 40)))

# ---------- Share of days by year ----------
st.subheader("How many days per year fell into each category")
st.caption("The first and last years are incomplete and should not be compared directly with the others.")
share = part.groupby([part.index.year.rename("Year"), "Category"], observed=False).size()
share = share.rename("Days").reset_index()
share = share[share["Days"] > 0]
share["Year"] = share["Year"].astype(str)
share["Order"] = share["Category"].map(lambda c: CATEGORIES.index(c)).astype(int)
share["Share"] = share["Days"] / share.groupby("Year")["Days"].transform("sum")

stack = alt.Chart(share).mark_bar(stroke="white", strokeWidth=2, height=26).encode(
    y=alt.Y("Year:N", title=None),
    x=alt.X("Days:Q", stack="normalize", title=None, axis=alt.Axis(format="%")),
    color=alt.Color("Category:N", scale=COLOR_SCALE, sort=CATEGORIES, title=None),
    order=alt.Order("Order:Q"),
    tooltip=["Year", "Category", "Days", alt.Tooltip("Share:Q", format=".0%")],
)
st.altair_chart(styled(stack.properties(height=50 * share["Year"].nunique() + 30)))

# ---------- Table and help ----------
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
