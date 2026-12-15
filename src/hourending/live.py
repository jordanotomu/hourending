"""The daily job: score what can be scored, then issue tomorrow's forecast.

Everything is an append-only JSON file named by delivery day under `live/`. A file that exists is
never rewritten, so running the job twice, or an hour late, cannot change the past:

    actuals/        operational load by zone, as first published
    weather/        the day-ahead bulletins a forecast used, already averaged to zones
    forecasts/      what was issued, when, from which inputs, and by which configuration
    reconstructed/  the same model run later for days nobody was issuing; kept apart, never scored
    operator/       ERCOT's 14:30 forecast for the same day
    scores/         both forecasts against the actual
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Final, Protocol, cast

import numpy as np
import pandas as pd

from hourending import backtest, clock, conformal, fetch, metrics, panel, paths, protocol, weather
from hourending.dataset import load_published
from hourending.fetch import SourceError
from hourending.models import FIRST_LAG, QUANTILES, Config
from hourending.panel import Panel
from hourending.sources import eia930, ercot_live, mos
from hourending.zones import ALL_STATIONS, SERIES, SYSTEM

LIVE: Final = paths.ROOT / "live"
HISTORY: Final = paths.ROOT / "history"


# --- Where the numbers come from -----------------------------------------------------------------


@dataclass(frozen=True)
class Table:
    """Hourly MW by series for one day, and where it came from."""

    values: pd.DataFrame
    source: str
    published: str | None


class Feed(Protocol):
    def actual(self, day: date) -> Table | None: ...

    def operator(self, day: date, issued_by: pd.Timestamp) -> Table | None: ...

    def bulletins(self, day: date) -> pd.DataFrame: ...


class NetworkFeed:
    """ERCOT first, EIA-930 if ERCOT refuses. Reports which one answered."""

    def __init__(self) -> None:
        self.http = fetch.client(timeout=60)
        self._pace = fetch.Pacer(0.5)
        self._weather_pace = fetch.Pacer(2)
        self._lists: dict[int, list[ercot_live.Document] | None] = {}

    def _documents(self, report: int) -> list[ercot_live.Document]:
        """ERCOT's list for a report, asked for once. Empty if ERCOT is not answering."""
        if report not in self._lists:
            try:
                self._lists[report] = ercot_live.documents(self.http, report, self._pace)
            except SourceError as exc:
                print(f"ERCOT refused report {report}, falling back to EIA-930: {exc}")
                self._lists[report] = None
        return self._lists[report] or []

    def actual(self, day: date) -> Table | None:
        hours = clock.day_hours(day)
        posted = day + timedelta(days=1)
        for doc in self._documents(ercot_live.ACTUAL_BY_ZONE):
            if doc.published.tz_convert(clock.CENTRAL).date() != posted:
                continue
            try:
                table = ercot_live.fetch_table(self.http, doc, self._pace)
            except SourceError as exc:
                print(f"ERCOT document {doc.id} failed: {exc}")
                break
            if hours.isin(table.index).all():
                return Table(table.loc[hours, list(SERIES)], "ercot_np6_345", str(doc.published))
        try:
            table = eia930.recent_zones(
                self.http, hours[0].to_pydatetime(), hours[-1].to_pydatetime()
            )
        except SourceError as exc:
            print(f"EIA-930 has no zone load for {day}: {exc}")
            return None
        table = table.reindex(hours)
        if table.isna().any(axis=None):
            return None
        return Table(table[list(SERIES)], "eia930", None)

    def operator(self, day: date, issued_by: pd.Timestamp) -> Table | None:
        """ERCOT's newest forecast for `day` published at or before `issued_by`."""
        hours = clock.day_hours(day)
        for doc in self._documents(ercot_live.FORECAST_BY_ZONE):
            # The half-past issue is stamped a second or two late, never minutes.
            if doc.published > issued_by + pd.Timedelta(minutes=2):
                continue
            if doc.published < issued_by - pd.Timedelta(hours=3):
                break
            try:
                table = ercot_live.fetch_table(self.http, doc, self._pace)
            except SourceError as exc:
                print(f"ERCOT document {doc.id} failed: {exc}")
                break
            if hours.isin(table.index).all():
                return Table(table.loc[hours, list(SERIES)], "ercot_np3_561", str(doc.published))
        if issued_by != clock.deadline(day):
            return None  # EIA archives only the 14:30 issue
        try:
            system = eia930.recent_system(
                self.http, hours[0].to_pydatetime(), hours[-1].to_pydatetime()
            )
        except SourceError as exc:
            print(f"EIA-930 has no ERCOT forecast for {day}: {exc}")
            return None
        column = system.get("forecast", pd.Series(dtype="float64")).reindex(hours)
        if column.isna().any():
            return None
        return Table(column.to_frame(SYSTEM), "eia930", None)

    def bulletins(self, day: date) -> pd.DataFrame:
        """The newest complete morning run of each model from the day before delivery."""
        eve = day - timedelta(days=1)
        parts = []
        for model, cycles in (("GFS", (12, 6, 0)), ("NBS", (12, 13, 6, 7, 0, 1))):
            for cycle in cycles:
                run = datetime(eve.year, eve.month, eve.day, cycle, tzinfo=UTC)
                table = mos.fetch_run(self.http, model, run, ALL_STATIONS, self._weather_pace)
                if len(table) and table["station"].nunique() >= 0.8 * len(ALL_STATIONS):
                    parts.append(table)
                    break
                print(f"{model} {run:%Y-%m-%d %HZ} is not complete, trying an earlier run")
        if not parts:
            raise SourceError(f"no forecast weather for {day}")
        return pd.concat(parts, ignore_index=True)


