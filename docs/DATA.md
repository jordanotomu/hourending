# Data

Everything is public and needs no key. `make fetch` downloads it into `data/raw` (not committed) and checks each file against the SHA-256 in `data/manifest.*.json`. If a source has restated its history since the published run, the fetch stops and says so.

| What | Source | Years | Used for |
|---|---|---|---|
| Operational load by weather zone | [EIA-930 sub-region files](https://www.eia.gov/electricity/gridmonitor/), filed by ERCOT | May 2019 on | Target, for training and scoring |
| ERCOT's day-ahead forecast | EIA-930 balance files | 2015 on | The benchmark |
| ERCOT's zone forecasts and candidate models | [Monthly metrics workbooks](https://www.ercot.com/gridinfo/load/forecast) | Feb 2022 to Feb 2026 | Zone comparison |
| Native load by zone | [ERCOT load history](https://www.ercot.com/gridinfo/load/load_hist) | 2012 on | Training before May 2019, and a sensitivity check |
| Forecast weather as issued | [IEM archive](https://mesonet.agron.iastate.edu/mos/) of GFS MOS and the National Blend (NBM) | 2013 and Nov 2018 on | Features |
| Observed weather | NOAA GHCN hourly | 2017 on | The weather-error audit, nothing else |
| Recent load and forecasts | ERCOT's public report list (MIS) | last 31 and 7 days | The daily job |
| 4CP intervals | ERCOT's 4CP reports, see below | 2015 on | Truth for the [4CP study](FOURCP.md) |

## 4CP intervals

ERCOT names each summer month's coincident peak interval in its annual 4CP report, in the column headers ("July 7/22/2026 17:30"). The time is the end of the 15-minute interval, so 17:30 falls in hour ending 18. `hourending fourcp build` reads them into `data/4cp.csv`.

- 2015 to 2020: the archive under Key Documents on [ERCOT's 4CP page](https://www.ercot.com/mktinfo/data_agg/4cp), [1996-2020_FourCoincidentPeakCalculations.zip](https://www.ercot.com/files/docs/2022/01/13/1996-2020_FourCoincidentPeakCalculations.zip). For 2019 the revised sheet is used; the revision changed loads, not dates.
- 2021 and 2022: ERCOT's report list no longer carries them, so they come from the workbook ERCOT attached to its 4CP report filing at the Texas PUC: [project 51878, item 52](https://interchange.puc.texas.gov/search/documents/?controlNumber=51878&itemNumber=52) and [project 52933, item 51](https://interchange.puc.texas.gov/search/documents/?controlNumber=52933&itemNumber=51).
- 2023 on: [report NP9-83-M](https://www.ercot.com/mp/data-products/data-product-details?id=NP9-83-M) on ERCOT's public report list (report type 13037).

ERCOT finds these intervals in 15-minute settlement data that leaves out battery charging; the study uses hourly operational load. [FOURCP.md](FOURCP.md) measures how often the two agree.

## Which load is the truth?

ERCOT publishes three hourly histories that should agree and do not:

- **Operational load.** Zone actuals posted each morning as NP6-345-CD, and filed with EIA by sub-region. Checked against four recent mornings, the two agree to within 1 MW.
- **EIA's single demand column** for ERCOT. It matches operational load within about 50 MW until late 2024, sits 700 to 950 MW below it through most of 2025, and matches again in 2026.
- **Settled native load**, published monthly. It sits 260 MW below operational load in 2023, 340 in 2024 and 710 in 2025, on average.

It matters because ERCOT's forecast aims at one of them. Measured by its own average error in 2025, ERCOT's forecast is 69 MW low against operational load, but 641 MW high against native load and 661 MW high against EIA's column. A forecaster does not run a steady 1% bias for a year by accident: operational load is the target.

So operational load is what this project trains on and scores both forecasts against. Scoring against native load would have handed the model a head start it did not earn. The backtest page shows that table too, labelled.

This was settled by comparing ERCOT's forecast with the three series, before any of this project's forecasts existed for those years.

## Splicing

Sub-region filings begin on 27 May 2019. Before that the system uses EIA's demand column and the zones use native load, each zone scaled by its average ratio to operational load over the rest of 2019. Those hours train the model and are never in the test period.

A few hours in 2022 to 2026 are missing or impossible in the filing (a zone at half its neighbours' level). They are filled from ERCOT's workbooks where the zones add up to the total, and otherwise from the splice, for training only. Hours without an operational actual are not scored.

## Hours

ERCOT names an hour by when it ends, so "14:00" means 13:00 to 14:00 and the day's last hour is "24:00". In autumn one label repeats. In spring one is skipped, and ERCOT's products disagree about which. The readers therefore use position in the day, check the labels on every ordinary day, and convert to the UTC instant at which the hour ends. Nothing after the readers sees a local label.

Models work on a 24-column grid. The missing spring hour is interpolated and the repeated autumn hour averaged, then forecasts are mapped back to the real 23 or 25 hours before scoring.

## Is it really ERCOT's 14:30 forecast?

Yes. For seven days in December 2026, EIA's forecast column was compared with each of the forecasts ERCOT had published through the day before. The 14:30 issue matched to within 0.3 MW on all seven. The next closest was 15 to 45 MW away. The monthly workbooks' "selected" forecast is the same series.

## Winter Storm Uri

From 15 to 18 February 2021 ERCOT cut power to keep the grid up. Recorded load shows what could be supplied, not what was wanted. A model trained on it would learn that extreme cold lowers demand. The week of 14 to 20 February 2021 is masked from training, recent-error features, calibration and scores. It appears only on the Uri page.

Other disruptions are left in, including Hurricane Beryl in July 2024, when about two million Houston customers lost power. They are in the test period, ERCOT faced them too, and removing them after the fact would be choosing the test set.

## Known oddities

- The system total and the zone sum differ by up to 2.4 GW for 48 hours in May 2021 in the native load file. The operational series is unaffected.
- The North zone switches several hundred megawatts on and off from 2024, on a base of about 1.5 GW. That is large flexible load, and no weather model will predict it.
- The archive keeps NBM runs at 01/07/13Z for 2020 to early 2026 and at 00/06/12Z before and after. The latest run public before the deadline is used in each case.
- EIA posts zone load a day later than ERCOT does. When the daily job has to fall back to EIA, its newest load is one day older, and the forecast file says so.
