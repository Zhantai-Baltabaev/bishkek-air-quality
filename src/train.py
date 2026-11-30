"""Train next-day forecast models and compare them with the baselines.

Run from the project root (after python src/weather.py):
    python src/train.py

For every test period the models are trained ONLY on days before that period.
All models are scored on exactly the same test days.

Models:
  same as yesterday  baseline, no training
  weekly mean        baseline, no training
  ridge              linear regression with regularisation (scikit-learn)
  xgboost            gradient boosting on decision trees

Important limitation: for the forecast day the models use the OBSERVED weather
of that day. In real use the bot will only have a weather FORECAST, which has
its own errors, so real-life accuracy will be somewhat worse than shown here.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBRegressor

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.baseline import BINS, MIN_COUNT, PERIODS  # noqa: E402
from src.load_data import load_air  # noqa: E402

WEATHER_FILE = ROOT / "data" / "raw" / "weather_bishkek.csv"
REPORT_FILE = ROOT / "reports" / "results.csv"

WEATHER_COLS = ["temp_mean", "temp_min", "temp_max", "humidity_mean", "wind_mean",
                "wind_max", "precip_sum", "snow_sum", "pressure_mean"]


def clean(air: pd.DataFrame, name: str, until=None) -> pd.Series:
    """Daily series; unreliable days (few readings) and missing days are NaN.
    until: extend the calendar to this date (used for forecasting future days)."""
    s = air[name].where(air[f"count_{name}"] >= MIN_COUNT)
    end = max(s.index.max(), pd.Timestamp(until)) if until is not None else s.index.max()
    return s.reindex(pd.date_range(s.index.min(), end, freq="D"))


def build_table(air: pd.DataFrame, weather: pd.DataFrame, name: str,
                extended: bool = False, horizon: int = 1) -> pd.DataFrame:
    """Rows usable for training and evaluation: target and all features present."""
    return build_features(air, weather, name, extended, horizon=horizon).dropna()


def build_features(air: pd.DataFrame, weather: pd.DataFrame, name: str,
                   extended: bool = False, until=None, horizon: int = 1) -> pd.DataFrame:
    """One row per day t: target = PM on day t, features = what is known for day t.

    horizon = how many days after the last known PM value day t is. With horizon=1
    the newest PM value is from day t-1 (forecast for "today" with data up to
    yesterday); with horizon=2 it is from day t-2 ("tomorrow"), and so on.
    The feature names stay the same for every horizon: lag1 is always the
    newest known value.

    The same function is used for training and for forecasting, so the features
    are always computed the same way. extended=True adds stagnation and heating
    features (see add_extended)."""
    h = horizon
    other = "pm10" if name == "pm25" else "pm25"
    s, o = clean(air, name, until), clean(air, other, until)
    df = pd.DataFrame(index=s.index)
    df["target"] = s

    # Past pollution only, never day t itself: shift(h) = the newest value known h days before
    df["lag1"] = s.shift(h)
    df["lag2"] = s.shift(h + 1)
    df["lag3"] = s.shift(h + 2)
    df["mean7"] = s.shift(h).rolling(7, min_periods=5).mean()
    df["other_lag1"] = o.shift(h)

    # Weather on day t, plus change since yesterday
    w = weather.reindex(df.index)
    for c in WEATHER_COLS:
        df[c] = w[c]
    df["temp_change"] = w["temp_mean"] - w["temp_mean"].shift(1)
    df["pressure_change"] = w["pressure_mean"] - w["pressure_mean"].shift(1)

    # Calendar: season as a smooth circle, plus day of week
    doy = df.index.dayofyear
    df["season_sin"] = np.sin(2 * np.pi * doy / 365.25)
    df["season_cos"] = np.cos(2 * np.pi * doy / 365.25)
    df["weekend"] = (df.index.dayofweek >= 5).astype(int)
    if extended:
        add_extended(df, w)
    return df


def add_extended(df: pd.DataFrame, w: pd.DataFrame) -> None:
    """Features for stagnant air and coal heating, the main drivers of winter smog."""
    if "calm_hours" not in w.columns:
        sys.exit("Weather file has no calm_hours. Run again: python src/weather.py")
    # How much colder than 18 C: a rough proxy for how much fuel is burned for heating
    df["heating"] = (18 - w["temp_mean"]).clip(lower=0)
    # Stagnation over several days, not just one
    df["wind_mean_3d"] = w["wind_mean"].rolling(3, min_periods=3).mean()
    df["calm_hours"] = w["calm_hours"]
    df["calm_hours_3d"] = w["calm_hours"].rolling(3, min_periods=3).sum()
    # Days since the last day with at least 1 mm of rain or snow (capped at 14)
    wet = (w["precip_sum"].fillna(0) >= 1).astype(int)
    df["dry_days"] = wet.groupby(wet.cumsum()).cumcount().clip(upper=14)


def make_models(alpha: float = 1.0) -> dict:
    return {
        "ridge": make_pipeline(StandardScaler(), Ridge(alpha=alpha)),
        "xgboost": XGBRegressor(n_estimators=400, max_depth=3, learning_rate=0.03,
                                subsample=0.8, colsample_bytree=0.8, random_state=42),
    }


def metrics(actual: pd.Series, pred: pd.Series, name: str) -> dict:
    err = pred - actual
    hit = (pd.cut(actual, BINS[name], labels=False) == pd.cut(pred, BINS[name], labels=False))
    return {"days": len(actual), "MAE": err.abs().mean(),
            "RMSE": float(np.sqrt((err ** 2).mean())), "category hit %": hit.mean() * 100}


def evaluate(table: pd.DataFrame, name: str, start: str, end: str):
    train = table[table.index < start]
    test = table.loc[start:end]
    features = [c for c in table.columns if c != "target"]

    preds = {"same as yesterday": test["lag1"], "weekly mean": test["mean7"]}
    fitted = {}
    for model_name, model in make_models().items():
        # Train on log(1 + PM): pollution is very skewed, the log makes it easier to learn
        model.fit(train[features], np.log1p(train["target"]))
        preds[model_name] = pd.Series(np.expm1(model.predict(test[features])), index=test.index)
        fitted[model_name] = model

    rows = {m: metrics(test["target"], p, name) for m, p in preds.items()}
    scores = pd.DataFrame(rows).T
    scores["days"] = scores["days"].astype(int)
    return scores, len(train), fitted, features


def main():
    if not WEATHER_FILE.exists():
        sys.exit("No weather file. Run first: python src/weather.py")
    air = load_air()
    weather = pd.read_csv(WEATHER_FILE, index_col="date", parse_dates=True)

    results = []
    for name, label in [("pm25", "PM2.5"), ("pm10", "PM10")]:
        table = build_table(air, weather, name)
        for period, (a, b) in PERIODS.items():
            scores, n_train, fitted, features = evaluate(table, name, a, b)
            print(f"=== {label}, {period}, trained on {n_train} earlier days")
            print(scores.to_string(float_format=lambda x: f"{x:.1f}"))
            print()
            for model, r in scores.iterrows():
                results.append({"pollutant": label, "period": period, "model": model, **r})

        # What the linear model learned (winter model), largest effects first
        _, _, fitted, features = evaluate(table, name, *PERIODS[next(iter(PERIODS))])
        coefs = pd.Series(fitted["ridge"][-1].coef_, index=features)
        print(f"Ridge, {label}: strongest features (on standardised inputs, log scale)")
        print(coefs.reindex(coefs.abs().sort_values(ascending=False).index).head(8)
              .to_string(float_format=lambda x: f"{x:+.3f}"))
        print()

    REPORT_FILE.parent.mkdir(exist_ok=True)
    pd.DataFrame(results).round(2).to_csv(REPORT_FILE, index=False)
    print(f"Saved {REPORT_FILE.relative_to(ROOT)}")
    print("Note: baseline numbers can differ slightly from src/baseline.py, because here only "
          "days with complete weather and lag data are scored.")


if __name__ == "__main__":
    main()
