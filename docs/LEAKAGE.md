# How leakage was ruled out

A day-ahead forecast is easy to fake by accident. One input from the wrong side of the deadline and the backtest looks wonderful. The rule here: a forecast for day D may use only what was public by 14:30 Central on D-1.

## What each input is allowed to be

| Input | Public from | Newest allowed for D |
|---|---|---|
| Zone load for a day | 05:50 Central the next morning (assumed 06:00) | D-2 |
| GFS MOS, 12Z run | 16:30 UTC assumed (about four hours after the run) | Morning of D-1 |
| National Blend, 12Z or 13Z run | Two hours after the run assumed | Morning of D-1 |
| ERCOT's forecast | 14:30 itself | Never used, except in the separately reported blend |
| Calendar | Years ahead | Any |

The deadline is 19:30 UTC in summer and 20:30 in winter. A blanket "18Z is out by 14:30" would be true in winter only, and the daily job runs at midday anyway, so no run after 13Z is ever used.

Evidence for the weather times: NOAA's public archive bucket records when each blend file was written. For 15 July 2022 the 12Z text was there at 12:54 UTC and the 13Z at 13:51. Polling the IEM archive every three minutes on 15 and 16 December 2026, the 00Z blend appeared at 01:22 UTC and the 00Z GFS MOS at 04:21 UTC, inside the assumed two hours and four and a half.

## Three defences

**1. Every input carries its publication time.** Features are added to a `FeatureSet` (`src/hourending/guard.py`) together with the instant each day's value became public. If any is later than that day's deadline, it raises. A leaking feature cannot be built, so it cannot be trained on. Training rows are checked the same way: each month's fit ends with the last day whose load was public at that month's first deadline.

**2. A test that does not trust those labels.** `tests/test_leakage.py` runs the whole pipeline (regression, boosting, calibration) for one day. Then it multiplies every load published after the deadline by three, sets every later bulletin to 1 °F, and runs it again. The two forecasts must be identical to the last bit. A companion test corrupts the newest *allowed* load and checks that the forecast does change, so the first test is known to be able to fail.

**3. The live job runs the same code.** `tests/test_live.py` checks that the live path gives the same numbers as the backtest for the same day. The live job cannot see the future, so if the backtest's skill came from leakage the live record would show it.

## Things deliberately not used

- **Measured weather.** Nobody has it the day before. It is used only to measure how wrong the bulletins were.
- **Open-Meteo's historical forecast API.** It stitches together the first hours of each run, which is close to measured weather.
- **This morning's load.** ERCOT's forecasters have it. EIA shows each hour about 90 minutes after it ends, so it could be used at midday. But the archive does not record when a value first appeared, so it cannot be shown to have been on time. [EXPERIMENTS.md](EXPERIMENTS.md) gives its price on validation data.

## The same checks on the real data

The model beat ERCOT on validation, so the test result was treated as a leak until shown otherwise. `hourending audit` repeats the scramble test with the frozen model on the real data, on five chosen days (a summer peak, a freeze, a holiday, a month's first day and a clock change):

<!-- table: scramble -->
| Forecast day | Hours of load replaced | Bulletin rows replaced | Largest change |
| --- | ---: | ---: | ---: |
| 2023-08-10 | 29,041 | 2,716,141 | 0 MW |
| 2024-01-16 | 25,224 | 2,359,345 | 0 MW |
| 2025-11-27 | 8,880 | 833,646 | 0 MW |
| 2022-06-01 | 39,481 | 3,692,077 | 0 MW |
| 2025-03-09 | 15,192 | 1,421,727 | 0 MW |
<!-- end -->

And it measures how wrong the weather bulletins were against what stations later recorded, for the test years. If near-actual weather had slipped in, these errors would be near zero:

<!-- table: weather-error -->
| Bulletin | Mean absolute error | Bias |
| --- | ---: | ---: |
| GFS MOS | 1.32 °F | −0.09 °F |
| National Blend | 1.23 °F | +0.07 °F |
<!-- end -->

## Why the win over ERCOT stands

The model beat ERCOT in every test year (see [RESULTS.md](RESULTS.md)). Beyond the checks above:

- **The gain does not depend on the hour.** A leak through recent load would help most in the first hours of the day. The model's lead is 0.4 to 0.7 points at every hour, and its own error grows from 1.6% overnight to 2.1% in the late afternoon, as weather forecast error grows with lead time.
- **The plain regression wins too.** Ridge regression on calendar and forecast temperature, with no trees, scores 2.08% against ERCOT's 2.31%. Part of ERCOT's gap is a steady over-forecast: its bias is +102 MW over the test period, the model's +38 MW.
- **Older weather costs what it should.** In the "weather 12 hours older" ablation in `results/ablations.json` the error rises gradually instead of jumping, which is what honest forecasts do.
- **The live record will settle it.** The daily job runs the same code and cannot see the future.

What is not shown: that every archived bulletin was public exactly when assumed. The assumed lags are conservative where they were measured, and no run after 13Z is used, so the newest bulletin is at least three hours older than the deadline.
