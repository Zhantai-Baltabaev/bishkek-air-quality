"""HTML building blocks of the website: colors, texts, the mountain scene, gauge, calendar.

Everything here is plain Python that returns a string with HTML. app.py decides what to
show, this file decides how it looks. Nothing here downloads or calculates data.
"""
import base64
import math
import random
from bisect import bisect_left
from calendar import monthrange

UNITS = "µg/m³"
LABEL = {"pm25": "PM2.5", "pm10": "PM10"}

# WHO 2021 air quality guidelines, 24-hour mean
WHO_LIMIT = {"pm25": 15, "pm10": 45}

# US EPA AQI categories. LIMITS are their upper bounds in µg/m³ (24-hour, PM2.5: 2024 revision)
CATEGORIES = ["Good", "Moderate", "Unhealthy for sensitive groups",
              "Unhealthy", "Very unhealthy", "Hazardous"]
LIMITS = {"pm25": [9.0, 35.4, 55.4, 125.4, 225.4], "pm10": [54, 154, 254, 354, 424]}
COLORS = ["#35a853", "#e6bf00", "#f0751a", "#c8194a", "#8a3ab9", "#5c1630"]
TEXT_ON = ["#ffffff", "#2b2b2b", "#2b2b2b", "#ffffff", "#ffffff", "#ffffff"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

VERDICT = ["Clean air. Enjoy it.",
           "Fine for most people.",
           "Take it easy if you are sensitive.",
           "Keep it short outside.",
           "Better to stay in.",
           "Stay indoors."]

MEANING = [
    "Any outdoor activity is fine.",
    "Acceptable for most people. Very sensitive people may want to take it easier outdoors.",
    "People with asthma, heart or lung disease, older adults and children should reduce "
    "long or heavy activity outdoors.",
    "Everyone should reduce long or heavy activity outdoors; sensitive groups should avoid it.",
    "Everyone should avoid long or heavy activity outdoors.",
    "Stay indoors and keep windows closed.",
]

# (level, short answer, detail) for each of the six categories.
# level: 0 = yes, 1 = careful, 2 = no.
# Sport and walks follow the EPA/AirNow activity guide for particle pollution;
# windows and masks are general advice.
_SHORT = (1, "Short", "Take breaks, stay off busy roads")
ADVICE = {
    "adult": {
        "Sport outside": [(0, "Yes", "Good conditions"), (0, "Yes", "Good conditions"),
                          (0, "Yes", "Slow down if you cough"),
                          (1, "Shorten", "Less intense, more breaks"),
                          (2, "Skip", "Move it indoors"), (2, "No", "Dangerous for everyone")],
        "Walk": [(0, "Yes", "As long as you like"), (0, "Yes", "As long as you like"),
                 (0, "Yes", "As long as you like"), _SHORT, _SHORT,
                 (2, "No", "Go out only if you must")],
        "Open windows": [(0, "Yes", "Any time"), (0, "Yes", "Any time"),
                         (1, "Briefly", "A few minutes at a time"),
                         (2, "Keep closed", "Air the room when it clears"),
                         (2, "Keep closed", "Air the room when it clears"),
                         (2, "Keep closed", "Use a HEPA purifier if you have one")],
        "Mask": [(0, "Not needed", ""), (0, "Not needed", ""), (0, "Optional", "FFP2 or N95"),
                 (1, "Helps", "FFP2 or N95, not a cloth mask"),
                 (2, "Wear one", "FFP2 or N95, not a cloth mask"),
                 (2, "Wear one", "FFP2 or N95, if you must go out")],
    },
    "sensitive": {
        "Sport outside": [(0, "Yes", "Good conditions"), (1, "Watch yourself", "Stop if you cough"),
                          (1, "Shorten", "Less intense, more breaks"),
                          (2, "Skip", "Move it indoors"), (2, "No", "Stay inside"),
                          (2, "No", "Stay inside")],
        "Walk": [(0, "Yes", "As long as you like"), (0, "Yes", "As long as you like"),
                 _SHORT, _SHORT, (2, "No", "Wait for better air"), (2, "No", "Stay inside")],
        "Open windows": [(0, "Yes", "Any time"), (0, "Yes", "Any time"),
                         (1, "Briefly", "A few minutes at a time"),
                         (2, "Keep closed", "Air the room when it clears"),
                         (2, "Keep closed", "Use a HEPA purifier if you have one"),
                         (2, "Keep closed", "Use a HEPA purifier if you have one")],
        "Mask": [(0, "Not needed", ""), (0, "Optional", "FFP2 or N95"),
                 (1, "Helps", "FFP2 or N95, not a cloth mask"),
                 (2, "Wear one", "FFP2 or N95, not a cloth mask"),
                 (2, "Wear one", "FFP2 or N95, if you must go out"),
                 (2, "Wear one", "FFP2 or N95, if you must go out")],
    },
}


# ---------- Small helpers ----------
def one_line(html: str) -> str:
    """Markdown can turn indented or empty lines inside HTML into code blocks,
    so every block is squeezed into one line."""
    return " ".join(html.split())


def cat_index(value: float, pollutant: str) -> int:
    """0 = Good ... 5 = Hazardous. A value equal to a limit belongs to the lower category."""
    return bisect_left(LIMITS[pollutant], value)


def range_text(pollutant: str, i: int) -> str:
    limits = LIMITS[pollutant]
    if i == 0:
        return f"0 to {limits[0]:g}"
    if i == len(limits):
        return f"above {limits[-1]:g}"
    return f"{limits[i - 1]:g} to {limits[i]:g}"


def chip(i: int, text: str) -> str:
    return f'<span class="chip c{i}">{text}</span>'


def legend(pollutant: str) -> str:
    items = "".join(f'<span class="lg"><i class="c{i}"></i>{cat} <em>{range_text(pollutant, i)}</em>'
                    "</span>" for i, cat in enumerate(CATEGORIES))
    return one_line(f'<div class="legend">{items}</div>')


# ---------- Mountain scene ----------
def _daylight(day_of_year: int) -> tuple[float, float]:
    """Approximate sunrise and sunset in Bishkek, hours."""
    c = math.cos(2 * math.pi * (day_of_year + 10) / 365)
    return 7.0 + 1.35 * c, 18.9 - 1.8 * c


def _ridge(points, bottom=420):
    line = " ".join(f"L{x},{y}" for x, y in points)
    return f"M0,{bottom} {line} L1200,{bottom} Z"


def scene_svg(pm25: float, hour: float = 12, day_of_year: int = 172) -> str:
    """Bishkek with the Ala-Too range. The haze gets thicker as PM2.5 grows and
    hides the mountains, as it happens in the city in winter."""
    rise, sset = _daylight(day_of_year)
    if hour < rise - 0.7 or hour > sset + 0.7:
        sky, haze, city, night = ("#0e1a33", "#2b3f66"), "#75695f", "#0b1326", True
    elif hour < rise + 0.8 or hour > sset - 0.8:
        sky, haze, city, night = ("#3d5a8c", "#f0a878"), "#b79a84", "#1b2740", False
    else:
        sky, haze, city, night = ("#4c95d9", "#cfe6f7"), "#b9ab98", "#2a3b55", False
    t = min(1.0, max(0.0, pm25) / 150) ** 0.7       # 0 = clear, 1 = mountains are gone
    rnd = random.Random(4)

    far = [(0, 235), (70, 190), (130, 214), (215, 140), (270, 178), (330, 118), (395, 170),
           (450, 132), (520, 186), (600, 104), (655, 150), (715, 84), (790, 152), (850, 110),
           (920, 170), (985, 96), (1050, 158), (1115, 122), (1200, 188)]
    near = [(0, 290), (110, 252), (220, 282), (340, 240), (470, 284), (600, 246), (730, 280),
            (860, 236), (990, 276), (1100, 244), (1200, 270)]
    out = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 420" '
        'preserveAspectRatio="xMaxYMax slice">',
        "<style>@media (prefers-reduced-motion: no-preference){"
        ".d{animation:d 26s linear infinite}.e{animation:d 41s linear infinite}"
        ".s{animation:s 9s ease-in-out infinite}}"
        "@keyframes d{from{transform:translateX(0)}to{transform:translateX(-1200px)}}"
        "@keyframes s{50%{transform:translateX(-14px)}}</style>",
        f'<defs><linearGradient id="k" x1="0" y1="0" x2="0" y2="1"><stop offset="0" '
        f'stop-color="{sky[0]}"/><stop offset="1" stop-color="{sky[1]}"/></linearGradient>'
        '<linearGradient id="m" x1="0" y1="0" x2="0" y2="1">'
        f'<stop offset="0" stop-color="{"#c9d6ea" if night else "#ffffff"}"/>'
        f'<stop offset=".3" stop-color="{"#8fa3c4" if night else "#e4eef8"}"/>'
        f'<stop offset=".62" stop-color="{"#3a4d74" if night else "#7f9cc0"}"/></linearGradient>'
        f'<linearGradient id="h" x1="0" y1="0" x2="0" y2="1"><stop offset="0" '
        f'stop-color="{haze}" stop-opacity=".55"/><stop offset=".45" stop-color="{haze}"/>'
        "</linearGradient></defs>",
        '<rect width="1200" height="420" fill="url(#k)"/>',
    ]
    if night:
        out += [f'<circle cx="{rnd.randint(0, 1200)}" cy="{rnd.randint(8, 130)}" '
                f'r="{rnd.choice([1, 1.4, 2])}" fill="#fff" opacity="{0.8 * (1 - t):.2f}"/>'
                for _ in range(45)]
        out.append(f'<circle cx="1060" cy="62" r="24" fill="#f3ecd2" opacity="{1 - 0.6 * t:.2f}"/>')
    else:
        out.append(f'<circle cx="1060" cy="66" r="32" fill="#ffe9a8" opacity="{1 - 0.5 * t:.2f}"/>')
    out.append(f'<path d="{_ridge(far)}" fill="url(#m)"/>')
    out.append(f'<rect width="1200" height="420" fill="url(#h)" opacity="{0.97 * t:.2f}"/>')
    out.append(f'<path d="{_ridge(near)}" fill="{"#22335a" if night else "#5b7ba3"}"/>')
    out.append(f'<rect width="1200" height="420" fill="url(#h)" opacity="{0.72 * t:.2f}"/>')

    # City: blocks, poplars and the heating plant chimneys
    x = 0
    while x < 1200:
        w, h = rnd.randint(34, 78), rnd.randint(34, 92)
        out.append(f'<rect x="{x}" y="{400 - h}" width="{w}" height="{h + 20}" fill="{city}"/>')
        for wx in range(x + 7, x + w - 8, 12):
            for wy in range(408 - h, 392, 14):
                if rnd.random() < (0.5 if night else 0.18):
                    out.append(f'<rect x="{wx}" y="{wy}" width="5" height="7" '
                               f'fill="{"#ffd98a" if night else "#8fa9c9"}" opacity=".8"/>')
        x += w + rnd.randint(2, 16)
    for px in (120, 470, 486, 838, 1010, 1025):
        out.append(f'<ellipse cx="{px}" cy="362" rx="8" ry="44" '
                   f'fill="{"#10241f" if night else "#2f5d4c"}"/>')
    for cx, top in ((905, 232), (948, 256)):
        out.append(f'<path d="M{cx - 8},410 L{cx - 5},{top} L{cx + 5},{top} L{cx + 8},410 Z" '
                   'fill="#c9c2ba"/>'
                   f'<rect x="{cx - 6}" y="{top + 6}" width="12" height="11" fill="#b9402f"/>'
                   f'<rect x="{cx - 6}" y="{top + 28}" width="12" height="11" fill="#b9402f"/>')
        for n in range(6):
            out.append(f'<ellipse class="s" cx="{cx - 14 - n * 25}" cy="{top - 9 - n * 8}" '
                       f'rx="{13 + n * 6}" ry="{7 + n * 3}" fill="#ded8d2" '
                       f'opacity="{0.55 - n * 0.075:.2f}"/>')
    out.append(f'<rect width="1200" height="420" fill="{haze}" opacity="{0.42 * t:.2f}"/>')

    # Floating particles: more dust in the air, more dots. Drawn twice for an endless drift.
    dots = "".join(f'<circle cx="{(cx := rnd.randint(0, 1200))}" cy="{(cy := rnd.randint(20, 400))}" '
                   f'r="{(r := rnd.choice([1.6, 2.2, 3]))}"/>'
                   f'<circle cx="{cx + 1200}" cy="{cy}" r="{r}"/>'
                   for _ in range(int(min(90, max(0.0, pm25) * 0.6))))
    out.append(f'<g class="d" fill="#fff" opacity=".45">{dots}</g></svg>')
    return "".join(out)


