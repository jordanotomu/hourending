# Experiments on validation data

Every setting was chosen on 2019 to 2021 alone, before the test years were opened. `hourending tune` runs each trial; `hourending settle` applies the rule below and writes `config/frozen.json`. All numbers are system MAPE, the sum of the zone forecasts against operational load, with the Uri week masked.

## The rule

Each trial changes one thing about a starting point. From each group, the best trial is kept if it beats the starting point by at least 0.02 points. Smaller gains are within what one more month of data would undo. The rule was written before it was applied.

Only one change cleared it: the boosted stage's "recent level" is the regression's error over the last day with known load (D-2), instead of the last seven. Every other change was within 0.02 points or worse.

## Trials

<!-- table: trials -->
| Trial | 2019 | 2020 | 2021 | All |
| --- | ---: | ---: | ---: | ---: |
| Same hour last week | 9.94% | 9.12% | 8.62% | 9.23% |
| Benchmark regression | 3.77% | 3.52% | 3.93% | 3.74% |
| ERCOT | 2.35% | 2.21% | 2.45% | 2.34% |
| **starting point** | 2.26% | 2.28% | 2.15% | 2.23% |
| one model of the system total | 2.49% | 2.43% | 2.37% | 2.43% |
| weather: GFS MOS only in the regression | 2.38% | 2.45% | 2.29% | 2.37% |
| weather: National Blend only in the regression | 2.33% | 2.28% | 2.11% | 2.24% |
| recent level over 2 days | 2.19% | 2.22% | 2.07% | 2.16% |
| recent level over 3 days | 2.26% | 2.27% | 2.10% | 2.21% |
| recent level over 4 days | 2.30% | 2.30% | 2.15% | 2.25% |
| recent level over 14 days | 2.26% | 2.31% | 2.27% | 2.28% |
| boosting window 3 years | 2.26% | 2.30% | 2.15% | 2.24% |
| boosting window 6 years | 2.26% | 2.29% | 2.14% | 2.23% |
| boosting half-life 1 year | 2.28% | 2.29% | 2.16% | 2.24% |
| 800 trees | 2.25% | 2.26% | 2.15% | 2.22% |
| 40 leaves | 2.26% | 2.28% | 2.16% | 2.23% |
| min leaf 80 | 2.27% | 2.28% | 2.15% | 2.24% |
| 60% of features per split | 2.27% | 2.28% | 2.16% | 2.24% |
| regression window 3 years | 2.30% | 2.30% | 20.57% | 8.31% |
| regression half-life 1 year | 2.29% | 2.29% | 2.17% | 2.25% |
| ridge penalty 5 | 2.27% | 2.28% | 2.15% | 2.24% |
| plus this morning's load, hours 1 to 10 | 2.16% | 2.21% | 2.09% | 2.16% |
| recent level over 1 day | 2.18% | 2.21% | 2.07% | 2.15% |
| trees on 2-day and 7-day levels, averaged | 2.21% | 2.23% | 2.08% | 2.17% |
| **chosen together** | 2.18% | 2.21% | 2.07% | 2.15% |
<!-- end -->

Notes:

- "Plus this morning's load" prices an input that cannot pass the leakage guard (see [LEAKAGE.md](LEAKAGE.md)). It is not eligible.
- "Regression window 3 years" failed badly in 2021 (20.6%). The likely cause is that three years held too few hours below the coldest temperature hinges, so the regression extrapolated in February 2021. This was not confirmed: the trial lost, so it was not investigated.
- The model already beat ERCOT on validation. That is why the test period was treated as suspect until the checks in [LEAKAGE.md](LEAKAGE.md) were run.

## Calibration

Scored on 2020 and 2021, so every window is full from the first day. The rule: the lowest pinball loss among windows within two points of both 80% and 95% coverage.

<!-- table: calibration -->
| Window | In 80% | In 95% | 80% width, GW | Pinball, MW |
| --- | ---: | ---: | ---: | ---: |
| uncalibrated | 68.3% | 87.2% | 2.61 | 230.1 |
| 45 days, 1 hour either side | 78.9% | 93.9% | 3.35 | 228.0 |
| 45 days, 2 hours either side | 78.8% | 93.8% | 3.31 | 227.3 |
| 90 days, 1 hour either side | 79.0% | 94.9% | 3.29 | 225.2 |
| 90 days, 2 hours either side | 79.2% | 94.6% | 3.28 | 224.7 |
| 120 days, 1 hour either side | 79.6% | 94.6% | 3.31 | 222.7 |
| 120 days, 2 hours either side | 79.7% | 94.6% | 3.31 | 222.5 |
| 180 days, 1 hour either side | 79.7% | 94.7% | 3.36 | 223.0 |
| 180 days, 2 hours either side | 79.8% | 94.7% | 3.35 | 222.9 |
| 365 days, 1 hour either side | 80.5% | 95.0% | 3.41 | 222.6 |
| 365 days, 2 hours either side | 80.3% | 95.0% | 3.40 | 222.4 |
<!-- end -->
