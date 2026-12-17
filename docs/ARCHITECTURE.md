# Architecture

```
ERCOT, EIA-930, IEM archive
        |  fetch.py, sources/       paced, cached, checksummed
        v
   data/raw  ->  dataset.py         one operational load series, morning bulletins only
        v
     panel.py, weather.py           day-by-hour grids, each day with its publication time
        v
     guard.py, models.py            inputs that refuse late data; regression, boosting
        v
     backtest.py, conformal.py      monthly refits, daily calibration
        |                    \
        v                     v
 study.py -> results/      live.py -> live/        one file per day, never rewritten
        |                    |
 fourcp.py -> results/4cp  fourcp.py -> live/fourcp  4CP chance, June to September
        \                    /
         export.py -> site/, site/data feed
```

## Decisions

**One engine for backtest and live.** `live.py` builds the same panel and calls the same `fit_folds` as the backtest, for the current month. The alternative, a separate slim inference path, is how live systems drift from the numbers that justified them. A test compares the two.

**The model is retrained in the job, not stored.** Each run fits the month's 45 sets of trees from the committed history plus the live files. Storing models would mean committing several megabytes of binaries a month, or depending on a cache that can vanish. This way the repository is the whole state, and any past forecast can be recomputed from it.

**Monthly refits, daily calibration.** Refitting daily costs thirty times more in the backtest, and the regression's recent-error correction already tracks growth between refits.

**Eight zones, added up.** See [METHOD.md](METHOD.md).

**Append-only JSON, one file per day.** A database or a growing CSV would work. Separate files make the claim "never edited" checkable with `git log --diff-filter=M -- live/`, and the commit script refuses to commit a changed one.

**scikit-learn's histogram boosting.** LightGBM is the usual choice and the algorithm is nearly the same. Its macOS wheel needs a system OpenMP library, so `uv sync` alone would not give a working checkout. Not worth it for a model that fits in seconds.

**No neural network.** The plan was to add one only if it beat boosting on validation data. With about 35,000 hourly rows per zone and strong structure that the regression already captures, the effort went into weather and zones instead. It was not tried, so this is a gap, not a finding.

**A static site without a framework.** Five pages that draw charts from JSON. The strip needed custom drawing in any case, and the pages ship about 10 kB of script each.

## The daily job

`.github/workflows/daily.yml` runs `hourending daily` three times a day. Each run:

1. Stores any finished day's actual load, and ERCOT's 14:30 forecast once it is past 14:40.
2. Scores every issued day that now has both.
3. Issues tomorrow's forecast if it does not exist. If the clock is past 14:30 Central, the file says `late: true`.
4. Commits new files as `forecast: 2026-12-16 (automated)` and rebuilds the site.

Scheduled runs on free runners are often late and sometimes skipped. Running early, and more than once, is the defence. If all runs miss a day there is no forecast for it. The next run reconstructs that day so calibration has no hole, marks it as reconstructed, and never scores it.

If ERCOT's site refuses the runner, EIA-930 supplies both load and ERCOT's forecast, and each file records its source. EIA posts zone load a day later, so such a forecast starts from older load.

## Repository layout

| Path | What |
|---|---|
| `src/hourending/` | The package. `cli.py` lists the commands |
| `tests/` | Leakage, live job, models, readers. Runs offline on synthetic data |
| `config/frozen.json`, `config/4cp.json` | The chosen settings of the forecast and of the 4CP chance, with fingerprints |
| `results/` | Validation trials, backtest scores, audits, and the log of test runs |
| `history/` | Compact training data the daily job starts from, and daily peaks for 4CP |
| `data/4cp.csv` | ERCOT's official 4CP intervals |
| `live/` | The record |
| `site/` | The website |
