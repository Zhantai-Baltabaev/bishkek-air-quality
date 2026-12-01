# Air pollution forecast for Bishkek (PM2.5, PM10)

Forecast of daily PM2.5 and PM10 for Bishkek from public data, and a Telegram bot that sends the forecast for today and tomorrow to subscribers every day.

## Project history

- April to October 2025: final project of a 7-month Data Science course, made in Google Colab. The original notebook is kept in [`history/course_project_2025.ipynb`](history/course_project_2025.ipynb); only the cell with the bot token was removed. Its outputs show runs on 1 and 2 October 2025 (forecast for 1 to 7 October 2025 and a first test message from the Telegram bot).
- November 2026: review of the 2025 version. Three problems were found: the weather was downloaded for Berlin instead of Bishkek, the weather columns were assigned to the wrong variables, and the rolling means included the target day, so the reported R² of 0.94 came from target leakage, not from forecasting skill.
- November and December 2026: rewritten from scratch with an honest time-based evaluation, automatic data download and a working bot. The 2025 version was never on GitHub; this repository starts with the rewrite.

## Data

- Air quality: low-cost citizen sensor on Gertsena St., Bishkek, [sensor.community](https://sensor.community/) sensor #52798 (SDS011). Every raw reading (about 590 per day) is in the daily files of the [sensor.community archive](https://archive.sensor.community/); `src/fetch_pm.py` downloads them and computes daily statistics. Sensor.community data are open data.
- History from 2020-11-26 to 2026-11-23 comes from the daily statistics of the same sensor exported by hand from [aqicn.org](https://aqicn.org/station/@182719/). These exports are not included in the repository because their terms of reuse are not clear to me. A check (`python src/fetch_pm.py --check`) showed that our daily medians from the archive match the aqicn exports: mean difference 0.15 µg/m³ for PM2.5 and 0.47 for PM10 on 2026-10-01..10. In November 2026 the aqicn exports had only 240 to 330 readings per day while the archive had about 590, so the archive is used from 2026-11-23 on.
- Weather: [Open-Meteo](https://open-meteo.com/) historical archive and forecast API for Bishkek (grid point 42.85N 74.53E, 764 m), downloaded by `src/weather.py`.

Each daily PM value is the median of all readings of that UTC day. Days with fewer than 100 readings are treated as unreliable.

Limitations: the sensor is not a reference monitor and is not calibrated. Optical sensors of this kind usually overestimate particulate matter in high humidity. The data describe one street, not the whole city.

## Method

Forecast for day t from what is known before it: PM values up to the newest available day, plus the weather on day t.

Features: the three newest daily PM values, the mean of the newest 7 days, the newest value of the other pollutant, daily weather (temperature, humidity, wind, precipitation, snow, pressure) and its change since the previous day, season, weekend. Ridge regression on log(1 + PM).

Evaluation is strictly by time: for every test winter (1 December to end of February) the models are trained only on earlier days. Metrics:

- MAE: mean absolute error, µg/m³;
- caught: share of real "bad days" (US EPA "Unhealthy for sensitive groups" or worse: PM2.5 > 35.4, PM10 > 154) that the model predicted as bad;
- false alarms: share of the model's bad-day warnings that were not bad.

Known limitation of all numbers below: during evaluation the models use the observed weather of the forecast day. In real use only a weather forecast is available, so real-life accuracy is lower than shown, and the gap grows with the forecast horizon.

## Results

### Model choice on four winters (`src/backtest.py`), forecast for the next day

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

PM2.5 bad days are caught reliably, PM10 bad days are not. The bot therefore warns based on PM2.5 only.

### Attempt to improve the model (`src/improve.py`)

Tested: stagnation and heating features (heating degrees below 18 °C, 3-day mean wind, calm hours, dry days in a row), tuned regularisation, XGBoost with these features, and the average of Ridge and XGBoost. The rule was fixed in advance: decisions on winters 2022/23 to 2024/25 only, a variant must beat the current model in at least 2 of 3 winters.

Mean MAE on these three winters:

| Variant | PM2.5 | PM10 |
|---|---|---|
| Ridge, base features (kept) | 16.2 | 41.3 |
| Ridge + new features | 17.4 | 44.1 |
| Ridge + new features, tuned | 17.3 | 43.7 |
| XGBoost + new features | 18.0 | 43.5 |
| Average of Ridge and XGBoost | 16.8 | 42.1 |

None of the changes helped PM2.5. For PM10 the average of Ridge and XGBoost passed the "2 of 3 winters" rule, but its mean error was worse because of one bad winter, so the simpler base Ridge was kept for both pollutants. On winter 2025/26 the average would have scored 41.0 against 46.2 for Ridge; this was not used for the decision. Winter 2025/26 was held out from this step, but it had been used earlier to compare Ridge and XGBoost, so it is not a fully untouched test set.

### Forecast horizon (`src/horizons.py`)

A separate Ridge model for each horizon h: the forecast for a day h days after the newest PM data. "Today" with data up to yesterday is h = 1, "tomorrow" is h = 2. Mean MAE over the four winters:

| Days ahead | PM2.5: same as h days ago | PM2.5: monthly norm | PM2.5: Ridge | PM10: Ridge |
|---|---|---|---|---|
| 1 | 21.8 | 34.5 | 16.6 | 42.6 |
| 2 | 30.3 | 34.4 | 19.4 | 51.3 |
| 3 | 32.9 | 34.5 | 20.5 | 54.1 |
| 5 | 33.9 | 34.6 | 20.7 | 54.4 |
| 7 | 34.5 | 34.7 | 20.5 | 53.9 |

Ridge is better than both references at every horizon, but this needs care. From about 5 days on, past PM values say almost nothing about the future ("same as h days ago" is no better than the monthly norm), so at long horizons the advantage of Ridge comes from the weather of the forecast day, and the evaluation uses the observed weather. A real 5 to 7 day weather forecast is much less accurate. The bot therefore offers forecasts for today and tomorrow only. A week-ahead forecast will be considered after an evaluation with archived weather forecasts.

## Telegram bot

`bot/bot.py`, built with python-telegram-bot. Buttons: forecast for today, forecast for tomorrow, latest sensor reading, subscribe or unsubscribe, about. Every day at 14:00 Bishkek time it downloads the new sensor data, makes both forecasts and sends them to all subscribers, with a warning when PM2.5 is expected to be "Unhealthy for sensitive groups" or worse. Every message states the typical winter error of that forecast horizon. The bot runs as long as the program is running on a computer.

## Project structure

```
app.py               Streamlit website with historical data
src/load_data.py     loads PM files from data/raw
src/fetch_pm.py      downloads new days from the sensor.community archive
src/weather.py       downloads daily weather for Bishkek from Open-Meteo
src/baseline.py      baselines ("same as yesterday", weekly mean)
src/train.py         features, Ridge and XGBoost
src/backtest.py      evaluation on four winters, bad-day detection
src/improve.py       tested improvements with a fixed selection rule
src/horizons.py      evaluation by forecast horizon (1 to 7 days)
src/forecast.py      final models: train on all data, forecast a given day
bot/                 Telegram bot
history/             the original 2025 course notebook
reports/             result tables written by the scripts
data/raw/            PM and weather files (see Data for what is published)
models/              trained models (created by src/forecast.py, not in Git)
```

## How to run

Requires Python 3.11 or 3.12 and the aqicn.org exports `pm25_aqicn.csv` and `pm10_aqicn.csv` (comment lines included) in `data/raw/` for the history before 2026-11-23.

```
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.txt

python src/fetch_pm.py           # add new days from the sensor.community archive
python src/weather.py            # download weather
python src/backtest.py           # reproduce the four-winter comparison
python src/horizons.py           # evaluation by horizon
python src/forecast.py train     # train the final models on all data
python src/forecast.py today     # forecast for today
python src/forecast.py tomorrow  # forecast for tomorrow
python -m streamlit run app.py   # website

# Telegram bot: put TELEGRAM_BOT_TOKEN=... into .env (see .env.example), then
python bot/bot.py
```

## Plan

- [x] Load and clean data, baselines, time-based evaluation
- [x] Weather features, Ridge and XGBoost, four-winter comparison
- [x] Final models for 1 to 7 days ahead, forecast for today and tomorrow
- [x] Automatic daily data download from the sensor.community archive
- [x] Telegram bot with buttons and a daily broadcast
- [ ] Rebuild the whole history from the sensor.community archive (no hand-made exports, days in Bishkek time)
- [ ] Evaluate with archived weather forecasts instead of observed weather; decide on a week-ahead forecast
- [ ] Run the bot on a server
- [ ] Physical sensor (PM sensor, microcontroller, display, voice alerts)
