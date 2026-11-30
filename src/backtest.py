"""Check the models on several winters, not just one.

Run from the project root (after python src/weather.py):
    python src/backtest.py

For each winter (1 Dec .. end of Feb) the models are trained only on days before
that winter. This shows whether the winner is stable or just lucky on one winter.

Besides MAE it measures what matters for alerts: "bad days" are days at or above
"Unhealthy for sensitive groups" (PM2.5 > 35.4, PM10 > 154 µg/m³, US EPA).
  caught       = share of real bad days that the model predicted as bad
  false alarms = share of the model's bad-day warnings that turned out not bad
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.baseline import BINS  # noqa: E402
from src.load_data import load_air  # noqa: E402
from src.train import WEATHER_FILE, build_table, make_models  # noqa: E402

WINTERS = {
    "2022/23": ("2022-12-01", "2023-02-28"),
    "2023/24": ("2023-12-01", "2024-02-29"),
    "2024/25": ("2024-12-01", "2025-02-28"),
    "2025/26": ("2025-12-01", "2026-02-28"),
}
REPORT_FILE = ROOT / "reports" / "backtest.csv"


def alert_scores(actual: pd.Series, pred: pd.Series, bad: float) -> dict:
    real_bad, pred_bad = actual > bad, pred > bad
    caught = (real_bad & pred_bad).sum() / real_bad.sum() if real_bad.sum() else np.nan
    false = (pred_bad & ~real_bad).sum() / pred_bad.sum() if pred_bad.sum() else np.nan
    return {"bad days": int(real_bad.sum()), "caught %": caught * 100,
            "false alarms %": false * 100}


def run_winter(table: pd.DataFrame, start: str, end: str, bad: float) -> pd.DataFrame:
    train = table[table.index < start]
    test = table.loc[start:end]
    features = [c for c in table.columns if c != "target"]

    preds = {"same as yesterday": test["lag1"], "weekly mean": test["mean7"]}
    for name, model in make_models().items():
        model.fit(train[features], np.log1p(train["target"]))
        preds[name] = pd.Series(np.expm1(model.predict(test[features])), index=test.index)

    rows = {}
    for name, p in preds.items():
        err = p - test["target"]
        rows[name] = {"train days": len(train), "test days": len(test),
                      "MAE": err.abs().mean(), **alert_scores(test["target"], p, bad)}
    return pd.DataFrame(rows).T


def main():
    if not WEATHER_FILE.exists():
        sys.exit("No weather file. Run first: python src/weather.py")
    air = load_air()
    weather = pd.read_csv(WEATHER_FILE, index_col="date", parse_dates=True)

    results = []
    for pollutant, label in [("pm25", "PM2.5"), ("pm10", "PM10")]:
        table = build_table(air, weather, pollutant)
        bad = BINS[pollutant][2]
        mae = {}
        for winter, (a, b) in WINTERS.items():
            scores = run_winter(table, a, b, bad)
            for col in ["train days", "test days", "bad days"]:
                scores[col] = scores[col].astype(int)
            print(f"=== {label}, winter {winter}  (bad day = above {bad})")
            print(scores.to_string(float_format=lambda x: f"{x:.1f}"))
            print()
            mae[winter] = scores["MAE"]
            for model, r in scores.iterrows():
                results.append({"pollutant": label, "winter": winter, "model": model, **r})

        mae = pd.DataFrame(mae)
        print(f"--- {label}: MAE by winter")
        print(mae.to_string(float_format=lambda x: f"{x:.1f}"))
        xgb_wins = int((mae.loc["xgboost"] < mae.loc["ridge"]).sum())
        beat_base = int((mae.loc[["ridge", "xgboost"]].min() < mae.loc["same as yesterday"]).sum())
        print(f"xgboost beats ridge in {xgb_wins} of {len(WINTERS)} winters; "
              f"the best model beats 'same as yesterday' in {beat_base} of {len(WINTERS)}")
        print()

    REPORT_FILE.parent.mkdir(exist_ok=True)
    pd.DataFrame(results).round(2).to_csv(REPORT_FILE, index=False)
    print(f"Saved {REPORT_FILE.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
