# Method

## The task

For each hour of tomorrow, Central time, forecast the average load of ERCOT's system and of its eight weather zones, with 80% and 95% ranges. Issue by 14:30 today.

**Why 14:30?** ERCOT publishes a new forecast every hour. The one at 14:30 is the one it files with the federal government as its day-ahead forecast, so it is the one with an archive. Using the same deadline makes the comparison fair. Forecasting at midnight would be easier and would prove nothing.

## What the model sees

Three kinds of input, all public by the deadline ([LEAKAGE.md](LEAKAGE.md)):

**Calendar.** Weekday, twelve holidays and their observed days, the last week of the year, season, and a slow trend.

**Forecast weather.** Temperature, dew point, wind and cloud at 22 airports, from two National Weather Service products: GFS MOS and the National Blend. Stations are averaged within each zone. Where both exist they are averaged, because their errors only partly overlap.

- *Temperature* drives everything. Below about 60 °F people heat, above about 65 °F they cool.
- *Dew point*, because an air conditioner also has to wring water out of the air, and Houston at 95 °F and humid uses more than Midland at 95 °F and dry.
- *Wind*, because it strips heat from buildings in winter.
- *Cloud*, because sun heats buildings, and because rooftop solar shows up as missing demand.
- *Averages over the past 3, 24 and 72 hours*, because buildings store heat. The third hot day uses more power than the first.

**Recent error.** How far the regression has been off in the last few days with known load. This is how the model follows growth: a new data centre in West Texas is not in any calendar, but it is in yesterday's residual.

**Why not actual weather?** It is the most common way to make a load forecast look good. On the day, nobody has it. The gap between forecast and measured weather is a real part of the problem, so it stays in. A perfect-weather ablation was meant to price it; it is not working yet.

## The model

Every zone gets two stages. The target is the logarithm of load, so errors are relative and growth is additive.

**1. A regression for each hour of the day.** Ridge regression on 77 columns, fitted separately for each of the 24 hours. Temperature enters as hinges at fixed points (30, 40, 50, 60, ... 95 °F), which gives a bent line: flat near 60 to 65, steeper at both ends. A cubic, the usual choice, does badly at exactly the extremes that matter. Older days count less, with a two-year half-life.

**2. Boosted trees on the remaining error.** They see the same weather from each source separately, the recent errors at several lags, and the calendar. Trees cannot extrapolate: one trained on 60 GW days cannot forecast 85. That is why they predict the regression's error and not load itself. The regression carries the level and the trees correct its shape.

Trees are trained on the regression's *out-of-sample* errors. Each month's regression is fitted only on earlier data, and the chain of its monthly forecasts since 2015 is what the trees learn from. Training on in-sample errors would teach them that the regression is better than it is.

Everything is refitted on the first of each month.

**The system forecast is the sum of the zones.** Texas is large enough to freeze in Dallas and be mild in Houston. One average temperature cannot say that, and load responds to temperature along a curve, so the average of the responses is not the response to the average. On validation data this was the largest single improvement.

**The comparison ladder**, simplest first: the same hour last week; Tao Hong's benchmark regression (trend, calendar, a cubic in temperature, refitted monthly on three years); the hourly regression alone; the full model.

## The ranges

Five sets of trees are fitted with the pinball loss, for the 2.5th, 10th, 50th, 90th and 97.5th percentiles. Quantiles do not add up across zones, because zone errors partly cancel. So for the system the centre comes from the zones, and the width from quantile trees fitted to the system total.

**Why conformal calibration?** Quantiles fitted to training data are too narrow on new data. Conformal calibration fixes that without assuming a shape for the errors. Each day, for each edge, it collects how far recent actuals fell beyond the raw range, and moves the edge by the margin that would have held the right share. It uses a rolling window of past days and only days whose load is public, so it ends at D-2.

The two edges move separately. Load errors are lopsided, and one symmetric margin would hide it.

The guarantee holds if the coming days resemble the window. They do not in the first days of extreme weather or after a structural break, which is when the ranges fail.

## Retraining and evaluation

- **Choices:** 2019 to 2021. **Test:** January 2022 to November 2026, opened after the settings were frozen.
- For each month, fit on what was public at that month's first deadline, then forecast each day from its own morning.
- **MAPE** is the headline because it is what ERCOT reports. MAE and bias are in MW. Ranges are judged by coverage, width and pinball loss.
- **Diebold-Mariano test** for whether a gap to ERCOT is luck. The 24 errors from one forecast move together, so losses are averaged to one per day first, and the variance allows a week of autocorrelation.
- Hours without an operational actual are dropped for every model alike.

## The blend

A weighted average of this model and ERCOT's forecast, with the weight refitted daily on the past year. ERCOT's forecast appears at the deadline itself, so this could not be issued in time. It is reported separately, as evidence about how different the two forecasts are.

## Winter Storm Uri

See [DATA.md](DATA.md#winter-storm-uri). In short: load that was cut is not demand, so those seven days teach the wrong lesson and score the wrong thing.
