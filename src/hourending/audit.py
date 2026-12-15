"""Checks behind two claims in docs/DATA.md: which load ERCOT's forecast aims at, and which of its
hourly issues EIA archives. Results go to results/audit.json."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import pandas as pd

from hourending import clock, fetch, paths
from hourending.sources import eia930, ercot_live
from hourending.zones import SYSTEM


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


def run() -> None:
    body = {"load_series": load_series(), "archived_issue": archived_issue()}
    path = paths.RESULTS / "audit.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(body, indent=1) + "\n")