def scene_style(css_class: str, svg: str) -> str:
    """The picture goes into CSS as a background, so its ids cannot clash with the page."""
    data = base64.b64encode(svg.encode()).decode()
    return (f'<style>.{css_class} {{background-image: url("data:image/svg+xml;base64,{data}");}}'
            "</style>")


def hero(css_class: str, svg: str, eyebrow: str, pm25: float, pm10: float | None, note: str,
         about: bool = False) -> str:
    """Banner with the scene, the verdict and the numbers. The worse pollutant decides."""
    worst = cat_index(pm25, "pm25")
    approx = "<span>about</span>" if about else ""
    numbers = f'<div class="num">{approx}<b>{pm25:.0f}</b><span>PM2.5<br>{UNITS}</span></div>'
    if pm10 is not None:
        worst = max(worst, cat_index(pm10, "pm10"))
        numbers += (f'<div class="num small">{approx}<b>{pm10:.0f}</b>'
                    f"<span>PM10<br>{UNITS}</span></div>")
    return scene_style(css_class, svg) + "\n\n" + one_line(f"""
        <div class="hero {css_class}"><div class="hero-in">
          <div class="eyebrow">{eyebrow}</div>
          <div class="verdict">{VERDICT[worst]}</div>
          <div class="nums">{numbers}{chip(worst, CATEGORIES[worst])}</div>
          <div class="hero-note">{note}</div>
        </div></div>""")


