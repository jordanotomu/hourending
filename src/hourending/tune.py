"""Model choice on validation data: every trial that was run, with its result.

Each trial changes one thing about a starting point and is scored on 2019 to 2021 only. Results go
to results/validation.json, including the ones that did not help. `docs/EXPERIMENTS.md` explains
what was decided from them.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from typing import Any, Final

import numpy as np
import pandas as pd
from joblib import Parallel, delayed

from hourending import (
    backtest,
    conformal,
    dataset,
    evaluate,
    metrics,
    models,
    panel,
    paths,
    protocol,
    study,
)
from hourending.backtest import Stage
from hourending.models import BoostingConfig, CalibrationConfig, Config, RegressionConfig
from hourending.panel import Panel
from hourending.zones import SYSTEM, ZONES

OUTPUT: Final = paths.RESULTS / "validation.json"

START: Final = Config()


@dataclass(frozen=True)
class Trial:
    name: str
    group: str
    config: Config = START
    kind: str = "zones"  # "zones", "direct", "pair" or "morning"


def regression(**change: Any) -> Config:
    return replace(START, regression=replace(RegressionConfig(), **change))


def boosting(**change: Any) -> Config:
    return replace(START, boosting=replace(BoostingConfig(), **change))


TRIALS: Final = (
    Trial("starting point", "start"),
    Trial("one model of the system total", "structure", kind="direct"),
    Trial("weather: GFS MOS only in the regression", "weather", regression(weather="gfs")),
    Trial("weather: National Blend only in the regression", "weather", regression(weather="nbs")),
    Trial("recent level over 2 days", "level", boosting(level_days=2)),
    Trial("recent level over 3 days", "level", boosting(level_days=3)),
    Trial("recent level over 4 days", "level", boosting(level_days=4)),
    Trial("recent level over 14 days", "level", boosting(level_days=14)),
    Trial("boosting window 3 years", "boosting", boosting(window_days=1096)),
    Trial("boosting window 6 years", "boosting", boosting(window_days=2191)),
    Trial("boosting half-life 1 year", "boosting", boosting(half_life_days=365)),
    Trial("800 trees", "boosting", boosting(iterations=800)),
    Trial("40 leaves", "boosting", boosting(leaves=40)),
    Trial("min leaf 80", "boosting", boosting(min_leaf=80)),
    Trial("60% of features per split", "boosting", boosting(max_features=0.6)),
    Trial("regression window 3 years", "regression", regression(window_days=1096)),
    Trial("regression half-life 1 year", "regression", regression(half_life_days=365)),
    Trial("ridge penalty 5", "regression", regression(ridge=5.0)),
    Trial("recent level over 1 day", "level", boosting(level_days=1)),
    Trial("trees on 2-day and 7-day levels, averaged", "level", boosting(level_days=2), "pair"),
    Trial("plus this morning's load, hours 1 to 10", "not used", kind="morning"),
)


@dataclass(frozen=True)
class Bench:
    """Validation data and nothing later: the panel itself ends with 2021."""

    whole: Panel
    rows: slice
    actual: np.ndarray
    years: np.ndarray
    tables: dataset.Tables


def bench() -> Bench:
    first, stop = protocol.VALIDATION
    protocol.require_validation(stop)
    tables = dataset.read()
    whole = study.full_panel(tables, stop)
    rows = whole.slice(first, stop)
    years = np.array([d.year for d in whole.days[rows]])
    return Bench(whole, rows, whole.load[SYSTEM][rows], years, tables)


def result(b: Bench, forecast: np.ndarray) -> dict[str, float]:
    out = {"mape": round(metrics.mape(b.actual, forecast), 3)}
    for year in sorted(set(b.years)):
        pick = b.years == year
        out[str(year)] = round(metrics.mape(b.actual[pick], forecast[pick]), 3)
    return out


def with_morning(b: Bench, stages: dict[str, Stage]) -> dict[str, Stage]:
    """Add how the system's first ten hours today ran against the zones' regressions.

    EIA-930 shows each hour about an hour and a half after it ends, so at midday this would be
    available. Its archive does not say when each value was first shown, so it cannot pass the
    guard, and the number is here only to price what is being given up.
    """
    demand = panel.to_grid(b.tables.operator["demand_adjusted"], b.whole.days)
    demand[dataset.is_uri(pd.Index(b.whole.days))] = np.nan
    total = np.sum([np.exp(stages[z].base) for z in ZONES], axis=0)
    early = np.full_like(demand, np.nan)
    early[:, :10] = np.log(demand[:, :10]) - np.log(total[:, :10])
    today = panel.lag(models.day_mean(early), 1)
    usual = models.day_mean(panel.mean_of_lags(early, 2, 8))
    before = panel.lag(models.day_mean(early), 2)
    extra = np.stack([today - usual, today - before], axis=-1)
    return {
        z: replace(s, features=np.concatenate([s.features, extra], axis=-1))
        for z, s in stages.items()
    }


def median_grids(
    b: Bench, config: Config, names: list[str], morning: bool = False
) -> tuple[dict[str, np.ndarray], np.ndarray]:
    """Median forecast of each series over validation, and the regression's total, in MW."""
    first, stop = protocol.VALIDATION
    stages = {s: backtest.prepare(b.whole, s, protocol.CHAIN_FROM, stop, config) for s in names}
    if morning:
        stages = with_morning(b, stages)
    keys = [(s, f) for s in names for f in backtest.month_folds(b.whole, first, stop)]
    fitted = Parallel(n_jobs=-1)(
        delayed(backtest.boost_quantile)(stages[s], f, config, 0.5) for s, f in keys
    )
    grids = {s: np.full(b.whole.load[SYSTEM].shape, np.nan) for s in names}
    for (s, fold), values in zip(keys, fitted, strict=True):
        grids[s][fold.rows] = np.exp(values)
    plain = np.sum([np.exp(stages[s].base + stages[s].level)[b.rows] for s in names], axis=0)
    return grids, plain


