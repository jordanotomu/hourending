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

Evidence for the weather times: NOAA's public archive bucket records when each blend file was written. For 15 July 2022 the 12Z text was there at 12:54 UTC and the 13Z at 13:51. @@POLL@@

## Three defences

**1. Every input carries its publication time.** Features are added to a `FeatureSet` (`src/hourending/guard.py`) together with the instant each day's value became public. If any is later than that day's deadline, it raises. A leaking feature cannot be built, so it cannot be trained on. Training rows are checked the same way: each month's fit ends with the last day whose load was public at that month's first deadline.

**2. A test that does not trust those labels.** `tests/test_leakage.py` runs the whole pipeline (regression, boosting, calibration) for one day. Then it multiplies every load published after the deadline by three, sets every later bulletin to 1 °F, and runs it again. The two forecasts must be identical to the last bit. A companion test corrupts the newest *allowed* load and checks that the forecast does change, so the first test is known to be able to fail.

**3. The live job runs the same code.** `tests/test_live.py` checks that the live path gives the same numbers as the backtest for the same day. The live job cannot see the future, so if the backtest's skill came from leakage the live record would show it.

## Things deliberately not used

- **Measured weather.** Nobody has it the day before. It appears once, in an ablation labelled impossible.
- **Open-Meteo's historical forecast API.** It stitches together the first hours of each run, which is close to measured weather.
- **This morning's load.** ERCOT's forecasters have it. EIA shows each hour about 90 minutes after it ends, so it could be used at midday. But the archive does not record when a value first appeared, so it cannot be shown to have been on time. `docs/EXPERIMENTS.md` gives its price on validation data.

@@RESULT@@