# --- Append-only storage -------------------------------------------------------------------------


@dataclass(frozen=True)
class Ledger:
    root: Path = LIVE

    def path(self, kind: str, day: date) -> Path:
        return self.root / kind / f"{day}.json"

    def has(self, kind: str, day: date) -> bool:
        return self.path(kind, day).exists()

    def read(self, kind: str, day: date) -> dict[str, Any]:
        body: dict[str, Any] = json.loads(self.path(kind, day).read_text())
        return body

    def days(self, kind: str) -> list[date]:
        return sorted(date.fromisoformat(p.stem) for p in (self.root / kind).glob("*.json"))

    def write(self, kind: str, day: date, body: dict[str, Any]) -> None:
        """Create the file. An existing one is an error, not an update."""
        path = self.path(kind, day)
        path.parent.mkdir(parents=True, exist_ok=True)
        text = _compact(body)
        with path.open("x") as out:
            out.write(text)


def _compact(body: dict[str, Any]) -> str:
    """Readable JSON that keeps each list of hourly values on one line."""
    lists: list[str] = []

    def stash(value: Any) -> Any:
        if isinstance(value, list):
            lists.append(json.dumps(value))
            return f"@@{len(lists) - 1}@@"
        if isinstance(value, dict):
            return {k: stash(v) for k, v in value.items()}
        return value

    text = json.dumps(stash(body), indent=1)
    for i, line in enumerate(lists):
        text = text.replace(f'"@@{i}@@"', line, 1)
    return text + "\n"


def _cells(values: np.ndarray, digits: int | None = None) -> list[float | int | None]:
    """Plain numbers, whole when `digits` is None."""
    return [None if np.isnan(v) else round(float(v), digits) for v in values]


def _stamp(at: pd.Timestamp | datetime) -> str:
    return pd.Timestamp(at).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


# --- Assembling the panel ------------------------------------------------------------------------


def read_history(root: Path = HISTORY) -> tuple[Panel, pd.DataFrame]:
    """The committed training panel and recent raw quantiles for calibration."""
    return (
        panel.from_table(pd.read_parquet(root / "panel.parquet")),
        pd.read_parquet(root / "quantiles.parquet"),
    )


def weather_record(day: date, bulletins: pd.DataFrame) -> dict[str, Any]:
    """Zone weather for one delivery day in the panel's units, ready to store."""
    chosen = weather.latest_runs(bulletins, [day])
    ahead = weather.day_ahead(bulletins, [day])
    return {
        "day": str(day),
        "published": _stamp(ahead.published.iloc[0]),
        "runs": {
            str(model): _stamp(rows["run"].max())
            for model, rows in chosen.groupby("model", observed=True)
        },
        "stations": int(chosen["station"].nunique()),
        "hourly": {
            ":".join(str(part) for part in key): _cells(
                panel.to_grid(ahead.values[key], [day])[0], 1
            )
            for key in ahead.values.columns
        },
    }


