"""The backtest as published: one pass over every series, then scores, ablations and exports.

`predict` writes hourly forecasts for 2019 to 2026. `score` reduces them to results/*.json. Only
the second touches test-period errors, and it logs that it did.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any, Final

import numpy as np
import pandas as pd

from hourending import (
    backtest,
    conformal,
    dataset,
    evaluate,
    live,
    metrics,
    panel,
    paths,
    protocol,
)
from hourending.evaluate import Period
from hourending.models import QUANTILES, Config
from hourending.panel import Panel
from hourending.sources import ghcnh
from hourending.weather import ZONE_WEIGHT
from hourending.zones import SERIES, STATIONS, SYSTEM, ZONES

PREDICTIONS: Final = paths.PROCESSED / "predictions.parquet"
VANILLA_WINDOW: Final = 1096

#: ERCOT's zone forecasts come from monthly workbooks that start in February 2022.
Grids = dict[str, np.ndarray]


def full_panel(tables: dataset.Tables, stop: date, mask_uri: bool = True) -> Panel:
    return panel.build(tables.load, tables.weather, protocol.PANEL_FROM, stop, mask_uri)


def write_json(path: Path, body: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body, indent=1) + "\n")


def forecasts(whole: Panel, first: date, stop: date, config: Config) -> dict[str, Grids]:
    """Every model for every series on the panel grid, in MW."""
    boosted = backtest.run(whole, SERIES, first, stop, protocol.CHAIN_FROM, config)
    out: dict[str, Grids] = {}
    for name in SERIES:
        actual = backtest.log_load(whole, name)
        # Calibration needs a few weeks of earlier forecasts, so it starts a little later.
        rows = whole.slice(first, stop)
        fixed = np.full_like(boosted[name].quantiles, np.nan)
        fixed[rows] = conformal.calibrate(boosted[name].quantiles, actual, rows, config.calibration)
        grids = {
            "naive": backtest.naive(whole, name),
            "vanilla": backtest.vanilla(whole, name, first, stop, VANILLA_WINDOW),
            "regression": np.exp(boosted[name].regression),
            "model": np.exp(boosted[name].quantiles[..., QUANTILES.index(0.5)]),
        }
        for j, q in enumerate(QUANTILES):
            grids[f"raw_{live.quantile_name(q)}"] = boosted[name].quantiles[..., j]
            grids[live.quantile_name(q)] = np.exp(fixed[..., j])
        out[name] = grids
    return out


def operator_grids(tables: dataset.Tables, whole: Panel) -> Grids:
    out = {SYSTEM: evaluate.operator_grid(tables.operator, whole)}
    table = pd.read_parquet(paths.PROCESSED / "zone_operator.parquet")
    for zone in ZONES:
        chosen = table[table["zone"] == zone].set_index("hour")["selected"]
        out[zone] = panel.to_grid(chosen, whole.days)
    return out


def predict(stop: date = protocol.TEST[1]) -> None:
    """Forecast everything once and store it hourly."""
    config = protocol.frozen()
    tables = dataset.read()
    whole = full_panel(tables, stop)
    unmasked = full_panel(tables, stop, mask_uri=False)
    source = pd.read_parquet(paths.PROCESSED / "load_source.parquet")["source"]
    first = protocol.VALIDATION[0]
    rows = whole.slice(first, stop)
    results = forecasts(whole, first, stop, config)
    operator = operator_grids(tables, whole)
    native = pd.read_parquet(paths.PROCESSED / "native.parquet")[SYSTEM]

    parts = []
    for name in SERIES:
        grids = {k: v[rows] for k, v in results[name].items()}
        grids["actual"] = unmasked.load[name][rows]
        grids["scored"] = evaluate.scored_actual(whole, name, source, rows)
        grids["ercot"] = operator[name][rows]
        if name == SYSTEM:
            grids["native"] = panel.to_grid(native, whole.days)[rows]
            mixed, weight = evaluate.blend(
                results[name]["model"], operator[name], whole.load[name], rows
            )
            grids["blend"] = mixed
            grids["blend_weight"] = np.repeat(weight[:, None], 24, axis=1)
        grids["temperature"] = whole.weather[("GFS", "tmp", name)][rows]
        part = pd.DataFrame({k: v.ravel() for k, v in grids.items()}).astype("float32")
        part.insert(0, "hour", np.tile(np.arange(1, 25), rows.stop - rows.start))
        part.insert(0, "day", np.repeat(np.array(whole.days[rows], dtype=object), 24))
        part.insert(0, "series", name)
        parts.append(part)
    PREDICTIONS.parent.mkdir(parents=True, exist_ok=True)
    pd.concat(parts, ignore_index=True).to_parquet(PREDICTIONS)


POINTS: Final = ("naive", "vanilla", "regression", "model", "ercot", "blend")


def period(
    table: pd.DataFrame, name: str, first: date, stop: date, truth: str = "scored"
) -> Period:
    """One series over [first, stop) as aligned grids."""
    rows = table[(table["series"] == name) & (table["day"] >= first) & (table["day"] < stop)]

    def grid(column: str) -> np.ndarray:
        return rows[column].to_numpy(dtype=float).reshape(-1, 24)

    days = list(rows["day"].iloc[::24])
    actual = grid(truth)
    actual[dataset.is_uri(pd.Index(days))] = np.nan
    points = {m: grid(m) for m in POINTS if m in rows and not rows[m].isna().all()}
    bands = np.stack([grid(live.quantile_name(q)) for q in QUANTILES], axis=-1)
    return Period(days, actual, points, bands, np.nanmean(grid("temperature"), axis=1))


def zone_report(table: pd.DataFrame, first: date, stop: date) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for zone in ZONES:
        p = period(table, zone, first, stop)
        everything = period(table.drop(columns=["ercot"]), zone, first, stop)
        out[zone] = {
            "all_hours": evaluate.summary(everything),
            "hours_with_ercot_zone_forecast": evaluate.summary(p),
        }
    return out


def score(reason: str) -> None:
    """Validation and test scores. This is the step that opens the test period."""
    config = protocol.frozen()
    table = pd.read_parquet(PREDICTIONS)
    protocol.log_test_run(config, reason)
    spans = {
        "validation": (protocol.VALIDATION[0], protocol.VALIDATION[1]),
        "test": protocol.TEST,
    }
    body: dict[str, Any] = {"config": protocol.fingerprint(config)}
    for label, (first, stop) in spans.items():
        p = period(table, SYSTEM, first, stop)
        body[label] = {"first": str(first), "stop": str(stop), **evaluate.report(p)}
    first, stop = protocol.TEST
    body["zones"] = zone_report(table, first, stop)
    against_native = period(table, SYSTEM, first, stop, truth="native")
    body["against_native_load"] = {
        "overall": evaluate.point_scores(against_native),
        "year": {
            str(y): evaluate.point_scores(against_native.rows(against_native.years == y))
            for y in sorted(set(against_native.years))
        },
    }
    write_json(paths.RESULTS / "backtest.json", body)


# --- Ablations -----------------------------------------------------------------------------------


def observed_weather(whole: Panel) -> Panel:
    """The same panel with temperature, dew point and wind as later measured.

    Impossible to use in practice: it exists to show how much error the weather forecast causes.
    Cloud stays as forecast, because stations do not measure it in comparable units.
    """
    air = dict(whole.weather)
    for variable in ("tmp", "dpt", "wsp"):
        zones = {}
        for zone in ZONES:
            members = []
            for station in STATIONS[zone]:
                files = sorted((paths.RAW / "ghcnh").glob(f"{station}_*.csv.gz"))
                hourly = pd.concat([ghcnh.read(f) for f in files])[variable]
                hourly = hourly[~hourly.index.duplicated()].asfreq("h").interpolate(limit=3)
                # Hour h covers [h-1, h): average the readings at its two ends.
                members.append((hourly + hourly.shift(1)) / 2)
            mean = pd.concat(members, axis=1).mean(axis=1)
            zones[zone] = panel.to_grid(mean, whole.days)
        system = np.sum([zones[z] * ZONE_WEIGHT[z] for z in ZONES], axis=0)
        for key, seen in {**zones, SYSTEM: system}.items():
            for source in ("GFS", "NBS"):
                forecast = whole.weather[(source, variable, key)]
                air[(source, variable, key)] = np.where(np.isnan(seen), forecast, seen)
    return replace(whole, weather=air)


def without(whole: Panel, source: str) -> Panel:
    air = {k: np.full_like(v, np.nan) if k[0] == source else v for k, v in whole.weather.items()}
    return replace(whole, weather=air)


def overnight(tables: dataset.Tables, stop: date) -> Panel:
    """The panel as it would be with only the 00Z and 01Z bulletins."""
    early = tables.weather[tables.weather["run"].dt.hour <= 1]
    return panel.build(tables.load, early, protocol.PANEL_FROM, stop)


def bottom_up(whole: Panel, first: date, stop: date, config: Config) -> np.ndarray:
    """System median as the published model makes it: the sum of the eight zone medians, in MW."""
    out = backtest.run(whole, ZONES, first, stop, protocol.CHAIN_FROM, config, (0.5,))
    total: np.ndarray = np.sum([np.exp(out[z].quantiles[..., 0]) for z in ZONES], axis=0)
    return total


def direct(whole: Panel, first: date, stop: date, config: Config) -> np.ndarray:
    out = backtest.run(whole, [SYSTEM], first, stop, protocol.CHAIN_FROM, config, (0.5,))
    return np.exp(out[SYSTEM].quantiles[..., 0])


def never_retrained(whole: Panel, first: date, stop: date, config: Config) -> np.ndarray:
    """Fitted once, before the period starts, and left alone."""
    fold = backtest.month_folds(whole, first, stop)[0]
    stale = backtest.Fold(first, fold.train_stop, whole.slice(first, stop))
    total = np.zeros((len(whole.days), 24))
    for zone in ZONES:
        stage = backtest.prepare(whole, zone, protocol.CHAIN_FROM, stop, config, last_refit=first)
        total[stale.rows] += np.exp(backtest.boost_quantile(stage, stale, config, 0.5))
    return total


def ablate() -> None:
    """Rerun the test period with one part changed at a time.

    These explain the published model. None of them fed back into it.
    """
    config = protocol.frozen()
    table = pd.read_parquet(PREDICTIONS)
    tables = dataset.read()
    first, stop = protocol.TEST
    whole = full_panel(tables, stop)
    rows = whole.slice(first, stop)
    scored = period(table, SYSTEM, first, stop)

    def error(grid: np.ndarray) -> float:
        return round(metrics.mape(scored.actual, grid[rows]), 3)

    yearly = replace(config, boosting=replace(config.boosting, window_days=365))
    out = [
        {
            "name": "The model as published",
            "note": "Sum of eight zones, two weather sources, retrained monthly",
            "mape": round(metrics.mape(scored.actual, scored.points["model"]), 3),
        },
        {
            "name": "Perfect weather",
            "note": "Measured temperature, humidity and wind in place of the forecast. Impossible "
            "in practice: it shows how much of the error belongs to the weather forecast",
            "mape": error(bottom_up(observed_weather(whole), first, stop, config)),
        },
        {
            "name": "Weather 12 hours older",
            "note": "The overnight runs instead of the morning ones. A leak would show up as a "
            "cliff here; honest forecasts fade gradually",
            "mape": error(bottom_up(overnight(tables, stop), first, stop, config)),
        },
        {
            "name": "One model of the total",
            "note": "Average Texas weather instead of eight zones",
            "mape": error(direct(whole, first, stop, config)),
        },
        {
            "name": "GFS MOS only",
            "note": "Without the National Blend of Models",
            "mape": error(bottom_up(without(whole, "NBS"), first, stop, config)),
        },
        {
            "name": "No boosting",
            "note": "The hourly regression alone",
            "mape": round(metrics.mape(scored.actual, scored.points["regression"]), 3),
        },
        {
            "name": "One year of training data",
            "note": "Boosting window cut from the chosen length to 365 days",
            "mape": error(bottom_up(whole, first, stop, yearly)),
        },
        {
            "name": "Never retrained",
            "note": "Fitted once on data to December 2021 and left alone for five years",
            "mape": error(never_retrained(whole, first, stop, config)),
        },
    ]
    write_json(paths.RESULTS / "ablations.json", out)
