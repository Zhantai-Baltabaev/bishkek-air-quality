"""Download daily weather for Bishkek from Open-Meteo and save it to data/raw/weather_bishkek.csv.

Run from the project root (needs internet):
    python src/weather.py

Hourly values are aggregated to days. Days are UTC days, the same as in the
aqicn.org PM exports (their dates end in "Z").

Sources:
  - Historical archive: https://archive-api.open-meteo.com/v1/archive
    (has a delay of a few days, so the most recent days are missing there)
  - Recent days: https://api.open-meteo.com/v1/forecast with past_days
"""
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "raw" / "weather_bishkek.csv"

LAT, LON = 42.87, 74.59  # Bishkek city centre
START = "2020-11-01"
HOURLY = ["temperature_2m", "relative_humidity_2m", "wind_speed_10m",
          "precipitation", "snowfall", "surface_pressure"]

CALM_KMH = 5  # wind below this (km/h) counts as a calm hour

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"


def fetch(url: str, params: dict) -> pd.DataFrame:
    r = requests.get(url, params=params, timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f"{url} returned {r.status_code}: {r.text[:300]}")
    data = r.json()
    print(f"  got {len(data['hourly']['time'])} hours at "
          f"{data['latitude']:.2f}N {data['longitude']:.2f}E, elevation {data['elevation']} m")
    df = pd.DataFrame(data["hourly"])
    df["time"] = pd.to_datetime(df["time"])
    return df


def to_daily(h: pd.DataFrame) -> pd.DataFrame:
    h = h.set_index("time")
    d = pd.DataFrame({
        "temp_mean": h["temperature_2m"].resample("D").mean(),
        "temp_min": h["temperature_2m"].resample("D").min(),
        "temp_max": h["temperature_2m"].resample("D").max(),
        "humidity_mean": h["relative_humidity_2m"].resample("D").mean(),
        "wind_mean": h["wind_speed_10m"].resample("D").mean(),
        "wind_max": h["wind_speed_10m"].resample("D").max(),
        "precip_sum": h["precipitation"].resample("D").sum(min_count=1),
        "snow_sum": h["snowfall"].resample("D").sum(min_count=1),
        "pressure_mean": h["surface_pressure"].resample("D").mean(),
        # Hours with almost no wind: smog builds up when the air does not move
        "calm_hours": (h["wind_speed_10m"] < CALM_KMH).resample("D").sum(),
    })
    # Only keep days with all 24 hours present
    hours = h["temperature_2m"].resample("D").count()
    d = d[hours == 24]
    d.index.name = "date"
    return d


def main():
    end_archive = date.today() - timedelta(days=7)
    print(f"Archive {START} .. {end_archive}")
    archive = fetch(ARCHIVE_URL, {
        "latitude": LAT, "longitude": LON,
        "start_date": START, "end_date": end_archive.isoformat(),
        "hourly": ",".join(HOURLY),
    })
    print("Recent days (forecast API, past_days=14)")
    recent = fetch(FORECAST_URL, {
        "latitude": LAT, "longitude": LON,
        "past_days": 14, "forecast_days": 1,
        "hourly": ",".join(HOURLY),
    })

    # Archive wins where both have data; forecast API only fills the newest days
    hourly = pd.concat([archive, recent[recent["time"] > archive["time"].max()]])
    hourly = hourly.dropna(subset=["temperature_2m"])
    daily = to_daily(hourly)
    daily = daily[daily.index < pd.Timestamp(date.today())]  # today is incomplete

    daily.round(2).to_csv(OUT)
    print(f"\nSaved {len(daily)} days, {daily.index.min().date()} .. "
          f"{daily.index.max().date()} -> {OUT.relative_to(ROOT)}")
    print(daily.tail(3).round(1).to_string())


if __name__ == "__main__":
    main()
