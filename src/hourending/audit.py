"""Checks behind claims in docs/DATA.md and docs/LEAKAGE.md: which load ERCOT's forecast aims at,
which of its hourly issues EIA archives, how wrong the weather bulletins were, and whether the real
model on real data ignores everything published after the deadline. Results: results/audit.json."""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any, Final

import numpy as np
import pandas as pd

from hourending import (
    backtest,
    clock,
    conformal,
    dataset,
    fetch,
    models,
    panel,
    paths,
    protocol,
    study,
)
from hourending.sources import eia930, ercot_live
from hourending.zones import SERIES, SYSTEM

#: A summer peak, a freeze, a holiday, a month's first day and a clock change.
SCRAMBLE_DAYS: Final = (
    date(2023, 8, 10),
    date(2024, 1, 16),
    date(2025, 11, 27),
    date(2022, 6, 1),
    date(2025, 3, 9),
)


def load_series() -> dict[str, dict[str, float]]:
    """ERCOT's forecast against each published history: bias and MAPE by year."""
    folder = paths.PROCESSED
    source = pd.read_parquet(folder / "load_source.parquet")["source"]
    operator = pd.read_parquet(folder / "operator.parquet")
    table = pd.DataFrame(
        {
            "operational": pd.read_parquet(folder / "load.parquet")[SYSTEM].where(
                source != "spliced"
            ),
            "native": pd.read_parquet(folder / "native.parquet")[SYSTEM],
            "eia_demand": operator["demand"],
            "forecast": operator["forecast"],
        }
    ).dropna()
    years = (pd.DatetimeIndex(table.index) - pd.Timedelta(hours=1)).tz_convert(clock.CENTRAL).year
    out = {}
    for year, rows in table.groupby(years):
        entry: dict[str, float] = {"hours": len(rows)}
        for name in ("operational", "native", "eia_demand"):
            error = rows["forecast"] - rows[name]
            entry[f"ercot_bias_vs_{name}"] = round(float(error.mean()), 0)
            entry[f"ercot_mape_vs_{name}"] = round(
                float((error.abs() / rows[name]).mean() * 100), 2
            )
        entry["operational_minus_native"] = round(
            float((rows["operational"] - rows["native"]).mean()), 0
        )
        entry["operational_minus_eia_demand"] = round(
            float((rows["operational"] - rows["eia_demand"]).mean()), 0
        )
        out[str(year)] = entry
    return out


def archived_issue() -> list[dict[str, Any]]:
    """For each recent day, how far EIA's archived forecast is from each issue ERCOT published.

    Needs ERCOT's report list, which keeps about a week.
    """
    http = fetch.client()
    pace = fetch.Pacer(0.4)
    documents = ercot_live.documents(http, ercot_live.FORECAST_BY_ZONE, pace)
    today = pd.Timestamp.now(tz=clock.CENTRAL).date()
    out = []
    for back in range(6, -1, -1):
        day = today - timedelta(days=back)
        hours = clock.day_hours(day)
        archived = eia930.recent_system(
            http, hours[0].to_pydatetime(), hours[-1].to_pydatetime()
        ).get("forecast")
        if archived is None:
            continue
        gaps = {}
        for doc in documents:
            at = doc.published.tz_convert(clock.CENTRAL)
            if at.date() == day - timedelta(days=1):
                table = ercot_live.fetch_table(http, doc, pace)[SYSTEM].reindex(hours)
                gaps[f"{at:%H:%M}"] = round(
                    float((table - archived.reindex(hours)).abs().mean()), 2
                )
        nearest = sorted(gaps.items(), key=lambda item: item[1])[:2]
        out.append({"day": str(day), "nearest_issues_mean_abs_mw": dict(nearest)})
    return out


def scramble(days: tuple[date, ...] = SCRAMBLE_DAYS) -> list[dict[str, Any]]:
    """The leakage test of tests/test_leakage.py on the real data and the published model.

    For each day, everything published after its deadline is replaced with garbage and the whole
    pipeline is rerun. Only whether the forecast moved is recorded, not how good it was.
    """
    config = protocol.frozen()
    tables = dataset.read()
    out = []
    for day in days:
        due = clock.deadline(day)
        load, weather = tables.load.copy(), tables.weather.copy()
        delivery = clock.delivery_dates(pd.DatetimeIndex(load.index))
        public = pd.DatetimeIndex([dataset.load_published(d) for d in delivery])
        load.loc[public > due] *= 3.0
        late = weather["published"] > due
        weather.loc[late, ["tmp", "dpt", "wsp", "sky"]] = 1.0
        clean = _one_day(tables.load, tables.weather, day, config)
        dirty = _one_day(load, weather, day, config)
        out.append(
            {
                "day": str(day),
                "loads_replaced": int((public > due).sum()),
                "bulletin_rows_replaced": int(late.sum()),
                "largest_change_mw": float(np.abs(clean - dirty).max()),
            }
        )
    return out


def _one_day(
    load: pd.DataFrame, weather: pd.DataFrame, day: date, config: models.Config
) -> np.ndarray:
    """Calibrated system quantiles for one day, calibrated on that month and the one before."""
    whole = panel.build(load, weather, protocol.PANEL_FROM, day + timedelta(days=20))
    first = (pd.Timestamp(day).replace(day=1) - pd.DateOffset(months=1)).date()
    stop = day + timedelta(days=20)
    out = backtest.run(whole, SERIES, first, stop, protocol.CHAIN_FROM, config)
    at = whole.position(day)
    fixed = conformal.calibrate(
        out[SYSTEM].quantiles,
        backtest.log_load(whole, SYSTEM),
        slice(at, at + 1),
        config.calibration,
    )
    return np.exp(fixed)


def weather_error() -> dict[str, Any]:
    """How wrong the bulletins were, against what stations later measured.

    If near-actual weather had slipped in, these errors would be close to zero.
    """
    whole = panel.build(
        dataset.read().load, dataset.read().weather, protocol.PANEL_FROM, protocol.TEST[1]
    )
    seen = study.observed_weather(whole)
    rows = whole.slice(*protocol.TEST)
    out: dict[str, Any] = {}
    for source in ("GFS", "NBS"):
        key = (source, "tmp", SYSTEM)
        gap = whole.weather[key][rows] - seen.weather[key][rows]
        out[source] = {
            "mean_absolute_error_f": round(float(np.nanmean(np.abs(gap))), 2),
            "bias_f": round(float(np.nanmean(gap)), 2),
        }
    return out


def run() -> None:
    path = paths.RESULTS / "audit.json"
    body = {
        "load_series": load_series(),
        "archived_issue": archived_issue(),
        "weather_error_system_mean": weather_error(),
        "scramble": scramble(),
    }
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(body, indent=1) + "\n")