# ---------- What can I do ----------
def advice(worst: int, who: str) -> str:
    tiles = ""
    for name, answers in ADVICE[who].items():
        level, word, detail = answers[worst]
        tiles += (f'<div class="tile lv{level}"><div class="t-name">{name}</div>'
                  f'<div class="t-word">{word}</div><div class="t-det">{detail}</div></div>')
    return one_line(f'<div class="tiles">{tiles}</div>')


# ---------- Gauge ----------
def gauge_pos(value: float, pollutant: str) -> float:
    """Place on the scale, 0 to 100. The six categories have equal width."""
    limits = LIMITS[pollutant]
    i = cat_index(value, pollutant)
    low = 0 if i == 0 else limits[i - 1]
    high = limits[i] if i < len(limits) else limits[-1] * 1.6
    share = min(1.0, max(0.0, (value - low) / (high - low)))
    return (i + share) * 100 / len(CATEGORIES)


def gauge(value: float, pollutant: str, error: float | None = None) -> str:
    band = ""
    if error:
        a, b = gauge_pos(max(0, value - error), pollutant), gauge_pos(value + error, pollutant)
        band = f'<div class="g-band" style="left:{a:.1f}%;width:{b - a:.1f}%"></div>'
    segments = "".join(f'<i class="c{i}"></i>' for i in range(len(CATEGORIES)))
    ticks = "".join(f'<span style="left:{(i + 1) * 100 / 6:.2f}%">{v:.0f}</span>'
                    for i, v in enumerate(LIMITS[pollutant]))
    return (f'<div class="gauge">{band}<div class="g-mark" '
            f'style="left:{gauge_pos(value, pollutant):.1f}%"></div>'
            f'<div class="g-bar">{segments}</div><div class="g-ticks">{ticks}</div></div>')


