# hourending

Forecasts Texas (ERCOT) electricity demand for each hour of tomorrow, and scores it every day against ERCOT's own forecast.

![The strip: observed load in blue-black ink, the forecast in red with its 80% and 95% ranges, ERCOT's forecast in grey, on green chart paper](docs/strip.png)

<!-- table: headline -->
From January 2022 to November 2026 the model's average error was **1.80%**, against **2.31%** for ERCOT's own forecast: better by 0.51 points.
<!-- end -->

Each summer day it also gives the chance that tomorrow holds the month's 4CP peak. Over the 2022 to 2026 summers, alerting at 10% or more caught 15 of 20 peaks on 24 days a summer; ERCOT's own forecast needed 38 days a summer to catch 15 ([4CP](docs/FOURCP.md)).

Every forecast, the record and the 4CP season are published as JSON and CSV at stable URLs ([feed](docs/FEED.md)).

## Try it

Needs [uv](https://docs.astral.sh/uv/) and Node 24.

```sh
make setup        # Python and site dependencies
make test         # unit, leakage and live-job tests, offline
make reproduce    # raw downloads to results/ (a couple of hours, mostly the paced weather archive)
make daily        # score finished days and issue tomorrow's forecast
make serve        # build the site and open it at http://127.0.0.1:4173/hourending/
```

## What is interesting about it

- **Same deadline as ERCOT.** Each forecast uses only what was public by 14:30 Central the day before. Every input carries its publication time and the code refuses anything later.
- **A leakage test that can fail.** It scrambles everything published after the deadline and requires the forecast not to move by a single bit, then checks that scrambling the newest allowed input does move it.
- **Test once.** Settings were chosen on 2019 to 2021 by a fixed rule and frozen. The 2022 to 2026 test was opened once, and the opening is logged.
- **Eight zones, added up.** Texas can be freezing in Dallas and mild in Houston; one average temperature cannot say that.
- **An append-only live record.** A scheduled job commits each forecast before its day begins, and never edits one.

## Docs

- [Results](docs/RESULTS.md): by year, season, zone, and the ranges
- [Method](docs/METHOD.md): the task, the model, the ranges
- [Leakage](docs/LEAKAGE.md): how it was ruled out
- [Data](docs/DATA.md): sources, and which load is the truth
- [Experiments](docs/EXPERIMENTS.md): validation trials and the choice rule
- [4CP](docs/FOURCP.md) and [Feed](docs/FEED.md): peak-day alerts, and the published files
- [Architecture](docs/ARCHITECTURE.md) and [Design](docs/DESIGN.md)

MIT licence. Not affiliated with ERCOT.
