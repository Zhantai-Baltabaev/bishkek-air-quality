"""Final models: train on all data, save them, and make forecasts.

Run from the project root:
    python src/forecast.py train       train one Ridge model per pollutant and horizon, save to models/
    python src/forecast.py             forecast for the day after the last PM data
    python src/forecast.py today       forecast for today (UTC)
    python src/forecast.py tomorrow    forecast for tomorrow (UTC)

Model choice: Ridge with the base features (see src/backtest.py and src/improve.py).
For every horizon h (1 to 7 days after the last known PM value) there is a separate
model, trained directly for that horizon (see src/horizons.py). There is no
forecast-on-forecast: "tomorrow" with data up to yesterday uses the 2-day model.

Days are UTC days, like the PM data.
"""
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.baseline import BINS  # noqa: E402
from src.load_data import load_air  # noqa: E402
from src.train import WEATHER_FILE, build_features, build_table, make_models  # noqa: E402
from src.weather import FORECAST_URL, HOURLY, LAT, LON, fetch, to_daily  # noqa: E402

MODEL_DIR = ROOT / "models"
ERRORS_FILE = ROOT / "reports" / "horizon_errors.json"
POLLUTANTS = {"pm25": "PM2.5", "pm10": "PM10"}
HORIZONS = range(1, 8)
CATEGORIES = ["Good", "Moderate", "Unhealthy for sensitive groups",
              "Unhealthy", "Very unhealthy", "Hazardous"]


def utc_today() -> date:
    return datetime.now(timezone.utc).date()


def drop_partial_last_day(air: pd.DataFrame) -> pd.DataFrame:
    """The last day of an export is often incomplete (exported in the middle of the day).
    Drop it if it has less than half the readings of a typical recent day."""
    last = air.index.max()
    for name in POLLUTANTS:
        typical = air[f"count_{name}"].iloc[-8:-1].median()
        if air.loc[last, f"count_{name}"] < typical / 2:
            print(f"Note: {last.date()} looks incomplete "
                  f"({int(air.loc[last, f'count_{name}'])} readings), ignoring it")
            return air.drop(index=last)
    return air


def load_weather_history() -> pd.DataFrame:
    if not WEATHER_FILE.exists():
        sys.exit("No weather file. Run first: python src/weather.py")
    return pd.read_csv(WEATHER_FILE, index_col="date", parse_dates=True)


def model_path(name: str, h: int) -> Path:
    return MODEL_DIR / f"ridge_{name}_h{h}.joblib"


def train() -> None:
    """Train one Ridge model per pollutant and horizon on ALL available days."""
    air, weather = drop_partial_last_day(load_air()), load_weather_history()
    MODEL_DIR.mkdir(exist_ok=True)
    for name, label in POLLUTANTS.items():
        for h in HORIZONS:
            table = build_table(air, weather, name, horizon=h)
            features = [c for c in table.columns if c != "target"]
            model = make_models()["ridge"].fit(table[features], np.log1p(table["target"]))
            joblib.dump({"model": model, "features": features, "train_days": len(table),
                         "last_day": str(table.index.max().date())}, model_path(name, h))
        print(f"{label}: trained horizons 1-{max(HORIZONS)} on data up to "
              f"{table.index.max().date()} -> models/ridge_{name}_h*.joblib")


def category(value: float, name: str) -> str:
    return CATEGORIES[int(pd.cut([value], BINS[name], labels=False)[0])]


def weather_forecast() -> pd.DataFrame:
    """Daily weather: recent observed days plus the coming days from the Open-Meteo forecast."""
    hourly = fetch(FORECAST_URL, {"latitude": LAT, "longitude": LON, "past_days": 14,
                                  "forecast_days": max(HORIZONS) + 1, "hourly": ",".join(HOURLY)})
    return to_daily(hourly.dropna(subset=["temperature_2m"]))


def current_weather() -> pd.DataFrame:
    """Weather history from the file, with the fresh Open-Meteo forecast on top
    for the recent and coming days. Download once and pass to forecast() to reuse."""
    history = load_weather_history()
    fresh = weather_forecast()
    return pd.concat([history[~history.index.isin(fresh.index)], fresh]).sort_index()


def expected_errors(h: int) -> dict:
    """Mean winter MAE of this horizon, measured by src/horizons.py (None if not measured)."""
    if not ERRORS_FILE.exists():
        return {name: None for name in POLLUTANTS}
    errors = json.loads(ERRORS_FILE.read_text())
    return {name: errors.get(name, {}).get(str(h)) for name in POLLUTANTS}


def forecast(target_day: date | None = None, weather: pd.DataFrame | None = None) -> dict:
    """Forecast PM2.5 and PM10 for target_day.

    Default: the day after the last complete day of PM data (horizon 1).
    The horizon is the number of days between the last PM data and target_day,
    and the model trained for exactly that horizon is used.
    weather: pass an already downloaded weather table to avoid downloading it twice.
    """
    air = drop_partial_last_day(load_air())
    last_pm = air[["pm25", "pm10"]].dropna().index.max()
    target = pd.Timestamp(target_day) if target_day else last_pm + pd.Timedelta(days=1)
    h = (target - last_pm).days
    if h < 1:
        raise ValueError(f"{target.date()} is already measured (data up to {last_pm.date()})")
    if h > max(HORIZONS):
        raise ValueError(f"PM data ends {last_pm.date()}, too old for a forecast for {target.date()}. "
                         "Run python src/fetch_pm.py")

    if weather is None:
        weather = current_weather()
    if target not in weather.index:
        raise ValueError(f"No weather forecast for {target.date()} yet")

    result = {}
    for name in POLLUTANTS:
        path = model_path(name, h)
        if not path.exists():
            raise FileNotFoundError("No trained model. Run first: python src/forecast.py train")
        saved = joblib.load(path)
        row = build_features(air, weather, name, horizon=h, until=target).loc[[target], saved["features"]]
        if row.isna().any(axis=None):
            missing = row.columns[row.isna().any()].tolist()
            raise ValueError(f"Cannot forecast {target.date()}: missing {missing}")
        value = float(np.expm1(saved["model"].predict(row))[0])
        result[name] = {"value": round(value, 1), "category": category(value, name)}

    return {"day": str(target.date()), "last_pm_data": str(last_pm.date()),
            "days_ahead": h, "expected_mae": expected_errors(h), **result}


def main():
    arg = sys.argv[1] if len(sys.argv) > 1 else None
    if arg == "train":
        train()
        return
    target = {"today": utc_today(), "tomorrow": utc_today() + timedelta(days=1)}.get(arg)
    if arg and target is None:
        target = date.fromisoformat(arg)
    try:
        f = forecast(target)
    except (ValueError, FileNotFoundError) as e:
        sys.exit(str(e))
    print(f"Forecast for {f['day']} (UTC), {f['days_ahead']} day(s) after the PM data "
          f"(data up to {f['last_pm_data']})")
    for name, label in POLLUTANTS.items():
        err = f["expected_mae"][name]
        err_txt = f"typical winter error about {err:.0f}" if err is not None else "error not measured yet"
        print(f"  {label:<6} {f[name]['value']:>6.1f} ug/m3   {f[name]['category']:<32} ({err_txt})")


if __name__ == "__main__":
    main()
