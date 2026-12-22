# Air pollution forecast for Bishkek (PM2.5, PM10)

Forecast of daily PM2.5 and PM10 for Bishkek from public data, and a Telegram bot that sends the forecast for today and tomorrow to subscribers every day.

Website with the current air, the forecast and the full history: https://bishkek-air-quality.streamlit.app

## Project history

- April to October 2025: final project of a 7-month Data Science course, made in Google Colab. The original notebook is kept in [`history/course_project_2025.ipynb`](history/course_project_2025.ipynb); only the cell with the bot token was removed. Its outputs show runs on 1 and 2 October 2025 (forecast for 1 to 7 October 2025 and a first test message from the Telegram bot).
- November 2026: review of the 2025 version. Three problems were found: the weather was downloaded for Berlin instead of Bishkek, the weather columns were assigned to the wrong variables, and the rolling means included the target day, so the reported R² of 0.94 came from target leakage, not from forecasting skill.
- November and December 2026: rewritten from scratch with an honest time-based evaluation, automatic data download and a working bot. The 2025 version was never on GitHub; this repository starts with the rewrite.

## Data

- Air quality: low-cost citizen sensor on Gertsena St., Bishkek, [sensor.community](https://sensor.community/) sensor #52798 (SDS011). Every raw reading (about 590 per day) is in the daily files of the [sensor.community archive](https://archive.sensor.community/); `src/fetch_pm.py` downloads them and computes daily statistics. Sensor.community data are open data. Period in this repository: 2020-11-26 to 2026-11-30, 2176 days, 20 calendar days missing.
- Until November 2026 the history came from daily statistics of the same sensor exported by hand from [aqicn.org](https://aqicn.org/station/@182719/). A comparison (`python src/fetch_pm.py --check`) showed that the medians computed from the archive match those exports (mean difference 0.15 µg/m³ for PM2.5 and 0.47 for PM10 on 2026-10-01..10), and in November 2026 the exports were missing about half of the readings. All results below are therefore computed only from the archive data that are in this repository.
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

### Model comparison on four winters (`src/backtest.py`), forecast for the next day

MAE, µg/m³:

| | Model | 2022/23 | 2023/24 | 2024/25 | 2025/26 | Mean |
|---|---|---|---|---|---|---|
| PM2.5 | Same as yesterday | 26.2 | 16.5 | 23.1 | 21.7 | 21.9 |
| PM2.5 | Ridge | 19.4 | 13.6 | 16.2 | 17.8 | 16.7 |
| PM2.5 | XGBoost | 19.2 | 12.7 | 21.4 | 15.9 | 17.3 |
| PM10 | Same as yesterday | 67.2 | 44.0 | 58.8 | 58.5 | 57.1 |
| PM10 | Ridge | 51.4 | 34.3 | 41.1 | 46.3 | 43.2 |
| PM10 | XGBoost | 43.4 | 30.2 | 54.7 | 41.8 | 42.5 |

Both models beat "same as yesterday" in every winter. Ridge has 24% lower error than "same as yesterday" on average for both pollutants.

Choice between Ridge and XGBoost, stated openly: before the first comparison the rule was "take XGBoost if it beats Ridge in at least 3 of 4 winters". On the earlier aqicn-based data it won 2 of 4 for PM2.5, so Ridge was chosen. On the archive data it wins 3 of 4 for both pollutants, so by that rule XGBoost would now be chosen. Ridge is kept anyway, for these reasons: the result flipped because of a 0.2 µg/m³ difference in one winter (2022/23, PM2.5), so the comparison is not robust; Ridge has the lower mean error for PM2.5, which the alerts are based on; and XGBoost fails badly in winter 2024/25 (21.4 against 16.2 for PM2.5, 54.7 against 41.1 for PM10), while Ridge has no such failure. The two models are close, and which one is better depends on the winter.

Bad-day detection by Ridge:

| | 2022/23 | 2023/24 | 2024/25 | 2025/26 |
|---|---|---|---|---|
| PM2.5 caught | 92% | 85% | 97% | 86% |
| PM2.5 false alarms | 17% | 44% | 24% | 38% |
| PM10 caught | 68% | 29% | 52% | 53% |

PM2.5 bad days are caught reliably, PM10 bad days are not. The bot therefore warns based on PM2.5 only.

### Attempt to improve the model (`src/improve.py`)

Tested: stagnation and heating features (heating degrees below 18 °C, 3-day mean wind, calm hours, dry days in a row), tuned regularisation, XGBoost with these features, and the average of Ridge and XGBoost. The rule was fixed in advance: decisions on winters 2022/23 to 2024/25 only, a variant must beat the current model in at least 2 of 3 winters.

Mean MAE on these three winters:

| Variant | PM2.5 | PM10 |
|---|---|---|
| Ridge, base features (kept) | 16.4 | 42.2 |
| Ridge + new features | 17.6 | 44.2 |
| Ridge + new features, tuned | 17.6 | 43.9 |
| XGBoost + new features | 17.5 | 43.5 |
| Average of Ridge and XGBoost | 16.7 | 42.3 |

The new features did not help. The average of Ridge and XGBoost passed the "2 of 3 winters" rule for both pollutants, but its mean error on these winters was higher than that of the base Ridge, because of one bad winter (2024/25). The rule did not check the mean, which was a gap in it; the base Ridge was kept, as for the earlier data. On the held-out winter 2025/26 the average would have scored 16.1 against 17.8 (PM2.5) and 40.9 against 46.3 (PM10); this was not used for the decision. Winter 2025/26 had been used earlier to compare Ridge and XGBoost, so it is not a fully untouched test set.

### Forecast horizon (`src/horizons.py`)

A separate Ridge model for each horizon h: the forecast for a day h days after the newest PM data. "Today" with data up to yesterday is h = 1, "tomorrow" is h = 2. Mean MAE over the four winters:

| Days ahead | PM2.5: same as h days ago | PM2.5: monthly norm | PM2.5: Ridge | PM10: Ridge |
|---|---|---|---|---|
| 1 | 21.9 | 34.5 | 16.7 | 43.2 |
| 2 | 30.5 | 34.5 | 19.4 | 51.2 |
| 3 | 33.1 | 34.6 | 20.6 | 54.3 |
| 5 | 34.0 | 34.7 | 20.9 | 54.9 |
| 7 | 34.7 | 34.8 | 20.7 | 54.3 |

Ridge is better than both references at every horizon, but this needs care. From about 5 days on, past PM values say almost nothing about the future ("same as h days ago" is no better than the monthly norm), so at long horizons the advantage of Ridge comes from the weather of the forecast day, and the evaluation uses the observed weather. A real 5 to 7 day weather forecast is much less accurate. The bot therefore offers forecasts for today and tomorrow only. A week-ahead forecast will be considered after an evaluation with archived weather forecasts.

## Telegram bot

[@air_pollution_MY_bot](https://t.me/air_pollution_MY_bot). Buttons: forecast for today, forecast for tomorrow, latest sensor reading, subscribe or unsubscribe, about. Every forecast states the typical winter error of its horizon and carries a warning when PM2.5 is expected to be "Unhealthy for sensitive groups" or worse.

- `bot/index.py` is the public bot, a small Flask program on Vercel (free plan). Telegram calls it for every message. It calculates nothing: it reads the ready forecast from `data/forecast.json` in this repository. Calls are accepted only with a secret word that Telegram sends.
- `bot/storage.py` keeps the subscribers in an Upstash Redis database, because chat ids are personal data and must not be in a public repository.
- `bot/bot.py` is the earlier version for an own computer, built with python-telegram-bot. It calculates the forecasts itself and works only while it is running.

## Automation (GitHub Actions)

The daily message does not depend on a running computer. `.github/workflows/daily.yml` runs `bot/send_daily.py` on GitHub's servers every day at 08:00 UTC (14:00 in Bishkek). One run:

1. downloads yesterday's sensor data from the sensor.community archive;
2. downloads the weather history and the weather forecast from Open-Meteo;
3. retrains the Ridge models on all data;
4. sends the forecast for today and tomorrow to the subscribers, only between 12:00 and 20:00 Bishkek time and at most once a day;
5. commits the new sensor data and the forecast (`data/forecast.json`) to this repository, so the website shows them after Streamlit Cloud redeploys.

GitHub's own schedule started this run 9 to 15 hours late (5 to 9 December 2026), so at night in Bishkek. Therefore an outside scheduler, cron-job.org, starts the workflow through the GitHub API at 14:00, and the GitHub schedule is only a backup. A second workflow, `update_data.yml`, checks the archive for new days several times a day and sends no messages.

The bot token and the address and key of the subscriber database are stored as repository secrets, not in the code. The run can also be started by hand from the Actions tab.

## Project structure

```
app.py               Streamlit website: today, history, guide to PM2.5 and PM10
web/blocks.py        HTML blocks and colors of the website (scene, gauge, calendar)
src/load_data.py     loads PM files from data/raw
src/fetch_pm.py      downloads new days from the sensor.community archive
src/weather.py       downloads daily weather for Bishkek from Open-Meteo
src/baseline.py      baselines ("same as yesterday", weekly mean)
src/train.py         features, Ridge and XGBoost
src/backtest.py      evaluation on four winters, bad-day detection
src/improve.py       tested improvements with a fixed selection rule
src/horizons.py      evaluation by forecast horizon (1 to 7 days)
src/forecast.py      final models: train on all data, forecast a given day
bot/index.py         public Telegram bot on Vercel
bot/storage.py       list of subscribers (Upstash Redis)
bot/setup_webhook.py connects Telegram to the program on Vercel
bot/bot.py           earlier version of the bot for an own computer
bot/send_daily.py    one-off daily message, used by GitHub Actions
.github/workflows/    daily.yml (daily message), update_data.yml (new sensor data)
history/             the original 2025 course notebook
reports/             result tables written by the scripts
data/raw/            daily PM statistics from the archive (weather is downloaded, not stored)
models/              trained models (created by src/forecast.py, not in Git)
```

## How to run

Requires Python 3.11 or 3.12. All data needed are in the repository or downloaded by the scripts.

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

# Telegram bot on an own computer: put TELEGRAM_BOT_TOKEN=... into .env (see .env.example), then
python bot/bot.py

# Daily message:
python bot/send_daily.py --dry-run   # calculate and print only
python bot/send_daily.py             # calculate and send
```

To download the whole history again: `python src/fetch_pm.py --backfill 2020-11-26 2026-11-30` (about 2200 files; can be stopped and resumed).

## Plan

- [x] Load and clean data, baselines, time-based evaluation
- [x] Weather features, Ridge and XGBoost, four-winter comparison
- [x] Final models for 1 to 7 days ahead, forecast for today and tomorrow
- [x] Automatic daily data download from the sensor.community archive
- [x] Telegram bot with buttons and a daily broadcast
- [x] Whole history from the open sensor.community archive, no hand-made exports
- [x] Website with the current air, the forecast, the history and a guide for people new to PM2.5
- [x] Daily message and data update through GitHub Actions, without a running computer
- [ ] Daily values by Bishkek time instead of UTC
- [ ] Evaluate with archived weather forecasts instead of observed weather; decide on a week-ahead forecast
- [x] Bot that is always on (Vercel), buttons and subscriptions without a computer
- [ ] Physical sensor (PM sensor, microcontroller, display, voice alerts)
