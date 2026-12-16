# Results

Test period: January 2022 to November 2026, opened once with the frozen configuration (`results/test_log.jsonl`). Both forecasts are scored on the same hours of operational load. The week of Winter Storm Uri is outside this period. Every table is generated from `results/backtest.json` by `hourending writeup`.

<!-- table: headline -->
From January 2022 to November 2026 the model's average error was **1.80%**, against **2.31%** for ERCOT's own forecast: better by 0.51 points.
<!-- end -->

## By year

The p-value is a Diebold-Mariano test on daily MAPE, allowing a week of autocorrelation. "Days closer" is the share of days on which the model's daily MAPE was below ERCOT's.

<!-- table: by-year -->
| Year | Model MAPE | ERCOT MAPE | Gap | p-value | Days closer | In 80% range | In 95% range |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2022 | 1.98% | 2.79% | −0.81 | <0.001 | 74% | 79.9% | 95.0% |
| 2023 | 1.80% | 2.61% | −0.80 | <0.001 | 72% | 79.8% | 94.7% |
| 2024 | 1.94% | 2.15% | −0.22 | 0.010 | 58% | 80.7% | 94.5% |
| 2025 | 1.77% | 2.25% | −0.49 | <0.001 | 67% | 80.4% | 95.6% |
| 2026 | 1.51% | 1.72% | −0.20 | 0.003 | 58% | 79.2% | 94.7% |
| **All** | **1.80%** | **2.31%** | **−0.51** | **<0.001** | **66%** | **80.0%** | **94.9%** |
<!-- end -->

## Every forecast

<!-- table: all-models -->
| Forecast | MAPE | MAE, MW | Bias, MW |
| --- | ---: | ---: | ---: |
| Same hour last week | 8.65% | 4,537 | −42 |
| Benchmark regression (Hong) | 3.10% | 1,639 | −137 |
| Hourly regression, summed over zones | 2.08% | 1,120 | +0 |
| **Model** | 1.80% | 970 | +38 |
| ERCOT | 2.31% | 1,219 | +102 |
| Model and ERCOT blended (not issuable) | 1.72% | 920 | +54 |
<!-- end -->

The blend uses ERCOT's forecast, which appears at the deadline itself, so it could not be issued in time.

## Ranges

<!-- table: intervals -->
| Year | In 80% | In 95% | Below 80% | Above 80% | 80% width, GW | 95% width, GW | Pinball, MW |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2022 | 79.9% | 95.0% | 10.9% | 9.2% | 3.1 | 5.2 | 232 |
| 2023 | 79.8% | 94.7% | 10.2% | 10.0% | 3.1 | 5.1 | 215 |
| 2024 | 80.7% | 94.5% | 9.5% | 9.7% | 3.3 | 5.5 | 241 |
| 2025 | 80.4% | 95.6% | 10.0% | 9.6% | 3.4 | 5.7 | 228 |
| 2026 | 79.2% | 94.7% | 10.9% | 9.9% | 3.0 | 5.0 | 206 |
| All | 80.0% | 94.9% | 10.3% | 9.7% | 3.2 | 5.3 | 225 |
<!-- end -->

## Seasons and extremes

<!-- table: by-condition -->
| Days | Model MAPE | ERCOT MAPE | Gap | p-value | Days closer | In 80% range | In 95% range |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Winter | 2.20% | 2.80% | −0.59 | <0.001 | 63% | 79.4% | 93.9% |
| Spring | 1.77% | 2.45% | −0.68 | <0.001 | 71% | 81.7% | 95.3% |
| Summer | 1.63% | 1.99% | −0.36 | <0.001 | 66% | 78.8% | 95.0% |
| Autumn | 1.65% | 2.10% | −0.45 | <0.001 | 61% | 80.8% | 95.5% |
| Coldest 5% | 3.43% | 3.82% | −0.40 | 0.160 | 54% | 77.1% | 91.3% |
| Hottest 5% | 1.13% | 1.41% | −0.28 | 0.001 | 60% | 78.9% | 97.1% |
<!-- end -->

## Zones

ERCOT's zone forecasts come from its monthly workbooks, February 2022 to February 2026, so the first three columns cover only those hours.

<!-- table: by-zone -->
| Zone | Model | ERCOT | p-value | Model, all hours | In 80% range | In 95% range |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Coast | 3.00% | 3.77% | <0.001 | 2.91% | 79.7% | 94.8% |
| East | 4.35% | 5.92% | <0.001 | 4.30% | 79.8% | 94.7% |
| Far West | 3.21% | 7.00% | <0.001 | 3.21% | 79.6% | 94.8% |
| North | 6.11% | 7.73% | <0.001 | 6.30% | 80.4% | 94.8% |
| North Central | 3.19% | 4.15% | <0.001 | 3.12% | 80.1% | 95.0% |
| South | 3.27% | 4.12% | <0.001 | 3.17% | 80.5% | 95.2% |
| South Central | 3.05% | 4.07% | <0.001 | 2.99% | 80.3% | 95.1% |
| West | 7.52% | 9.39% | <0.001 | 7.49% | 80.0% | 94.9% |
<!-- end -->

## One change at a time

Each row reruns the test period with one part changed. None of these fed back into the model.

<!-- table: ablations -->
| Change | MAPE | Difference | What it means |
| --- | ---: | ---: | --- |
| The model as published | 1.80% |  | Sum of eight zones, two weather sources, retrained monthly |
| Weather 12 hours older | 1.91% | +0.10 | The overnight runs instead of the morning ones. A leak would show up as a cliff here; honest forecasts fade gradually |
| One model of the total | 2.02% | +0.21 | Average Texas weather instead of eight zones |
| GFS MOS only | 1.95% | +0.15 | Without the National Blend of Models |
| No boosting | 2.08% | +0.28 | The hourly regression alone |
| One year of training data | 1.88% | +0.08 | Boosting window cut from the chosen length to 365 days |
| Never retrained | 3.11% | +1.31 | Fitted once on data to December 2021 and left alone for five years |
<!-- end -->

## Against settled native load

See [DATA.md](DATA.md#which-load-is-the-truth) for why operational load is the target.

<!-- table: against-native -->
| Year | Model | ERCOT | Model bias, MW | ERCOT bias, MW |
| --- | ---: | ---: | ---: | ---: |
| 2022 | 1.99% | 2.75% | −92 | +194 |
| 2023 | 1.89% | 2.65% | +306 | +525 |
| 2024 | 2.06% | 2.18% | +463 | +442 |
| 2025 | 2.16% | 2.41% | +762 | +639 |
| 2026 | 1.51% | 1.72% | +143 | +90 |
| All | 1.93% | 2.35% | +319 | +383 |
<!-- end -->