def run_trial(b: Bench, trial: Trial) -> dict[str, Any]:
    began = time.monotonic()
    names = [SYSTEM] if trial.kind == "direct" else list(ZONES)
    grids, plain = median_grids(b, trial.config, names, morning=trial.kind == "morning")
    if trial.kind == "pair":
        other, _ = median_grids(b, START, names)
        grids = {s: (grids[s] + other[s]) / 2 for s in names}
    boosted = np.sum([grids[s][b.rows] for s in names], axis=0)
    return {
        "name": trial.name,
        "group": trial.group,
        "kind": trial.kind,
        "config": asdict(trial.config),
        "regression": result(b, plain),
        "model": result(b, boosted),
        "zones": {
            s: round(metrics.mape(b.whole.load[s][b.rows], grids[s][b.rows]), 3) for s in names
        },
        "seconds": round(time.monotonic() - began),
    }


def references(b: Bench) -> dict[str, dict[str, float]]:
    first, stop = protocol.VALIDATION
    vanilla = backtest.vanilla(b.whole, SYSTEM, first, stop, study.VANILLA_WINDOW)
    return {
        "ercot": result(b, evaluate.operator_grid(b.tables.operator, b.whole)[b.rows]),
        "naive": result(b, backtest.naive(b.whole, SYSTEM)[b.rows]),
        "vanilla": result(b, vanilla[b.rows]),
    }


def calibration_trials(b: Bench, config: Config) -> list[dict[str, Any]]:
    """Window lengths for the conformal step, judged on coverage and pinball loss."""
    first, stop = protocol.VALIDATION
    out = backtest.run(b.whole, [SYSTEM, *ZONES], first, stop, protocol.CHAIN_FROM, config)
    raw = out[SYSTEM].quantiles
    log_actual = backtest.log_load(b.whole, SYSTEM)
    # Score 2020 and 2021 only, so that every window is full from the first scored day.
    scored = slice(b.whole.position(first.replace(year=first.year + 1)), b.rows.stop)
    actual = b.whole.load[SYSTEM][scored]
    trials = []

    def add(name: str, bands: np.ndarray) -> None:
        p = evaluate.Period(b.whole.days[scored], actual.copy(), {}, np.exp(bands), np.zeros(1))
        trials.append({"name": name, **evaluate.interval_scores(p)})

    add("uncalibrated", raw[scored])
    for window in (45, 90, 120, 180, 365):
        for near in (1, 2):
            setting = CalibrationConfig(window, near)
            add(
                f"{window} days, {near} hour{'s' if near > 1 else ''} either side",
                conformal.calibrate(raw, log_actual, scored, setting),
            )
    return trials


def run(say: Callable[[str], None] = print) -> None:
    """Run every trial not already in the results file."""
    b = bench()
    body: dict[str, Any] = {"references": references(b), "trials": [], "calibration": []}
    if OUTPUT.exists():
        body = json.loads(OUTPUT.read_text())
    finished = {t["name"] for t in body["trials"]}
    for trial in TRIALS:
        if trial.name in finished:
            continue
        done = run_trial(b, trial)
        body["trials"].append(done)
        say(f"{done['name']}: {done['model']} (regression {done['regression']['mape']})")
        study.write_json(OUTPUT, body)


def settle(config: Config, name: str = "chosen together") -> None:
    """Check the chosen settings in combination, tune calibration on them, and freeze."""
    b = bench()
    body = json.loads(OUTPUT.read_text())
    body["trials"] = [t for t in body["trials"] if t["name"] != name]
    body["trials"].append(run_trial(b, Trial(name, "chosen", config)))
    body["calibration"] = calibration_trials(b, config)
    study.write_json(OUTPUT, body)
