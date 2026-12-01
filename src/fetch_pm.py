"""Download new days of PM data for sensor #52798 from the sensor.community archive.

Run from the project root (needs internet):
    python src/fetch_pm.py                  add all missing days up to yesterday
    python src/fetch_pm.py --check 2026-11-10 2026-11-22
                                            compare our daily medians with the
                                            aqicn.org export for these days, save nothing
    python src/fetch_pm.py --backfill 2020-11-26 2026-11-22
                                            download a whole period (resumable: days
                                            already in the file are skipped)

The archive (https://archive.sensor.community/) publishes one CSV per sensor and
day, once a day in the morning. Each file has every raw reading of that day
(about 590), with P2 = PM2.5 and P1 = PM10 in µg/m³. Here they are turned into
daily statistics in the same format as the aqicn.org export, and saved to
data/raw/pm25_sensorcommunity.csv and data/raw/pm10_sensorcommunity.csv.
"""
import gzip
import io
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.load_data import RAW_DIR, load_air  # noqa: E402

SENSOR_ID = 52798
SENSOR_TYPE = "sds011"
# Recent days are in a folder per day; earlier years are moved to a folder per year
# and gzip-compressed
URLS = [
    "https://archive.sensor.community/{d}/{d}_{t}_sensor_{s}.csv",
    "https://archive.sensor.community/{y}/{d}/{d}_{t}_sensor_{s}.csv.gz",
    "https://archive.sensor.community/{y}/{d}/{d}_{t}_sensor_{s}.csv",
]
# sensor.community asks API users to identify themselves
HEADERS = {"User-Agent": "air-quality-kg student project (Bishkek PM forecast)"}
# The archive server is sometimes slow: wait longer and retry a few times with pauses
TIMEOUT = (20, 90)  # seconds to connect, seconds to read


def make_session() -> requests.Session:
    retry = Retry(total=4, connect=4, read=4, backoff_factor=3,
                  status_forcelist=[429, 500, 502, 503, 504], allowed_methods=["GET"])
    session = requests.Session()
    session.headers.update(HEADERS)
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


SESSION = make_session()
OUT = {"pm25": RAW_DIR / "pm25_sensorcommunity.csv", "pm10": RAW_DIR / "pm10_sensorcommunity.csv"}
COLUMN = {"pm25": "P2", "pm10": "P1"}


def download_day(day: date) -> pd.DataFrame | None:
    """Raw readings of one day, or None if the archive has no file for it."""
    d = day.isoformat()
    for url in URLS:
        r = SESSION.get(url.format(d=d, y=day.year, t=SENSOR_TYPE, s=SENSOR_ID),
                        timeout=TIMEOUT)
        if r.status_code == 200:
            content = r.content
            if url.endswith(".gz") and content[:2] == b"\x1f\x8b":
                content = gzip.decompress(content)
            return pd.read_csv(io.BytesIO(content), sep=";")
        if r.status_code != 404:
            raise RuntimeError(f"{d}: archive returned {r.status_code}")
    return None


def daily_stats(raw: pd.DataFrame, day: date, name: str) -> dict:
    v = pd.to_numeric(raw[COLUMN[name]], errors="coerce").dropna()
    return {"date": day.isoformat(), "min": v.min(), "max": v.max(), "median": v.median(),
            "q1": v.quantile(0.25), "q3": v.quantile(0.75), "stdev": v.std(), "count": len(v)}


def fetch_days(days: list[date]) -> dict[str, pd.DataFrame]:
    rows = {"pm25": [], "pm10": []}
    failed = []
    for day in days:
        try:
            raw = download_day(day)
        except requests.RequestException as e:
            print(f"  {day}: download failed after several tries ({type(e).__name__}), skipped")
            failed.append(day)
            continue
        if raw is None or raw.empty:
            print(f"  {day}: no data in the archive")
            continue
        for name in rows:
            rows[name].append(daily_stats(raw, day, name))
        print(f"  {day}: {len(raw)} readings, "
              f"PM2.5 median {rows['pm25'][-1]['median']:.1f}, "
              f"PM10 median {rows['pm10'][-1]['median']:.1f}")
    if failed:
        print(f"\n{len(failed)} day(s) could not be downloaded. The server may be busy: "
              "run the same command again later, already saved days are kept.")
    return {name: pd.DataFrame(r) for name, r in rows.items()}


def update() -> None:
    air = load_air()
    yesterday = date.today() - timedelta(days=1)
    # Start from the last day with a full count: the last day of an export is often partial
    full = air[air["count_pm25"] >= 200]
    start = full.index.max().date() + timedelta(days=1)
    if start > yesterday:
        print(f"Data is already up to date (last full day {start - timedelta(days=1)}).")
        return
    days = [start + timedelta(days=i) for i in range((yesterday - start).days + 1)]
    print(f"Downloading {len(days)} days: {days[0]} .. {days[-1]}")
    save(fetch_days(days))
    print(f"Saved {OUT['pm25'].relative_to(ROOT)} and {OUT['pm10'].relative_to(ROOT)}")


def save(new: dict[str, pd.DataFrame]) -> None:
    for name, df in new.items():
        if df.empty:
            continue
        path = OUT[name]
        if path.exists():
            old = pd.read_csv(path)
            df = pd.concat([old, df]).drop_duplicates("date", keep="last").sort_values("date")
        df.round(3).to_csv(path, index=False)


def backfill(first: str, last: str, chunk: int = 20) -> None:
    """Download a whole period, saving every `chunk` days so an interrupted run can resume."""
    have = set(pd.read_csv(OUT["pm25"])["date"]) if OUT["pm25"].exists() else set()
    days = [d for d in pd.date_range(first, last, freq="D").date if d.isoformat() not in have]
    print(f"{len(days)} days to download ({len(have)} already in the file). "
          "This can take a while; you can stop with Ctrl+C and run the same command again later.")
    for i in range(0, len(days), chunk):
        save(fetch_days(days[i:i + chunk]))
        print(f"--- saved, {min(i + chunk, len(days))} of {len(days)} done")
        time.sleep(1)  # be polite to the archive server


def check(first: str, last: str) -> None:
    """Compare our medians with the aqicn.org export for the same days."""
    days = pd.date_range(first, last, freq="D").date.tolist()
    print(f"Downloading {len(days)} days for comparison")
    ours = fetch_days(days)
    aqicn = {}
    for name in ["pm25", "pm10"]:
        f = RAW_DIR / f"{name}_aqicn.csv"
        a = pd.read_csv(f, comment="#", usecols=["date", "median", "count"])
        a["date"] = pd.to_datetime(a["date"], utc=True).dt.strftime("%Y-%m-%d")
        aqicn[name] = a.set_index("date")
    print()
    if ours["pm25"].empty:
        sys.exit("Nothing was downloaded, so there is nothing to compare.")
    for name, label in [("pm25", "PM2.5"), ("pm10", "PM10")]:
        o = ours[name].set_index("date")[["median", "count"]]
        j = o.join(aqicn[name].add_suffix("_aqicn"), how="inner")
        j["diff"] = j["median"] - j["median_aqicn"]
        print(f"=== {label}: ours vs aqicn.org")
        print(j.round(2).to_string())
        print(f"Mean absolute difference of medians: {j['diff'].abs().mean():.2f} ug/m3\n")


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--check":
        check(sys.argv[2], sys.argv[3])
    elif len(sys.argv) == 4 and sys.argv[1] == "--backfill":
        backfill(sys.argv[2], sys.argv[3])
    else:
        update()


if __name__ == "__main__":
    main()
