"""A small synthetic Texas: smooth weather, load that responds to it, real publication times."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from hourending import clock
from hourending.sources.mos import PUBLICATION_LAG
from hourending.zones import ALL_STATIONS, SYSTEM, ZONES

FIRST, STOP = date(2022, 11, 1), date(2024, 4, 1)


@pytest.fixture(scope="session")
def world() -> tuple[pd.DataFrame, pd.DataFrame]:
    """(load, weather bulletins) in exactly the processed-table format."""
    rng = np.random.default_rng(0)
    hours = clock.span_hours(FIRST, STOP)
    t = np.arange(len(hours))
    temperature = (
        65
        + 20 * np.sin(2 * np.pi * (t / 8766 - 0.3))
        + 9 * np.sin(2 * np.pi * (t - 15) / 24)
        + np.convolve(rng.normal(0, 4, len(t)), np.ones(72) / np.sqrt(72), "same")
    )
    shape = 1 + 0.12 * np.sin(2 * np.pi * (np.asarray(clock.central_hour(hours)) - 11) / 24)
    response = 1 + 0.012 * np.maximum(temperature - 65, 0) + 0.008 * np.maximum(55 - temperature, 0)
    load = pd.DataFrame(index=hours.rename("hour"))
    for i, zone in enumerate(ZONES):
        load[zone] = (2000 + 900 * i) * shape * response * np.exp(rng.normal(0, 0.01, len(t)))
    load[SYSTEM] = load[list(ZONES)].sum(axis=1)

    truth = pd.Series(temperature, index=hours)
    rows = []
    for day in pd.date_range(pd.Timestamp(FIRST) - pd.Timedelta(days=1), STOP, tz="UTC"):
        for model, cycles in (("GFS", (0, 12)), ("NBS", (1, 13))):
            for cycle in cycles:
                run = day + pd.Timedelta(hours=cycle)
                first_step = (run + pd.Timedelta(hours=6)).ceil("3h")
                valid = pd.date_range(first_step, run + pd.Timedelta(hours=54), freq="3h")
                tmp = truth.reindex(valid).to_numpy() + rng.normal(0, 1.5, len(valid))
                for station in ALL_STATIONS:
                    rows.append(
                        pd.DataFrame(
                            {
                                "station": station,
                                "model": model,
                                "run": run,
                                "valid": valid,
                                "tmp": tmp,
                                "dpt": tmp - 12,
                                "wsp": 8.0,
                                "sky": 40.0,
                                "published": run + PUBLICATION_LAG[model],
                            }
                        )
                    )
    weather = pd.concat(rows, ignore_index=True).dropna(subset=["tmp"])
    return load, weather