def ticket(label: str, date_text: str, f: dict | None) -> str:
    """One forecast day. f is one item of data/forecast.json."""
    head = f'<div class="tk-top"><b>{label}</b><span>{date_text}</span></div>'
    if f is None:
        return one_line(f'<div class="ticket">{head}<div class="tk-none">No forecast for this day '
                        "yet. A new one is made every day at about 14:00 Bishkek time.</div></div>")
    rows = ""
    for name in ("pm25", "pm10"):
        value = f[name]["value"]
        error = (f.get("expected_mae") or {}).get(name)
        i = cat_index(value, name)
        off = f"usually off by {error:.0f}" if error else "accuracy not measured yet"
        rows += (f'<div class="tk-row"><div class="tk-num"><span>{LABEL[name]}</span>'
                 f"<b>{value:.0f}</b><em>{off}</em></div>"
                 f'<div class="tk-g">{chip(i, CATEGORIES[i])}{gauge(value, name, error)}</div></div>')
    return one_line(f'<div class="ticket">{head}{rows}</div>')


def compare_days(today: dict | None, tomorrow: dict | None) -> str:
    """One sentence: is tomorrow better? Differences smaller than the error are not news."""
    if not today or not tomorrow:
        return ""
    a, b = today["pm25"]["value"], tomorrow["pm25"]["value"]
    error = (tomorrow.get("expected_mae") or {}).get("pm25") or 0
    if abs(b - a) <= error:
        return ("Expect tomorrow to be much like today: the difference is smaller than "
                "the usual error of the forecast.")
    return ("Tomorrow looks cleaner than today." if b < a else
            "Tomorrow looks dirtier than today. If you can choose, go out today.")


