"""Writes the site's data files.

`static` covers the backtest, which changes only when the study is rerun; its output is committed.
`daily` covers everything the job touches, and is regenerated on every build from `live/`.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Final

import numpy as np
import pandas as pd

from hourending import clock, evaluate, panel, paths, protocol, study
from hourending.live import Ledger, frame, quantile_name
from hourending.models import QUANTILES
from hourending.zones import SERIES, SYSTEM

DATA: Final = paths.ROOT / "site" / "public" / "data"
BANDS: Final = tuple(quantile_name(q) for q in QUANTILES)


def _write(path: Path, body: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body, separators=(",", ":")) + "\n")


def _hundredths(mw: pd.Series) -> list[int | None]:
    """GW times 100, as integers: small files, and as precise as a chart can show."""
    return [None if pd.isna(v) else round(float(v) / 10) for v in mw]


def _iso(at: pd.Timestamp) -> str:
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")


def _hourly(rows: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    """Predictions for one series as an hourly UTC table."""
    days = list(rows["day"].iloc[::24])
    return pd.DataFrame(
        {c: panel.from_grid(rows[c].to_numpy(dtype=float).reshape(-1, 24), days) for c in columns}
    )


def _strip_file(table: pd.DataFrame) -> dict[str, Any]:
    body: dict[str, Any] = {"start": _iso(table.index[0])}
    for column, name in {"actual": "actual", **{b: b for b in BANDS}, "ercot": "ercot"}.items():
        body[name] = _hundredths(table[column])
    return body


def _by_month(table: pd.DataFrame) -> dict[str, pd.DataFrame]:
    starts = pd.DatetimeIndex(table.index) - pd.Timedelta(hours=1)
    return dict(iter(table.groupby(starts.tz_convert(clock.CENTRAL).strftime("%Y-%m"))))


def static(folder: Path = DATA) -> None:
    predictions = pd.read_parquet(study.PREDICTIONS)
    system = predictions[predictions["series"] == SYSTEM]
    first, stop = protocol.TEST
    columns = ["actual", *BANDS, "ercot"]

    test = _hourly(system[(system["day"] >= first) & (system["day"] < stop)], columns)
    months = []
    for month, table in _by_month(test).items():
        _write(folder / "strip" / f"{month}-backtest.json", _strip_file(table))
        months.append(
            {"month": month, "start": _iso(table.index[0]), "hours": len(table), "kind": "backtest"}
        )
    _write(folder / "strip" / "backtest-index.json", months)

    uri_first, uri_stop = date(2021, 2, 10), date(2021, 2, 23)
    uri = _hourly(
        system[(system["day"] >= uri_first) & (system["day"] < uri_stop)],
        [*columns, "temperature"],
    )
    body: dict[str, Any] = {"start": _iso(uri.index[0])}
    for column in columns:
        body[column] = [None if pd.isna(v) else round(float(v) / 1000, 2) for v in uri[column]]
    body["temperature"] = [round(float(v), 1) for v in uri["temperature"]]
    _write(folder / "uri.json", body)

    results = json.loads((paths.RESULTS / "backtest.json").read_text())
    p = study.period(predictions, SYSTEM, first, stop)
    ours, theirs = evaluate.daily_loss(p, "model"), evaluate.daily_loss(p, "ercot")
    months_of = np.array([f"{d:%Y-%m}" for d in p.days])
    results["monthly"] = [
        {
            "month": m,
            "model": round(float(np.nanmean(ours[months_of == m])), 3),
            "ercot": round(float(np.nanmean(theirs[months_of == m])), 3),
        }
        for m in sorted(set(months_of))
    ]
    worst = np.argsort(np.nan_to_num(ours))[::-1][:10]
    results["worst"] = [
        {
            "day": str(p.days[i]),
            "model": round(float(ours[i]), 2),
            "ercot": round(float(theirs[i]), 2),
        }
        for i in worst
    ]
    _write(folder / "backtest.json", results)
    _write(folder / "ablations.json", json.loads((paths.RESULTS / "ablations.json").read_text()))


def _ledger_hours(ledger: Ledger, days: list[date], kind: str) -> pd.DataFrame:
    """Forecast, actual and ERCOT for `days`, with gaps where a file does not exist."""
    parts = []
    for day in days:
        hours = clock.day_hours(day)
        table = pd.DataFrame(np.nan, index=hours, columns=["actual", *BANDS, "ercot"])
        if ledger.has(kind, day):
            stored = ledger.read(kind, day)["series"][SYSTEM]
            for band in BANDS:
                table[band] = np.array(stored[band], dtype=float)
        if ledger.has("actuals", day):
            table["actual"] = frame(ledger.read("actuals", day))[SYSTEM]
        if ledger.has("operator", day):
            table["ercot"] = frame(ledger.read("operator", day))[SYSTEM]
        elif ledger.has(kind, day):
            early = ledger.read(kind, day).get("ercot_at_issue")
            if early:
                table["ercot"] = np.array(early["mw"], dtype=float)
        parts.append(table)
    return pd.concat(parts)


def daily(ledger: Ledger | None = None, folder: Path = DATA) -> None:
    ledger = ledger or Ledger()
    issued = ledger.days("forecasts")
    if not issued:
        raise RuntimeError("nothing has been issued yet: run `hourending daily` first")
    newest = issued[-1]
    months = json.loads((folder / "strip" / "backtest-index.json").read_text())
    for old in (folder / "strip").glob("*-live.json"):
        old.unlink()
    for old in (folder / "strip").glob("*-reconstructed.json"):
        old.unlink()

    after = max(protocol.TEST[1], min(issued + ledger.days("reconstructed")))
    spans = (
        ("reconstructed", "reconstructed", panel.date_range(after, issued[0])),
        ("live", "forecasts", panel.date_range(issued[0], newest + timedelta(days=1))),
    )
    for label, kind, days in spans:
        if not days:
            continue
        for month, table in _by_month(_ledger_hours(ledger, days, kind)).items():
            _write(folder / "strip" / f"{month}-{label}.json", _strip_file(table))
            months.append(
                {"month": month, "start": _iso(table.index[0]), "hours": len(table), "kind": label}
            )

    latest = ledger.read("forecasts", newest)
    actual_days = ledger.days("actuals")
    _write(
        folder / "strip" / "index.json",
        {
            "months": months,
            "observedThrough": _iso(clock.day_hours(actual_days[-1])[-1]),
            "issue": {
                "at": latest["issued_at"], "day": latest["day"], "late": latest["late"],
            },
        },
    )  # fmt: skip
    _write(folder / "tomorrow.json", _tomorrow(ledger, latest, newest))
    _write(folder / "record.json", _record(ledger, issued))


def _tomorrow(ledger: Ledger, latest: dict[str, Any], day: date) -> dict[str, Any]:
    recent = panel.date_range(day - timedelta(days=3), day)
    hours = pd.DatetimeIndex([h for d in recent for h in clock.day_hours(d)])
    seen = pd.DataFrame(np.nan, index=hours, columns=list(SERIES))
    for d in recent:
        if ledger.has("actuals", d):
            table = frame(ledger.read("actuals", d))
            seen.loc[table.index, list(SERIES)] = table[list(SERIES)]
    return {
        "day": latest["day"],
        "issuedAt": latest["issued_at"],
        "deadline": latest["deadline"],
        "late": latest["late"],
        "loadThrough": latest["inputs"]["load_through"],
        "loadSource": latest["inputs"]["load_source"],
        "weatherRuns": latest["inputs"]["weather_runs"],
        "hours": latest["hours"],
        "series": latest["series"],
        "ercot": latest["ercot_at_issue"],
        "recentStart": _iso(hours[0]),
        "recent": {s: [None if pd.isna(v) else round(float(v)) for v in seen[s]] for s in SERIES},
    }


def _record(ledger: Ledger, issued: list[date]) -> dict[str, Any]:
    days = []
    for day in ledger.days("scores"):
        stored = ledger.read("scores", day)
        s = stored["series"][SYSTEM]
        days.append(
            {
                "day": str(day),
                "late": stored["late"],
                "model": s["model"],
                "ercot": s.get("ercot"),
                "weekAgo": s["week_ago"]["mape"] if "week_ago" in s else None,
                "inside80": s["inside80"],
                "inside95": s["inside95"],
                "hours": s["hours"],
            }
        )
    return {
        "began": str(issued[0]),
        "days": days,
        "issuedNotScored": [str(d) for d in issued if not ledger.has("scores", d)],
    }