def live_panel(ledger: Ledger, history: Panel, stop: date) -> Panel:
    """History extended with stored actuals and bulletins up to, not including, `stop`."""
    first = history.days[-1] + timedelta(days=1)
    days = panel.date_range(first, stop)
    if not days:
        return history
    empty = np.full((len(days), 24), np.nan)
    load = {name: empty.copy() for name in history.load}
    air = {key: empty.copy() for key in history.weather}
    published = []
    for i, day in enumerate(days):
        if ledger.has("actuals", day):
            table = frame(ledger.read("actuals", day))
            for name in load:
                load[name][i] = np.round(panel.to_grid(table[name], [day])[0])
        if ledger.has("weather", day):
            stored = ledger.read("weather", day)
            published.append(pd.Timestamp(stored["published"]))
            for key in air:
                air[key][i] = np.array(stored["hourly"][":".join(key)], dtype=float)
        else:
            published.append(pd.NaT)
    recent = Panel(
        days=days,
        load=load,
        load_published=pd.DatetimeIndex([load_published(d) for d in days]),
        weather=air,
        weather_published=pd.DatetimeIndex(pd.to_datetime(pd.Series(published), utc=True)),
    )
    return panel.join(history, recent)


def record(table: Table, day: date) -> dict[str, Any]:
    return {
        "day": str(day),
        "source": table.source,
        "published": table.published,
        "hours": [_stamp(h) for h in table.values.index],
        "mw": {str(name): _cells(table.values[name].to_numpy()) for name in table.values},
    }


def frame(stored: dict[str, Any]) -> pd.DataFrame:
    index = pd.DatetimeIndex(pd.to_datetime(stored["hours"], utc=True), name="hour")
    return pd.DataFrame(stored["mw"], index=index, dtype="float64")


# --- The two halves of the job -------------------------------------------------------------------


def collect(ledger: Ledger, feed: Feed, first: date, now: pd.Timestamp) -> None:
    """Store every finished day's actuals and ERCOT's 14:30 forecast that is not stored yet."""
    today = now.tz_convert(clock.CENTRAL).date()
    for day in panel.date_range(first, today):
        if not ledger.has("actuals", day):
            table = feed.actual(day)
            if table is not None:
                ledger.write("actuals", day, record(table, day))
    for day in panel.date_range(first, today + timedelta(days=2)):
        # Asking before 14:30 would file an earlier issue as the final one.
        out = now >= clock.deadline(day) + pd.Timedelta(minutes=10)
        if out and not ledger.has("operator", day):
            table = feed.operator(day, clock.deadline(day))
            if table is not None:
                ledger.write("operator", day, record(table, day))


def score_day(
    forecast: dict[str, Any], actual: pd.DataFrame, operator: pd.DataFrame, week_ago: pd.Series
) -> dict[str, Any]:
    """Errors of both forecasts for one day, per series."""
    out: dict[str, Any] = {}
    for name in SERIES:
        ours = forecast["series"][name]
        y = actual[name].to_numpy()
        p50 = np.array(ours["p50"], dtype=float)
        entry: dict[str, Any] = {
            "model": {
                "mape": round(metrics.mape(y, p50), 3),
                "mae": round(metrics.mae(y, p50), 1),
                "bias": round(metrics.bias(y, p50), 1),
            },
            "inside80": int(((y >= np.array(ours["p10"])) & (y <= np.array(ours["p90"]))).sum()),
            "inside95": int(((y >= np.array(ours["p2_5"])) & (y <= np.array(ours["p97_5"]))).sum()),
            "hours": len(y),
        }
        if name in operator:
            theirs = operator[name].to_numpy()
            entry["ercot"] = {
                "mape": round(metrics.mape(y, theirs), 3),
                "mae": round(metrics.mae(y, theirs), 1),
                "bias": round(metrics.bias(y, theirs), 1),
            }
        if name == SYSTEM and week_ago.notna().all():
            entry["week_ago"] = {"mape": round(metrics.mape(y, week_ago.to_numpy()), 3)}
        out[name] = entry
    return out


