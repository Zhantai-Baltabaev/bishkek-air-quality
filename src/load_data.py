"""Load air quality data (sensor on Gertsena St., Bishkek)."""
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"

# Every pm25_*.csv file is read as PM2.5 and every pm10_*.csv as PM10.
# New data can be added as a separate file, e.g. pm25_2027.csv.
PATTERNS = {
    "pm25": "pm25_*.csv",
    "pm10": "pm10_*.csv",
}


def data_files(raw_dir: Path = RAW_DIR) -> list[Path]:
    files = []
    for pattern in PATTERNS.values():
        files += sorted(raw_dir.glob(pattern))
    return files


def _read_one(name: str, pattern: str, raw_dir: Path) -> pd.DataFrame:
    # Oldest files first, newest last: if dates overlap, the newer file wins
    files = sorted(raw_dir.glob(pattern), key=lambda p: p.stat().st_mtime)
    if not files:
        raise FileNotFoundError(f"No {pattern} files in {raw_dir}")

    # comment="#" skips the comment lines at the top of aqicn.org exports
    frames = [pd.read_csv(f, usecols=["date", "median", "count"], comment="#") for f in files]
    df = pd.concat(frames, ignore_index=True)
    # "2020-11-26T00:00:00.000Z" or "2020-11-26" -> 2020-11-26
    df["date"] = pd.to_datetime(df["date"], utc=True, format="mixed")
    df["date"] = df["date"].dt.tz_localize(None).dt.normalize()
    df = df.drop_duplicates("date", keep="last")
    df = df.rename(columns={"median": name, "count": f"count_{name}"})
    return df.set_index("date")


def load_air(raw_dir: Path = RAW_DIR) -> pd.DataFrame:
    """Return a table indexed by date with columns pm25, pm10, count_pm25, count_pm10.

    pm25 and pm10 are the daily median of all sensor readings (the "median" column).
    count is the number of readings that day.
    Missing days are NOT filled in: if a day is not in the CSV, it is not here either.
    """
    parts = [_read_one(name, pattern, raw_dir) for name, pattern in PATTERNS.items()]
    return parts[0].join(parts[1], how="outer").sort_index()


def missing_days(air: pd.DataFrame) -> pd.DatetimeIndex:
    """Dates between the first and last day that have no data."""
    full = pd.date_range(air.index.min(), air.index.max(), freq="D")
    return full.difference(air.index)


if __name__ == "__main__":
    for f in data_files():
        print("File:", f.name)
    air = load_air()
    print(air.tail())
    print(f"\nDays with data: {len(air)}")
    print(f"Period: {air.index.min().date()} .. {air.index.max().date()}")
    print(f"Missing days: {len(missing_days(air))}")
