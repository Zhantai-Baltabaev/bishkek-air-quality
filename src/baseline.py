"""Baseline next-day forecasts and an honest time-based evaluation.

Run from the project root:
    python src/baseline.py

Models:
  1. "Same as yesterday": forecast for day t = value on day t-1
  2. "Weekly mean":       forecast for day t = mean of days t-7 .. t-1

They learn nothing. They set the bar: a real model only makes sense
if its error is clearly lower.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.load_data import load_air  # noqa: E402

# Days with fewer readings are treated as unreliable (a full day has ~590)
MIN_COUNT = 100

# Evaluation periods
PERIODS = {
    "Winter 2025/26 (2025-12-01..2026-02-28)": ("2025-12-01", "2026-02-28"),
    "Last 8 weeks (2026-09-28..2026-11-22)": ("2026-09-28", "2026-11-22"),
}

# US EPA AQI categories (same as on the website), to check if the day's category is right
BINS = {
    "pm25": [-1, 9.0, 35.4, 55.4, 125.4, 225.4, 1e9],
    "pm10": [-1, 54, 154, 254, 354, 424, 1e9],
}

MODELS = ["same as yesterday", "weekly mean"]


def clean_series(air: pd.DataFrame, name: str) -> pd.Series:
    """Series over every calendar day; unreliable and missing days are NaN."""
    s = air[name].where(air[f"count_{name}"] >= MIN_COUNT)
    full = pd.date_range(s.index.min(), s.index.max(), freq="D")
    return s.reindex(full)


def predictions(s: pd.Series) -> pd.DataFrame:
    yesterday = s.shift(1)
    week = s.shift(1).rolling(7, min_periods=5).mean()
    return pd.DataFrame({"actual": s, MODELS[0]: yesterday, MODELS[1]: week})


def score(df: pd.DataFrame, name: str) -> pd.DataFrame:
    rows = {}
    for model in MODELS:
        d = df[["actual", model]].dropna()
        err = d[model] - d["actual"]
        same_cat = (pd.cut(d["actual"], BINS[name], labels=False)
                    == pd.cut(d[model], BINS[name], labels=False))
        rows[model] = {
            "days": len(d),
            "MAE": err.abs().mean(),
            "RMSE": np.sqrt((err ** 2).mean()),
            "category hit": f"{same_cat.mean() * 100:.0f}%",
        }
    return pd.DataFrame(rows).T


def main():
    air = load_air()
    print(f"Data: {air.index.min().date()} .. {air.index.max().date()}, "
          f"days with count < {MIN_COUNT} excluded\n")
    for name, label in [("pm25", "PM2.5"), ("pm10", "PM10")]:
        pred = predictions(clean_series(air, name))
        for period, (a, b) in PERIODS.items():
            print(f"=== {label}, {period}")
            table = score(pred.loc[a:b], name)
            print(table.to_string(float_format=lambda x: f"{x:.1f}"))
            print()
    print("MAE: mean absolute error in ug/m3. RMSE: same, but penalises big misses more.")


if __name__ == "__main__":
    main()
