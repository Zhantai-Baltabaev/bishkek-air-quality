# Air pollution forecast for Bishkek (PM2.5, PM10)

Next-day forecast of PM2.5 and PM10 for Bishkek from public data. A Telegram bot that sends the forecast to subscribers is in progress.

## Data

- Air quality: low-cost citizen sensor on Gertsena St., Bishkek ([sensor.community](https://sensor.community/) sensor #52798), daily statistics exported from [aqicn.org](https://aqicn.org/station/@182719/). 2020-11-26 to 2026-11-23, 2169 days, 20 calendar days missing.
- Weather: [Open-Meteo](https://open-meteo.com/) historical archive and forecast API for Bishkek (grid point 42.85N 74.53E, 764 m).
- Each daily PM value is the median of all sensor readings that day (about 590 on a full day). Days with fewer than 100 readings are treated as unreliable.

Limitations: the sensor is not a reference monitor and is not calibrated. Optical sensors of this kind usually overestimate particulate matter in high humidity. The data describe one street, not the whole city.

## Method

The task: forecast the daily PM value for day t, using only what is known before day t (PM values up to day t-1) plus the weather on day t.

Features: PM on the previous 1, 2 and 3 days, the mean of the previous 7 days, yesterday's value of the other pollutant, daily weather (temperature, humidity, wind, precipitation, snow, pressure) and its change since yesterday, season, weekend. Models are trained on log(1 + PM).

Evaluation is strictly by time: for every test winter (1 Dec to end of Feb) the models are trained only on earlier days. Metrics:

- MAE: mean absolute error, µg/m³;
- caught: share of real "bad days" (US EPA "Unhealthy for sensitive groups" or worse: PM2.5 > 35.4, PM10 > 154) that the model predicted as bad;
- false alarms: share of the model's bad-day warnings that were not bad.

## Results

### Model comparison on four winters (`src/backtest.py`)

MAE, µg/m³:

| | Model | 2022/23 | 2023/24 | 2024/25 | 2025/26 | Mean |
|---|---|---|---|---|---|---|
| PM2.5 | Same as yesterday | 25.1 | 16.5 | 23.9 | 21.7 | 21.8 |
| PM2.5 | Ridge | 18.3 | 13.5 | 16.8 | 17.8 | 16.6 |
| PM2.5 | XGBoost | 18.7 | 12.7 | 21.5 | 16.9 | 17.5 |
| PM10 | Same as yesterday | 64.8 | 43.9 | 60.9 | 58.5 | 57.0 |
| PM10 | Ridge | 47.9 | 33.9 | 42.2 | 46.2 | 42.6 |
| PM10 | XGBoost | 43.2 | 29.8 | 56.5 | 42.1 | 42.9 |

Ridge beat "same as yesterday" in every winter for both pollutants, with 24% (PM2.5) and 25% (PM10) lower error on average. XGBoost had a similar average but failed badly in winter 2024/25, so Ridge was chosen: it is more stable and easier to explain.

Bad-day detection by Ridge:

| | 2022/23 | 2023/24 | 2024/25 | 2025/26 |
|---|---|---|---|---|
| PM2.5 caught | 97% | 85% | 97% | 88% |
| PM2.5 false alarms | 14% | 46% | 26% | 38% |
| PM10 caught | 70% | 29% | 52% | 53% |

PM2.5 bad days are caught reliably, PM10 bad days are not. The bot will therefore send alerts based on PM2.5 only.

### Attempt to improve the model (`src/improve.py`)

Tested: stagnation and heating features (heating degrees below 18 °C, 3-day mean wind, calm hours, dry days in a row), tuned regularisation, XGBoost with these features, and the average of Ridge and XGBoost. The rule was fixed in advance: decisions on winters 2022/23 to 2024/25 only, a variant must beat the current model in at least 2 of 3 winters.

Mean MAE on these three winters:

| Variant | PM2.5 | PM10 |
|---|---|---|
| Ridge, base features (current) | 16.2 | 41.3 |
| Ridge + new features | 17.4 | 44.1 |
| Ridge + new features, tuned | 17.3 | 43.7 |
| XGBoost + new features | 18.0 | 43.5 |
| Average of Ridge and XGBoost | 16.8 | 42.1 |

None of the changes helped PM2.5. For PM10 the average of Ridge and XGBoost passed the "2 of 3 winters" rule, but its mean error was worse (one bad winter), so the simpler base Ridge was kept for both pollutants. On winter 2025/26 the average would have scored 41.0 against 46.2 for Ridge; this was not used for the decision.

Note: winter 2025/26 was held out from the improvement step, but it was one of the four winters used to compare Ridge and XGBoost earlier, so it is not a fully untouched test set for the final model.

### Known limitation of all numbers above

During evaluation the models use the observed weather of the forecast day. In real use only a weather forecast is available, which has its own errors, so real-life accuracy will be lower than shown.

## Project structure

```
app.py               Streamlit website with historical data
src/load_data.py     loads PM CSV files from data/raw
src/weather.py       downloads daily weather for Bishkek from Open-Meteo
src/baseline.py      baseline forecasts ("same as yesterday", weekly mean)
src/train.py         features, Ridge and XGBoost, evaluation on two periods
src/backtest.py      evaluation on four winters, bad-day detection
src/improve.py       tested improvements with a fixed selection rule
src/forecast.py      final model: train on all data, forecast tomorrow
data/raw/            PM exports (pm25_*.csv, pm10_*.csv) and weather
models/              trained models (created by src/forecast.py, not in Git)
reports/             result tables (created by the scripts)
bot/                 Telegram bot (in progress)
```

## How to run

Requires Python 3.11 or 3.12.

```
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.txt

python src/weather.py          # download weather (internet)
python src/backtest.py         # reproduce the four-winter comparison
python src/forecast.py train   # train the final model on all data
python src/forecast.py         # forecast for tomorrow (internet)
python -m streamlit run app.py # website
```

The PM data are exported by hand from aqicn.org. A forecast is only meaningful one day ahead of the last complete day of PM data; if the data are older, `forecast.py` warns about it.

## Plan

- [x] Load and clean data
- [x] Baselines and time-based evaluation
- [x] Weather features for Bishkek (Open-Meteo)
- [x] Ridge and XGBoost, four-winter comparison, model choice
- [x] Final model and next-day forecast
- [ ] Automatic daily PM data download
- [ ] Telegram bot: subscribe, current air quality, daily forecast
- [ ] Evaluate with archived weather forecasts instead of observed weather
- [ ] Physical sensor (PM sensor, microcontroller, display, voice alerts)
