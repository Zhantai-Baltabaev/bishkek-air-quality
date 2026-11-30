"""Try model improvements without fooling ourselves.

Run from the project root (after python src/weather.py):
    python src/improve.py

Protocol, fixed BEFORE looking at any results:
  1. Development winters: 2022/23, 2023/24, 2024/25. All choices are made on these.
  2. A variant counts as an improvement only if it beats the current model
     ("ridge base") in at least 2 of the 3 development winters.
  3. Among the variants that pass, the one with the lowest mean MAE is chosen.
     If none pass, "ridge base" stays.
  4. Only then is winter 2025/26 (the holdout) used, once, to report the final number.

Variants:
  ridge base       current model: Ridge, alpha=1, base features
  ridge ext        + stagnation and heating features
  ridge ext tuned  same, alpha chosen by time-series cross-validation INSIDE the training data
  xgboost ext      XGBoost with the extended features
  average          mean of "ridge ext tuned" and "xgboost ext"
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import RidgeCV
from sklearn.model_selection import TimeSeriesSplit
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.backtest import WINTERS  # noqa: E402
from src.load_data import load_air  # noqa: E402
from src.train import WEATHER_FILE, build_table, make_models  # noqa: E402

DEV = ["2022/23", "2023/24", "2024/25"]
HOLDOUT = "2025/26"
ALPHAS = [0.1, 0.3, 1, 3, 10, 30, 100]
REPORT_FILE = ROOT / "reports" / "improve.csv"


def fit_predict(table: pd.DataFrame, base_feats: list[str], start: str, end: str):
    """Return actual values, predictions of every variant, and the tuned alpha."""
    train = table[table.index < start]
    test = table.loc[start:end]
    ext_feats = [c for c in table.columns if c != "target"]
    y = np.log1p(train["target"])
    preds = {}

    m = make_models()["ridge"].fit(train[base_feats], y)
    preds["ridge base"] = m.predict(test[base_feats])

    m = make_models()["ridge"].fit(train[ext_feats], y)
    preds["ridge ext"] = m.predict(test[ext_feats])

    tuned = make_pipeline(StandardScaler(),
                          RidgeCV(alphas=ALPHAS, cv=TimeSeriesSplit(n_splits=5)))
    tuned.fit(train[ext_feats], y)
    preds["ridge ext tuned"] = tuned.predict(test[ext_feats])

    m = make_models()["xgboost"].fit(train[ext_feats], y)
    preds["xgboost ext"] = m.predict(test[ext_feats])

    preds["average"] = (preds["ridge ext tuned"] + preds["xgboost ext"]) / 2

    preds = {k: pd.Series(np.expm1(v), index=test.index) for k, v in preds.items()}
    info = {"alpha": float(tuned[-1].alpha_)}
    return test["target"], preds, info


def mae(actual: pd.Series, pred: pd.Series) -> float:
    return float((pred - actual).abs().mean())


def main():
    if not WEATHER_FILE.exists():
        sys.exit("No weather file. Run first: python src/weather.py")
    air = load_air()
    weather = pd.read_csv(WEATHER_FILE, index_col="date", parse_dates=True)

    rows = []
    for pollutant, label in [("pm25", "PM2.5"), ("pm10", "PM10")]:
        base = build_table(air, weather, pollutant)
        table = build_table(air, weather, pollutant, extended=True)
        base_feats = [c for c in base.columns if c != "target"]

        # ---- Development winters: all decisions happen here
        dev = {}
        for winter in DEV:
            actual, preds, info = fit_predict(table, base_feats, *WINTERS[winter])
            dev[winter] = {k: mae(actual, p) for k, p in preds.items()}
            print(f"{label} {winter}: tuned alpha = {info['alpha']}")
        dev = pd.DataFrame(dev)
        dev["mean"] = dev[DEV].mean(axis=1)
        dev["wins vs base"] = (dev[DEV].lt(dev.loc["ridge base", DEV], axis=1)).sum(axis=1)
        print(f"\n=== {label}: MAE on development winters")
        print(dev.to_string(float_format=lambda x: f"{x:.1f}"))

        passed = dev[(dev["wins vs base"] >= 2) & (dev.index != "ridge base")]
        chosen = passed["mean"].idxmin() if len(passed) else "ridge base"
        print(f"Chosen by the rule: {chosen}")

        # ---- Holdout winter: used once, only to report
        actual, preds, _ = fit_predict(table, base_feats, *WINTERS[HOLDOUT])
        hold = {m: mae(actual, preds[m]) for m in ["ridge base", chosen]}
        hold["same as yesterday"] = mae(actual, table.loc[actual.index, "lag1"])
        print(f"\n=== {label}: holdout winter {HOLDOUT} ({len(actual)} days), MAE")
        for m, v in hold.items():
            print(f"  {m:<18} {v:.1f}")
        print()

        for m in dev.index:
            rows.append({"pollutant": label, "variant": m,
                         **{f"dev {w}": dev.loc[m, w] for w in DEV},
                         "dev mean": dev.loc[m, "mean"], "wins vs base": dev.loc[m, "wins vs base"],
                         "chosen": m == chosen,
                         f"holdout {HOLDOUT}": hold.get(m, np.nan)})

    REPORT_FILE.parent.mkdir(exist_ok=True)
    pd.DataFrame(rows).round(2).to_csv(REPORT_FILE, index=False)
    print(f"Saved {REPORT_FILE.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