def telegram_strip(url: str, name: str, tomorrow: dict | None) -> str:
    if tomorrow:
        i = cat_index(tomorrow["pm25"]["value"], "pm25")
        bubble = (f'Air quality forecast for tomorrow<br>PM2.5: about '
                  f'{tomorrow["pm25"]["value"]:.0f} {UNITS}, {CATEGORIES[i].lower()}<br>'
                  f'PM10: about {tomorrow["pm10"]["value"]:.0f} {UNITS}')
    else:
        bubble = "Air quality forecast for today and tomorrow, Bishkek"
    return one_line(f"""
        <div class="tg"><div class="tg-text"><div class="tg-h">Get this in Telegram at 14:00</div>
        <div>{name} sends the forecast for today and tomorrow every day. Free.</div>
        <a class="tg-btn" href="{url}" target="_blank" rel="noopener">Open the bot</a></div>
        <div class="bubble">{bubble}<em>14:00</em></div></div>""")


# ---------- History ----------
def facts(items: list[tuple[str, str]]) -> str:
    cells = "".join(f'<div class="fact"><b>{value}</b><span>{text}</span></div>'
                    for value, text in items)
    return one_line(f'<div class="facts">{cells}</div>')


def calendar(values: dict, year: int, pollutant: str) -> str:
    """values: {(month, day): value}. One row per month, one column per day."""
    head = "<u></u>" + "".join(f'<u class="n">{d if d == 1 or d % 5 == 0 else ""}</u>' for d in range(1, 32))
    rows = ""
    for m in range(1, 13):
        rows += f"<u>{MONTHS[m - 1]}</u>"
        for d in range(1, 32):
            if d > monthrange(year, m)[1]:
                rows += "<s></s>"
                continue
            v = values.get((m, d))
            side = " r" if d > 20 else ""
            if v is None:
                rows += f'<i class="cell none{side}"><b>{d} {MONTHS[m - 1]}: no data</b></i>'
            else:
                rows += (f'<i class="cell c{cat_index(v, pollutant)}{side}">'
                         f"<b>{d} {MONTHS[m - 1]}: {v:.0f} {UNITS}</b></i>")
    return one_line(f'<div class="cal">{head}{rows}</div>')


def month_table(table: dict, years: list[int], pollutant: str) -> str:
    """table: {(year, month): (mean, number of days)}."""
    head = "<u></u>" + "".join(f"<u>{m}</u>" for m in MONTHS)
    rows = ""
    for y in years:
        rows += f"<u>{y}</u>"
        for m in range(1, 13):
            if (y, m) not in table:
                rows += '<i class="mcell none"></i>'
                continue
            mean, days = table[(y, m)]
            few = " few" if days < 15 else ""
            side = " r" if m > 6 else ""
            rows += (f'<i class="mcell c{cat_index(mean, pollutant)}{few}{side}">{mean:.0f}'
                     f"<b>{MONTHS[m - 1]} {y}: mean {mean:.1f} {UNITS}, {days} days of data</b></i>")
    return one_line(f'<div class="mtab">{head}{rows}</div>')


def year_bars(counts: dict) -> str:
    """counts: {year: [days in each of the six categories]}."""
    rows = ""
    for y, days in counts.items():
        total = sum(days)
        parts, start = "", 0.0
        for i, n in enumerate(days):
            if n:
                share = n * 100 / total
                side = " r" if start > 45 else ""      # the hint opens towards the middle
                start += share
                text = f"{n}" if share >= 5 else ""
                parts += (f'<i class="yb c{i}{side}" style="width:{share:.2f}%">{text}'
                          f"<b>{CATEGORIES[i]}: {n} of {total} days ({share:.0f}%)</b></i>")
        rows += f'<u>{y}</u><div class="ybar">{parts}</div>'
    return one_line(f'<div class="ybars">{rows}</div>')


def day_bars(rows: list[tuple[int, float | None]], pollutant: str, picked_year: int) -> str:
    """The same calendar day in every year."""
    top = max([v for _, v in rows if v is not None], default=1) or 1
    out = ""
    for y, v in rows:
        mark = " class='pick'" if y == picked_year else ""
        if v is None:
            out += f"<u{mark}>{y}</u><div class='dbar'><em>no data</em></div>"
        else:
            out += (f"<u{mark}>{y}</u><div class='dbar'><i class='c{cat_index(v, pollutant)}' "
                    f"style='width:{max(1.0, v * 82 / top):.1f}%'></i><em>{v:.0f}</em></div>")
    return one_line(f'<div class="dbars">{out}</div>')


