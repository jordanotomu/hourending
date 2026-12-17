# Data feed

The daily job publishes plain files next to the site. They are rebuilt from `live/` on every run, so a rerun gives the same bytes. The URLs will not move. Fields may be added, and anything that would break a reader gets a new `schema` number.

Base: `https://jordanotomu.github.io/hourending/data/`

| File | What |
|---|---|
| [`latest.json`](https://jordanotomu.github.io/hourending/data/latest.json) | The newest forecast: the next day in Texas, hour by hour |
| `forecasts/YYYY-MM-DD.json` | The same, for every day issued since the live record began (1 December 2026 is the first) |
| [`record.csv`](https://jordanotomu.github.io/hourending/data/record.csv) | One row per issued day, with its scores once the actuals are in |
| [`4cp.json`](https://jordanotomu.github.io/hourending/data/4cp.json) | The 4CP season so far, ERCOT's official intervals once filed, and the backtest |

All load figures are ERCOT system load in MW. Times are UTC with a `Z`. An hour is named by the instant it ends.

## `latest.json` and `forecasts/YYYY-MM-DD.json`

```json
{
  "schema": 1,
  "day": "2026-12-17",
  "issuedAt": "2026-12-16T17:21:04Z",
  "deadline": "2026-12-16T20:30:00Z",
  "late": false,
  "config": "d0cebee5d278",
  "units": "MW",
  "hours": ["2026-12-17T07:00:00Z", "…"],
  "hourEnding": [1, 2, "…", 24],
  "forecast": { "p2_5": [], "p10": [], "p50": [], "p90": [], "p97_5": [] },
  "ercot": { "issue": "14:30", "published": "2026-12-16T20:30:00Z", "mw": [] },
  "fourcp": { "season": false, "nextSeason": "2027-06-01", "reason": "…" }
}
```

- `hours` and every list in `forecast` have one entry per hour of the Central day: 24, or 23 and 25 on the clock changes. `hourEnding` is ERCOT's Central label for each (the repeated autumn hour repeats its label).
- `p50` is the forecast. `p10` to `p90` is the 80% range and `p2_5` to `p97_5` the 95% range.
- `late` is true when the forecast was issued after the 14:30 Central deadline on the day before. Late days are kept but never count towards the scores.
- `config` is the fingerprint of the frozen model settings in `config/frozen.json`.
- `ercot` is ERCOT's own forecast for the same hours, or `null`. `issue` says which: `"14:30"` once ERCOT's 14:30 forecast has been filed (after the deadline), otherwise `"latest at our issue"`, the newest ERCOT forecast public when this one was made. `published` can be `null` when the figure came from EIA-930, which does not say.
- `fourcp`, June to September: `probability` (0 to 1, or `null` if none was made), `hourEnding` (the forecast's peak hour, Central), `forecastPeak` (MW), `monthMax` (`{"mw", "day"}`, the month's highest daily peak published by the deadline, or `null`), `daysLeft`, `late` and a one-line `reason`. Outside the season: `season: false`, `nextSeason` and `reason`. See [FOURCP.md](FOURCP.md) for what the probability means and how well it has done.

## `record.csv`

`day, issued_at, late, forecast_peak_mw, actual_peak_mw, model_mape, ercot_mape, model_mae_mw, ercot_mae_mw, model_bias_mw, ercot_bias_mw, hours, hours_in_80, hours_in_95, fourcp_probability`

Errors are over the day's hours against operational load: `mape` in percent, `mae` and `bias` (forecast minus actual) in MW. `hours_in_80` and `hours_in_95` count hours inside each range. Empty cells mean not yet known (the actual arrives the next morning) or not applicable (no 4CP probability outside the season).

## `4cp.json`

- `season`, `seasonYear`, `nextSeason`, and `today` (the same object as `fourcp` above, for the newest day).
- `days`: every outlook issued so far in `seasonYear`: `day`, `probability`, `hourEnding`, `late`.
- `official`: ERCOT's 4CP intervals for `seasonYear` once ERCOT has published them (late November): `month`, `day`, `intervalEnd` (Central, the end of the 15-minute interval) and `hourEnding`.
- `backtest`: `results/4cp.json` as is: the settings, validation and test scores, and `test_days` as `[day, probability, was_4cp]` for every day of the 2022 to 2026 summers.
