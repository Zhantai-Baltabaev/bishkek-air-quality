"""How good is the forecast 1, 2, ... 7 days after the last known PM value?

Run from the project root (after python src/weather.py):
    python src/horizons.py

For every horizon h a separate Ridge model is trained (features: the newest PM
values known h days before the target day, plus weather on the target day).
It is tested on the same four winters as src/backtest.py, each time trained only
on earlier days, and compared with two simple references:
  same as h days ago   the newest known value
  monthly norm         the mean of that calendar month in the training years

Results go to reports/horizons.csv and reports/horizon_errors.json. The bot reads
the second file to tell users how accurate a forecast for that horizon is.

Same limitation as everywhere: the observed weather of the target day is used.
A real 5-day weather forecast is much worse than tomorrow's, so the errors for
long horizons here are optimistic.
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.backtest import WINTERS  # noqa: E402
from src.load_data import load_air  # noqa: E402
from src.train import WEATHER_FILE, build_table, make_models  # noqa: E402

HORIZONS = range(1, 8)
CSV_FILE = ROOT / "reports" / "horizons.csv"
JSON_FILE = ROOT / "reports" / "horizon_errors.json"


def run(table: pd.DataFrame, start: str, end: str) -> dict:
    train = table[table.index < start]
    test = table.loc[start:end]
    features = [c for c in table.columns if c != "target"]
    model = make_models()["ridge"].fit(train[features], np.log1p(train["target"]))
    preds = {
        "same as h days ago": test["lag1"],
        "monthly norm": test.index.month.map(train.groupby(train.index.month)["target"].mean()),
        "ridge": pd.Series(np.expm1(model.predict(test[features])), index=test.index),
    }
    return {m: float((pd.Series(np.asarray(p), index=test.index) - test["target"]).abs().mean())
            for m, p in preds.items()}


def main():
    if not WEATHER_FILE.exists():
        sys.exit("No weather file. Run first: python src/weather.py")
    air = load_air()
    weather = pd.read_csv(WEATHER_FILE, index_col="date", parse_dates=True)

    rows, errors = [], {}
    for pollutant, label in [("pm25", "PM2.5"), ("pm10", "PM10")]:
        summary = {}
        for h in HORIZONS:
            table = build_table(air, weather, pollutant, horizon=h)
            per_winter = {w: run(table, *WINTERS[w]) for w in WINTERS}
            df = pd.DataFrame(per_winter)  # rows: models, columns: winters
            best_ref = df.loc[["same as h days ago", "monthly norm"]].min()
            wins = int((df.loc["ridge"] < best_ref).sum())
            summary[h] = {**df.mean(axis=1).to_dict(), "ridge beats both refs": f"{wins} of {len(WINTERS)}"}
            for m in df.index:
                rows.append({"pollutant": label, "horizon": h, "model": m,
                             **df.loc[m].round(2).to_dict(), "mean": round(df.loc[m].mean(), 2)})
        summary = pd.DataFrame(summary).T
        summary.index.name = "days ahead"
        print(f"=== {label}: mean MAE over 4 winters, by forecast horizon")
        print(summary.to_string(float_format=lambda x: f"{x:.1f}"))
        print()
        errors[pollutant] = {str(h): round(float(summary.loc[h, "ridge"]), 1) for h in HORIZONS}

    CSV_FILE.parent.mkdir(exist_ok=True)
    pd.DataFrame(rows).to_csv(CSV_FILE, index=False)
    JSON_FILE.write_text(json.dumps(errors, indent=2))
    print(f"Saved {CSV_FILE.relative_to(ROOT)} and {JSON_FILE.relative_to(ROOT)}")
    print("Horizon 1 should match the Ridge numbers of src/backtest.py (a consistency check).")


if __name__ == "__main__":
    main()