# ---------- Guide ----------
def sizes() -> str:
    return one_line("""
        <div class="sizes">
          <div><div class="ball hair"></div><b>Human hair</b><span>about 70 micrometres</span></div>
          <div><div class="ball p10"></div><b>PM10</b><span>up to 10 micrometres</span></div>
          <div><div class="ball p25"></div><b>PM2.5</b><span>up to 2.5 micrometres</span></div>
        </div>""")


def category_table() -> str:
    rows = "".join(f'<div class="ct-row"><div>{chip(i, cat)}</div>'
                   f"<div><em>PM2.5</em> {range_text('pm25', i)}</div>"
                   f"<div><em>PM10</em> {range_text('pm10', i)}</div>"
                   f"<div>{MEANING[i]}</div></div>" for i, cat in enumerate(CATEGORIES))
    return one_line(f'<div class="ct">{rows}</div>')


# ---------- Styles ----------
CSS = """<style>
@import url('https://fonts.googleapis.com/css2?family=Onest:wght@400;500;600;700;800&display=swap');
.stApp {background: #eaf0f6; color: #14213a;}
.stApp, .stApp p, .stApp label, .stApp button p, .stApp [data-testid="stMarkdownContainer"]
  {font-family: Onest, "Source Sans Pro", "Segoe UI", sans-serif;}
.block-container {max-width: 1140px; padding-top: 4.2rem; padding-bottom: 2rem;}
header[data-testid="stHeader"] {background: rgba(234,240,246,.92); backdrop-filter: blur(6px);}
.stApp [data-testid="stMarkdown"], .stApp [data-testid="stMarkdownContainer"] {overflow: visible;}
div[class*="st-key-panel"] {background: #fff; border-radius: 18px; padding: 22px 24px 20px;}
""" + "".join(f".c{i} {{background-color:{COLORS[i]}; color:{TEXT_ON[i]};}}\n" for i in range(6)) + """
.chip {display: inline-block; padding: 4px 11px; border-radius: 999px; font-size: .86rem;
  font-weight: 600; line-height: 1.35;}
.title {font-size: 2.6rem; font-weight: 800; letter-spacing: -.03em; line-height: 1.1; margin: 6px 0 8px;}
.sec {font-size: 1.5rem; font-weight: 700; letter-spacing: -.02em; line-height: 1.2; margin: 18px 0 2px;}
.sub {color: #4b5a70; font-size: 1rem; line-height: 1.5; max-width: 68ch;}
.legend {display: flex; flex-wrap: wrap; gap: 6px 16px; font-size: .86rem; color: #33425a;}
.legend .lg {display: inline-flex; align-items: center; gap: 6px;}
.legend i {width: 12px; height: 12px; border-radius: 4px; flex: none;}
.legend em {font-style: normal; color: #5f6d82;}

.hero {position: relative; border-radius: 24px; overflow: hidden; min-height: 400px;
  background-size: cover; background-position: right bottom; display: flex; color: #fff;}
.hero::before {content: ""; position: absolute; inset: 0; background: linear-gradient(90deg,
  rgba(9,18,36,.86) 0%, rgba(9,18,36,.74) 38%, rgba(9,18,36,.08) 72%, rgba(9,18,36,0) 100%);}
.hero-in {position: relative; padding: 38px 40px; max-width: 580px; display: flex;
  flex-direction: column; justify-content: center;}
.eyebrow {font-size: .95rem; color: #d5e1f2; margin-bottom: 10px;}
.verdict {font-size: 2.9rem; font-weight: 800; line-height: 1.06; letter-spacing: -.03em;
  margin-bottom: 24px;}
.nums {display: flex; flex-wrap: wrap; align-items: center; gap: 12px 26px;}
.num {display: flex; align-items: center; gap: 9px;}
.num b {font-size: 3.5rem; font-weight: 700; line-height: 1; letter-spacing: -.04em;}
.num.small b {font-size: 2.2rem;}
.num span {font-size: .84rem; line-height: 1.3; color: #d5e1f2;}
.hero-note {margin-top: 22px; font-size: .9rem; line-height: 1.5; color: #d5e1f2;}

.tiles {display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px;}
.tile {border-radius: 16px; padding: 16px 18px 18px; min-height: 124px;}
.t-name {font-size: .92rem; font-weight: 500;}
.t-word {font-size: 1.55rem; font-weight: 700; letter-spacing: -.02em; line-height: 1.15; margin: 14px 0 4px;}
.t-det {font-size: .88rem; line-height: 1.4;}
.lv0 {background: #d3eedb; color: #0f4a26;}
.lv1 {background: #fbe7b4; color: #573c00;}
.lv2 {background: #f7ccd5; color: #6d0b27;}

.ticket {background: #14213a; color: #fff; border-radius: 18px; padding: 20px 24px 22px;}
.tk-top {display: flex; justify-content: space-between; align-items: baseline;
  border-bottom: 2px dashed #3b4b6b; padding-bottom: 12px; margin-bottom: 4px;}
.tk-top b {font-size: 1.35rem; font-weight: 700;}
.tk-top span {color: #b9c7de;}
.tk-row {display: flex; gap: 20px; align-items: center; padding: 14px 0 4px;}
.tk-num {flex: 0 0 104px; display: flex; flex-direction: column;}
.tk-num span {font-size: .88rem; color: #b9c7de;}
.tk-num b {font-size: 2.5rem; line-height: 1.05; letter-spacing: -.03em;}
.tk-num em {font-style: normal; font-size: .8rem; color: #b9c7de; line-height: 1.3;}
.tk-g {flex: 1; min-width: 0;}
.tk-none {padding: 18px 0 6px; color: #d5e1f2; line-height: 1.5;}
.gauge {position: relative; padding-top: 22px;}
.g-bar {display: flex; gap: 2px;}
.g-bar i {flex: 1; height: 12px;}
.g-bar i:first-child {border-radius: 6px 0 0 6px;} .g-bar i:last-child {border-radius: 0 6px 6px 0;}
.g-mark {position: absolute; top: 16px; width: 6px; height: 24px; margin-left: -3px; border-radius: 3px;
  background: #fff; box-shadow: 0 0 0 2px #14213a; z-index: 2;}
.g-band {position: absolute; top: 12px; height: 5px; border-radius: 3px; background: #b9c7de;}
.g-ticks {position: relative; height: 18px; font-size: .76rem; color: #b9c7de; margin-top: 5px;}
.g-ticks span {position: absolute; transform: translateX(-50%);}

.tg {background: #1f6f78; color: #fff; border-radius: 18px; padding: 26px 30px; display: flex;
  gap: 30px; align-items: center; justify-content: space-between; margin-top: 14px;}
.tg-text {line-height: 1.5;}
.tg-h {font-size: 1.5rem; font-weight: 700; letter-spacing: -.02em; line-height: 1.2; margin-bottom: 6px;}
.stApp a.tg-btn {display: inline-block; margin-top: 16px; background: #fff; color: #124a51;
  font-weight: 600; padding: 10px 20px; border-radius: 10px; text-decoration: none;}
.stApp a.tg-btn:hover {background: #dff1f1;}
.stApp a.tg-btn:focus-visible {outline: 3px solid #ffd98a; outline-offset: 2px;}
.bubble {background: #fff; color: #14213a; border-radius: 16px 16px 16px 4px; padding: 14px 18px;
  font-size: .95rem; line-height: 1.5; max-width: 350px;}
.bubble em {display: block; text-align: right; font-style: normal; font-size: .78rem; color: #5f6d82;}

.facts {display: flex; flex-wrap: wrap; gap: 14px 44px; margin: 4px 0 8px;}
.fact b {display: block; font-size: 2rem; font-weight: 700; letter-spacing: -.03em; line-height: 1.15;}
.fact span {font-size: .9rem; color: #4b5a70;}

.cal {display: grid; grid-template-columns: 36px repeat(31, minmax(0, 1fr)); gap: 3px;}
.mtab {display: grid; grid-template-columns: 44px repeat(12, minmax(0, 1fr)); gap: 4px;}
.cal u.n {text-align: center;}
.cal u, .mtab u, .ybars u, .dbars u {text-decoration: none; font-size: .8rem; color: #4b5a70;
  align-self: center;}
.mtab u {text-align: center;}
.cell, .mcell, .yb {position: relative; font-style: normal;}
.cell {aspect-ratio: 1; border-radius: 5px;}
.mcell {height: 46px; border-radius: 8px; display: flex; align-items: center; justify-content: center;
  font-weight: 600; font-size: .95rem;}
.mcell.few {height: 32px; margin: 7px;}
.none {background: #e6ebf1;}
.cell b, .mcell b, .yb b {display: none; position: absolute; bottom: calc(100% + 6px); left: 0; z-index: 9;
  background: #14213a; color: #fff; font-size: .82rem; font-weight: 500; padding: 6px 10px;
  border-radius: 8px; white-space: nowrap; pointer-events: none;}
.r b {left: auto; right: 0;}
.cell:hover, .mcell:hover {outline: 2px solid #14213a; z-index: 8;}
.cell:hover b, .mcell:hover b, .yb:hover b {display: block;}
.ybars, .dbars {display: grid; grid-template-columns: 44px 1fr; gap: 8px 6px;}
.ybar {display: flex; gap: 2px; height: 34px;}
.yb {display: flex; align-items: center; justify-content: center; font-size: .85rem; font-weight: 600;
  min-width: 3px; border-radius: 4px;}
.dbar {display: flex; align-items: center; gap: 8px; height: 26px;}
.dbar i {height: 18px; border-radius: 0 5px 5px 0;}
.dbar em {font-style: normal; font-size: .9rem;}
.dbars .pick {font-weight: 700; color: #14213a;}

.sizes {display: grid; grid-template-columns: auto 1fr 1fr; grid-template-rows: repeat(3, auto);
  grid-auto-flow: column; justify-items: center; column-gap: 20px; padding: 8px 0; line-height: 1.45;
  text-align: center;}
.sizes > div {display: contents;}
.sizes .ball {align-self: end;}
.sizes span {font-size: .88rem; color: #4b5a70;}
.ball {border-radius: 50%; margin-bottom: 12px;}
.hair {width: 210px; height: 210px; background: #8b6a4f;}
.p10 {width: 30px; height: 30px; background: #2a78d6;}
.p25 {width: 7.5px; height: 7.5px; background: #c8194a;}
.ct-row {display: grid; grid-template-columns: 240px 130px 130px 1fr; gap: 6px 14px; padding: 11px 0;
  border-top: 1px solid #e1e7ee; font-size: .95rem; line-height: 1.45; align-items: center;}
.ct-row:first-child {border-top: 0;}
.ct-row em {font-style: normal; color: #5f6d82; font-size: .84rem; display: block;}

.footer {color: #4b5a70; font-size: .9rem; line-height: 1.6; padding: 18px 0 8px;
  border-top: 1px solid #cfd9e4; margin-top: 30px;}
.stApp .footer a {color: #1f5fb3;}

@media (hover: none) {.cell, .mcell, .yb {cursor: pointer;}}   /* lets a tap show the value */
@media (max-width: 760px) {
  .block-container {padding-left: 1rem; padding-right: 1rem;}
  /* On a phone the text is above the picture, not over it */
  .hero {min-height: 0; border-radius: 18px; background-color: #101c33; background-repeat: no-repeat;
    background-size: auto 230px; background-position: 78% bottom;}
  .hero::before {background: linear-gradient(180deg, #101c33 0, #101c33 calc(100% - 230px),
    rgba(16,28,51,0) calc(100% - 185px));}
  .hero-in {padding: 24px 22px 238px; justify-content: flex-start;}
  .title {font-size: 2rem;}
  .facts {display: grid; grid-template-columns: 1fr 1fr; gap: 14px 18px;}
  .fact b {font-size: 1.5rem;}
  .verdict {font-size: 2.1rem; margin-bottom: 18px;}
  .num b {font-size: 2.8rem;} .num.small b {font-size: 1.9rem;}
  .tiles {grid-template-columns: 1fr 1fr;}
  .tile {min-height: 0; padding: 14px;}
  .t-word {font-size: 1.3rem; margin-top: 8px;}
  .ticket {padding: 16px 16px 18px;}
  .tk-row {gap: 12px;} .tk-num {flex-basis: 84px;} .tk-num b {font-size: 2rem;}
  .tg {flex-direction: column; align-items: flex-start; padding: 22px 20px;}
  div[class*="st-key-panel"] {padding: 16px 14px;}
  .cell b, .mcell b, .yb b {white-space: normal; width: max-content; max-width: 150px;}
  .cal {gap: 1px; grid-template-columns: 27px repeat(31, minmax(0, 1fr));}
  .cal u {font-size: .62rem;} .cell {border-radius: 2px;}
  .mtab {gap: 2px; grid-template-columns: 32px repeat(12, minmax(0, 1fr));}
  .mtab u {font-size: .62rem;} .mcell {height: 34px; font-size: .68rem; border-radius: 5px;}
  .mcell.few {height: 24px; margin: 5px 0;}
  .sizes {column-gap: 8px;} .sizes span {font-size: .78rem;}
  .hair {width: 112px; height: 112px;} .p10 {width: 16px; height: 16px;} .p25 {width: 4px; height: 4px;}
  .ct-row {grid-template-columns: 1fr 1fr;}
  .ct-row > div:first-child, .ct-row > div:last-child {grid-column: 1 / -1;}
}
</style>"""