def score(ledger: Ledger, history: Panel, now: pd.Timestamp) -> list[date]:
    """Score every issued day that has both an actual and ERCOT's forecast."""
    done = []
    for day in ledger.days("forecasts"):
        ready = ledger.has("actuals", day) and ledger.has("operator", day)
        if ledger.has("scores", day) or not ready:
            continue
        forecast, actual = ledger.read("forecasts", day), ledger.read("actuals", day)
        back = day - timedelta(days=7)
        whole = live_panel(ledger, history, day + timedelta(days=1))
        at = whole.position(back)
        week_ago = panel.from_grid(whole.load[SYSTEM][at : at + 1], [back])
        week_ago = week_ago.set_axis(week_ago.index + pd.Timedelta(days=7))
        aligned = week_ago.reindex(clock.day_hours(day)).ffill().bfill()
        result = score_day(forecast, frame(actual), frame(ledger.read("operator", day)), aligned)
        ledger.write(
            "scores",
            day,
            {
                "day": str(day),
                "scored_at": _stamp(now),
                "late": forecast["late"],
                "actual_source": actual["source"],
                "series": result,
            },
        )
        done.append(day)
    return done


def quantile_name(q: float) -> str:
    return "p" + f"{q * 100:g}".replace(".", "_")


def quantile_table(
    whole: Panel, out: dict[str, backtest.SeriesForecast], first: date, stop: date
) -> pd.DataFrame:
    """Raw log quantiles as a flat table: the form `history/quantiles.parquet` is kept in."""
    rows = whole.slice(first, stop)
    parts = []
    for name, result in out.items():
        values = result.quantiles[rows].reshape(-1, len(QUANTILES)).round(5)
        part = pd.DataFrame(values, columns=[quantile_name(q) for q in QUANTILES])
        part.insert(0, "hour", np.tile(np.arange(1, 25), rows.stop - rows.start))
        part.insert(0, "day", np.repeat(np.array(whole.days[rows], dtype=object), 24))
        part.insert(0, "series", name)
        parts.append(part)
    return pd.concat(parts, ignore_index=True)


def _stored_quantiles(ledger: Ledger, table: pd.DataFrame, whole: Panel, name: str) -> np.ndarray:
    """Raw log quantiles already forecast for each panel day; missing where none were."""
    out = np.full((len(whole.days), 24, len(QUANTILES)), np.nan)
    rows = table[table["series"] == name]
    position = {d: i for i, d in enumerate(whole.days)}
    for key, group in rows.groupby("day", sort=False):
        at = position.get(cast(date, key))
        if at is not None:
            out[at] = group.sort_values("hour")[[quantile_name(q) for q in QUANTILES]].to_numpy()
    for kind in ("reconstructed", "forecasts"):
        for day in ledger.days(kind):
            if day in position:
                raw = ledger.read(kind, day)["raw_log"][name]
                out[position[day]] = np.array([raw[quantile_name(q)] for q in QUANTILES]).T
    return out


def make_forecasts(
    ledger: Ledger,
    history: Panel,
    quantiles: pd.DataFrame,
    days: list[date],
    config: Config,
    chain_from: date = protocol.CHAIN_FROM,
    jobs: int = -1,
) -> dict[date, dict[str, Any]]:
    """Calibrated MW and raw log quantiles for `days`, all in one month, by the backtest's code."""
    month = days[0].replace(day=1)
    if any(d.replace(day=1) != month for d in days):
        raise ValueError("days from different months need different models")
    stop = days[-1] + timedelta(days=1)
    whole = live_panel(ledger, history, stop)
    # Even for a single day, training ends where the backtest would have ended it for the month.
    train_stop = whole.position(month) - FIRST_LAG + 1
    rows = whole.slice(days[0], stop)
    fold = backtest.Fold(month, train_stop, rows)
    fitted = backtest.fit_folds(whole, SERIES, [fold], chain_from, stop, config, QUANTILES, jobs)

    out: dict[date, dict[str, Any]] = {d: {"series": {}, "raw_log": {}} for d in days}
    for name in SERIES:
        raw = _stored_quantiles(ledger, quantiles, whole, name)
        raw[rows] = fitted[name].quantiles[rows]
        actual = backtest.log_load(whole, name)
        fixed = conformal.calibrate(raw, actual, rows, config.calibration)
        for day, body in out.items():
            at = whole.position(day)
            hours = np.asarray(clock.central_hour(clock.day_hours(day))) - 1
            mw, log = fixed[at - rows.start], raw[at]
            body["series"][name] = {
                quantile_name(q): _cells(np.exp(mw[hours, j])) for j, q in enumerate(QUANTILES)
            }
            body["raw_log"][name] = {
                quantile_name(q): _cells(log[:, j], 5) for j, q in enumerate(QUANTILES)
            }
    for day, body in out.items():
        if any(v is None for s in body["series"].values() for q in s.values() for v in q):
            raise SourceError(f"the inputs for {day} are incomplete, so no forecast can be made")
    return out


