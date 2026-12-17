# 4CP alerts

ERCOT charges large customers for transmission according to their demand in four 15-minute intervals: the single highest interval of ERCOT demand in each of June, July, August and September (the four coincident peaks, 4CP). A customer who cuts load in those intervals pays less for a year. So, the afternoon before each summer day, the question is: what is the chance that tomorrow holds this month's peak?

From June to September the daily job answers it at the same 14:30 deadline as the forecast. The answer is in the feed ([FEED.md](FEED.md)) and on the [4CP page](https://jordanotomu.github.io/hourending/4cp/).

## How the chance is made

It simulates the month 4,000 times (`src/hourending/fourcp.py`) and counts how often tomorrow comes out highest.

- **Tomorrow and today.** The model's forecast peak for each, times an error drawn from its own past summer forecasts (June to September days whose load was public by the deadline). Errors are drawn as pairs of consecutive days, so a run of misses stays together.
- **Already behind us.** The month's highest daily peak among days whose load was published by 14:30 on the day before, which means up to two days ago.
- **The rest of the month.** No forecast exists for it. It is filled with real paths: the daily peaks after the same weeks of each earlier year (within six weeks, starting on the same weekday), divided by the level of the 14 days before them and multiplied by the level of the last 14 published days. Hot spells persist, so each path is moved by three quarters of the gap between how far tomorrow's forecast sits above that level and how far the path's own first day did.

The most likely hour is the peak hour of the forecast's median. The reason line compares the forecast peak with the month's highest so far and says how many days are left.

Every input passed the same 14:30 rule as the forecast. A test scrambles all load from the day before onward and every later forecast, and requires the chance not to move; a companion test changes the newest allowed load and requires it to move.

## What counts as the peak

The truth is ERCOT's own list of 4CP intervals, read from the reports listed in [DATA.md](DATA.md). ERCOT finds them in 15-minute settlement data. This project works in hours of operational load, so "tomorrow holds the peak" is forecast from hourly figures and scored against ERCOT's official day. The two can disagree: across the 48 months from June 2015 to September 2026, the highest hour of operational load fell on ERCOT's 4CP day 43 times, and in the same hour as ERCOT's interval 36 times. ERCOT also leaves out the charging of grid batteries in its settlement figure, which operational load includes. These approximations are part of every number below.

## How it was tested

The backtest of the forecast starts in 2019. For the 4CP study the frozen model also forecast the summers of 2015 to 2018, with the same monthly refits and deadline. 2015 only seeds the error history.

- **Settings** were chosen on the summers of 2016 to 2021: 24 trials (persistence 0, 0.5, 0.75 or 1; level over 7 or 14 days; analogue weeks within 2, 4 or 6), lowest Brier score wins. The first version had no persistence term and was worse than climatology on these summers (Brier 0.040 to 0.046 against 0.032), because it treated the rest of a month as unaware of a heat wave already under way. Adding the term fixed most of that. All trials are in `results/4cp_validation.json`; the choice is frozen in `config/4cp.json` (fingerprint `51d871167151`).
- **Test.** The summers of 2022 to 2026 were then scored once, logged in `results/test_log.jsonl`. They were scored a second time with the same settings only to store each day's chance for the site; the numbers did not change, and that run is logged too.
- **Climatology** gives every day of a month the same chance, one in its number of days.
- **ERCOT baseline**: alert when ERCOT's own 14:30 forecast peak for tomorrow is higher than both the month's highest published peak and ERCOT's forecast for today. The same rule with this model's forecast is shown too.

## Results, summers 2022 to 2026

20 coincident peaks in 610 days.

| Alert when | Days alerted per summer | Peaks caught per summer, of 4 | All five summers |
| --- | ---: | ---: | ---: |
| **Chance of 10% or more** | **23.8** | **3.0** | **15 of 20** |
| Chance of 20% or more | 8.4 | 1.2 | 6 of 20 |
| Chance of 30% or more | 2.2 | 0.4 | 2 of 20 |
| ERCOT's forecast tops the month so far | 37.6 | 3.0 | 15 of 20 |
| This model's forecast tops the month so far | 30.0 | 2.2 | 11 of 20 |

At 10%, the chance caught as many peaks as ERCOT's rule with 14 fewer alert days a summer. By summer it caught 2, 4, 3, 3 and 3; ERCOT's rule caught 4, 4, 1, 3 and 3.

| Brier score (lower is better) | 2016 to 2021 | 2022 to 2026 |
| --- | ---: | ---: |
| **The chance** | **0.0279** | **0.0305** |
| Climatology | 0.0317 | 0.0317 |
| Skill against climatology | 11.9% | 3.9% |
| ERCOT's rule, as 0 or 1 | 0.2158 | 0.2918 |

| Chance given, test summers | Days | Average chance | Were the 4CP |
| --- | ---: | ---: | ---: |
| 0% to 2% | 270 | 0.4% | 0 |
| 2% to 5% | 101 | 3.3% | 0 |
| 5% to 10% | 120 | 7.2% | 5 (4.2%) |
| 10% to 20% | 77 | 13.8% | 9 (11.7%) |
| 20% to 30% | 31 | 24.3% | 4 (12.9%) |
| 30% to 50% | 9 | 36.0% | 1 (11.1%) |
| 50% to 100% | 2 | 65.5% | 1 (50.0%) |

| Peak hour on the 20 4CP days | Right hour | Within an hour |
| --- | ---: | ---: |
| This model's forecast | 30% | 95% |
| ERCOT's forecast | 75% | 95% |
| Hourly operational load, after the fact | 75% | 100% |

## What this does not show

- **The skill is thin.** 3.9% better than climatology on the test summers, against 11.9% on the summers the settings were chosen on. Twenty peaks is a small sample, and the difference may be noise or may be the settings fitting 2016 to 2021.
- **Above 20% it is overconfident.** The 42 test days given 20% or more averaged 29% and were the peak 6 times (14%). Below 20% it is close, a little high. Read the chance as a ranking of days more than as a literal probability.
- **The peak hour is weak.** On 10 of the 14 days it missed, the model's median peaked an hour later than ERCOT's interval. ERCOT's forecast put the peak in the right hour three times in four.
- **2024 was the hard summer.** Days at 20% or more: 18, none of them a 4CP. The June peak fell on 30 June and July's on 1 July, back to back.
- **No live season yet.** The live record began in December 2026, so the first live outlook will be for 1 June 2027.