def fill_gaps(
    ledger: Ledger,
    history: Panel,
    quantiles: pd.DataFrame,
    day: date,
    now: pd.Timestamp,
    config: Config,
    **options: Any,
) -> list[date]:
    """Reconstruct every day before `day` that was never issued.

    Calibration looks at recent forecasts against recent actuals, so a day the job missed would
    leave a hole. These are marked as reconstructed and are never scored.
    """
    missing = [
        d
        for d in panel.date_range(history.days[-1] + timedelta(days=1), day)
        if not ledger.has("forecasts", d) and not ledger.has("reconstructed", d)
    ]
    for month in sorted({d.replace(day=1) for d in missing}):
        days = [d for d in missing if d.replace(day=1) == month]
        made = make_forecasts(ledger, history, quantiles, days, config, **options)
        for d, body in made.items():
            ledger.write(
                "reconstructed",
                d,
                {
                    "day": str(d),
                    "made_at": _stamp(now),
                    "config": protocol.fingerprint(config),
                    "hours": [_stamp(h) for h in clock.day_hours(d)],
                    **body,
                },
            )
    return missing


def issue(
    ledger: Ledger,
    feed: Feed,
    history: Panel,
    quantiles: pd.DataFrame,
    now: pd.Timestamp,
    config: Config,
    **options: Any,
) -> date | None:
    """Issue tomorrow's forecast unless it already exists. Returns the day issued."""
    day = now.tz_convert(clock.CENTRAL).date() + timedelta(days=1)
    if ledger.has("forecasts", day):
        print(f"{day}: already issued, leaving it alone")
        return None
    # The archive keeps every bulletin as issued, so a day missed by the job can still be given
    # exactly the weather it would have had.
    for needed in panel.date_range(history.days[-1] + timedelta(days=1), day + timedelta(days=1)):
        if not ledger.has("weather", needed):
            ledger.write("weather", needed, weather_record(needed, feed.bulletins(needed)))
    fill_gaps(ledger, history, quantiles, day, now, config, **options)

    body = make_forecasts(ledger, history, quantiles, [day], config, **options)[day]
    inputs = ledger.read("weather", day)
    loads = [d for d in ledger.days("actuals") if d <= day - timedelta(days=FIRST_LAG)]
    last_load = max(loads, default=history.days[-1])
    at_issue = feed.operator(day, now)
    due = clock.deadline(day)
    ledger.write(
        "forecasts",
        day,
        {
            "day": str(day),
            "issued_at": _stamp(now),
            "deadline": _stamp(due),
            "late": bool(now > due),
            "config": protocol.fingerprint(config),
            "inputs": {
                "load_through": str(last_load),
                "load_source": ledger.read("actuals", last_load)["source"] if loads else "history",
                "weather_runs": inputs["runs"],
                "weather_stations": inputs["stations"],
            },
            "ercot_at_issue": {
                "published": at_issue.published,
                "mw": _cells(at_issue.values[SYSTEM].to_numpy()),
            }
            if at_issue
            else None,
            "hours": [_stamp(h) for h in clock.day_hours(day)],
            **body,
        },
    )
    return day


def run(
    ledger: Ledger,
    feed: Feed,
    history: Panel,
    quantiles: pd.DataFrame,
    now: pd.Timestamp,
    config: Config,
    **options: Any,
) -> dict[str, Any]:
    """One pass of the daily job. Safe to repeat."""
    collect(ledger, feed, history.days[-1] + timedelta(days=1), now)
    scored = score(ledger, history, now)
    issued = issue(ledger, feed, history, quantiles, now, config, **options)
    return {"issued": issued, "scored": scored}
