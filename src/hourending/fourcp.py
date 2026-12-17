"""4CP: the chance that tomorrow holds this month's coincident peak.

ERCOT sets each large customer's transmission charge from its demand in four 15-minute intervals:
the single highest interval of ERCOT demand in each of June, July, August and September. Customers
who can cut load on those days save a year of charges, so what they need the day before is a
number: how likely is it that tomorrow contains this month's peak?

The answer here is a simulation, made at the same 14:30 deadline as the forecast and from nothing
published after it:

- **Tomorrow and today.** The model's forecast peak for each, times an error drawn from its own
  past summer forecasts. The errors are drawn in pairs of consecutive days, so a run of misses
  (a heat wave arriving early) stays together.
- **The rest of the month.** Nobody has a forecast for it. It is filled with real paths: how the
  daily peak moved after the same weeks of each earlier year, starting on the same weekday, scaled
  to the level of the last published weeks of load. Hot spells persist, so each path is also
  moved by part of the gap between how unusual tomorrow looks and how unusual the path's own
  first day was (`anchor`: 0 ignores tomorrow, 1 scales the path to tomorrow's forecast).
- **Already behind us.** The highest daily peak of the month among days whose load was published
  by the deadline, which means up to two days ago.

The probability is the share of simulated months in which tomorrow beats every other day. Hourly
load stands in for ERCOT's 15-minute settlement intervals; how often the two agree is measured.
"""

from __future__ import annotations

import calendar
import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Any, Final

import numpy as np
import pandas as pd

from hourending import backtest, dataset, evaluate, live, panel, paths, protocol, study
from hourending.live import Ledger, frame
from hourending.sources import ercot_4cp
from hourending.zones import SYSTEM, ZONES

SEASON: Final = ercot_4cp.MONTHS
TRUTH: Final = paths.ROOT / "data" / "4cp.csv"
PEAKS: Final = live.HISTORY / "peaks.csv"
FROZEN: Final = paths.ROOT / "config" / "4cp.json"
TRIALS: Final = paths.RESULTS / "4cp_validation.json"
RESULTS: Final = paths.RESULTS / "4cp.json"
EARLY: Final = paths.PROCESSED / "early_summers.parquet"

#: The model's own forecasts start in 2015, so that summer only seeds the error history.
WARM_UP: Final = 2015
VALIDATION: Final = tuple(range(2016, 2022))
TEST: Final = tuple(range(2022, 2027))
THRESHOLDS: Final = (0.1, 0.2, 0.3)
#: Reliability bins, as edges of the forecast probability.
BINS: Final = (0.0, 0.02, 0.05, 0.1, 0.2, 0.3, 0.5, 1.0)


@dataclass(frozen=True)
class Settings:
    trailing_days: int
    analog_weeks: int
    anchor: float = 0.0
    draws: int = 4000


#: Every trial, in order of preference when two tie: no persistence first, shorter memory first.
GRID: Final = tuple(
    Settings(t, w, a) for a in (0.0, 0.5, 0.75, 1.0) for t in (7, 14) for w in (2, 4, 6)
)


def fingerprint(settings: Settings) -> str:
    text = json.dumps(asdict(settings), sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def freeze(settings: Settings, path: Path = FROZEN) -> None:
    body = {"fingerprint": fingerprint(settings), "settings": asdict(settings)}
    path.write_text(json.dumps(body, indent=2) + "\n")


def frozen(path: Path = FROZEN) -> Settings:
    if not path.exists():
        raise protocol.SealedError("no frozen 4CP settings: run `hourending fourcp tune` first")
    body = json.loads(path.read_text())
    settings = Settings(**body["settings"])
    if fingerprint(settings) != body["fingerprint"]:
        raise protocol.SealedError(f"{path.name} was edited by hand: fingerprint does not match")
    return settings


# --- Inputs --------------------------------------------------------------------------------------


def truth(path: Path = TRUTH) -> pd.DataFrame:
    """ERCOT's official 4CP interval for each summer month, indexed by "YYYY-MM"."""
    table = pd.read_csv(path, dtype={"month": str})
    table["day"] = pd.to_datetime(table["day"]).dt.date
    return table.set_index("month")


def write_truth(path: Path = TRUTH) -> pd.DataFrame:
    folder = paths.RAW / "fourcp"
    files = {
        y: folder / ("1996-2020.zip" if y < 2021 else f"{y}.xlsx")
        for y in range(ercot_4cp.FIRST_YEAR, max(ercot_4cp.REPORTS) + 1)
    }
    rows = [
        {
            "month": p.month,
            "day": str(p.day),
            "interval_end": f"{p.interval_end:%H:%M}",
            "hour_ending": p.hour_ending,
            "source": p.source,
        }
        for p in ercot_4cp.read(files)
    ]
    table = pd.DataFrame(rows)
    table.to_csv(path, index=False)
    return table


def _daily(grid: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Daily maximum and its hour ending (1 to 24) from a (days, 24) grid; missing stays missing."""
    filled = np.where(np.isnan(grid), -np.inf, grid)
    peak = filled.max(axis=1)
    hour = filled.argmax(axis=1) + 1.0
    empty = ~np.isfinite(peak)
    return np.where(empty, np.nan, peak), np.where(empty, np.nan, hour)


def early_summers() -> None:
    """The published model's system median for the summers of 2015 to 2018.

    The backtest starts in 2019. Choosing 4CP settings on 2016 to 2021 needs the same model's
    forecasts for earlier summers, made the same way: monthly refits, nothing after each deadline,
    the system centred on the sum of its zones.
    """
    config = protocol.frozen()
    stop = protocol.VALIDATION[0]
    protocol.require_validation(stop)
    whole = study.full_panel(dataset.read(), stop)
    folds = [
        fold
        for year in range(WARM_UP, stop.year)
        for fold in backtest.month_folds(whole, date(year, 5, 31), date(year, 10, 1))
    ]
    out = backtest.fit_folds(whole, ZONES, folds, protocol.CHAIN_FROM, stop, config, (0.5,))
    total = np.sum([np.exp(out[z].quantiles[..., 0]) for z in ZONES], axis=0)
    days = [d for f in folds for d in whole.days[f.rows]]
    rows = np.concatenate([np.arange(len(whole.days))[f.rows] for f in folds])
    table = pd.DataFrame(total[rows], columns=[str(h) for h in range(1, 25)])
    table.insert(0, "day", days)
    EARLY.parent.mkdir(parents=True, exist_ok=True)
    table.to_parquet(EARLY, index=False)


def write_peaks(path: Path = PEAKS) -> pd.DataFrame:
    """Daily peaks of the actual, the model and ERCOT's 14:30 forecast: what the 4CP study needs.

    Small enough to commit, so the daily job and anyone checking the numbers can use it without
    the raw downloads.
    """
    tables = dataset.read()
    whole = study.full_panel(tables, protocol.TEST[1])
    days = whole.days
    model = np.full((len(days), 24), np.nan)
    early = pd.read_parquet(EARLY)
    for day, values in zip(early["day"], early.drop(columns="day").to_numpy(), strict=True):
        model[whole.position(day)] = values
    table = pd.read_parquet(study.PREDICTIONS)
    system = table[table["series"] == SYSTEM]
    first = system["day"].iloc[0]
    at = whole.position(first)
    model[at : at + len(system) // 24] = system["model"].to_numpy(dtype=float).reshape(-1, 24)
    columns: dict[str, np.ndarray] = {}
    for name, grid in (
        ("actual", whole.load[SYSTEM]),
        ("model", model),
        ("ercot", evaluate.operator_grid(tables.operator, whole)),
    ):
        columns[name], columns[f"{name}_he"] = _daily(grid)
    out = pd.DataFrame(columns, index=pd.Index(days, name="day")).round(0)
    out.to_csv(path, float_format="%.0f")
    return out


def read_peaks(path: Path = PEAKS) -> pd.DataFrame:
    table = pd.read_csv(path)
    table["day"] = pd.to_datetime(table["day"]).dt.date
    return table.set_index("day").astype("float64")


def live_peaks(ledger: Ledger, base: pd.DataFrame) -> pd.DataFrame:
    """`base` extended with the live record: stored actuals, issued forecasts, ERCOT's 14:30."""
    first = base.index[-1] + timedelta(days=1)
    known = ledger.days("actuals") + ledger.days("forecasts") + ledger.days("reconstructed")
    last = max([d for d in known if d >= first], default=None)
    if last is None:
        return base
    days = panel.date_range(first, last + timedelta(days=1))
    grids = {name: np.full((len(days), 24), np.nan) for name in ("actual", "model", "ercot")}
    for i, day in enumerate(days):
        if ledger.has("actuals", day):
            grids["actual"][i] = panel.to_grid(frame(ledger.read("actuals", day))[SYSTEM], [day])[0]
        for kind in ("forecasts", "reconstructed"):
            if ledger.has(kind, day):
                stored = ledger.read(kind, day)
                hours = pd.DatetimeIndex(pd.to_datetime(stored["hours"], utc=True))
                p50 = pd.Series(stored["series"][SYSTEM]["p50"], index=hours, dtype="float64")
                grids["model"][i] = panel.to_grid(p50, [day])[0]
                break
        if ledger.has("operator", day):
            grids["ercot"][i] = panel.to_grid(frame(ledger.read("operator", day))[SYSTEM], [day])[0]
    columns: dict[str, np.ndarray] = {}
    for name, grid in grids.items():
        columns[name], columns[f"{name}_he"] = _daily(grid)
    extra = pd.DataFrame(columns, index=pd.Index(days, name="day")).round(0)
    return pd.concat([base, extra])


# --- The probability -----------------------------------------------------------------------------


class Peaks:
    """Daily peaks as arrays addressed by date, for fast repeated lookups."""

    def __init__(self, table: pd.DataFrame) -> None:
        self.first: date = table.index[0]
        full = pd.Index(panel.date_range(self.first, table.index[-1] + timedelta(days=1)))
        table = table.reindex(full)
        self.actual = table["actual"].to_numpy(dtype=float)
        self.model = table["model"].to_numpy(dtype=float)
        self.model_he = table["model_he"].to_numpy(dtype=float)
        self.ercot = table["ercot"].to_numpy(dtype=float)
        self.ercot_he = table["ercot_he"].to_numpy(dtype=float)
        self.actual_he = table["actual_he"].to_numpy(dtype=float)
        months = np.array([d.month for d in full])
        error = np.log(self.actual / self.model)
        before = np.concatenate([[np.nan], error[:-1]])
        self.error = error
        self.error_before = before
        self.pairs = np.isin(months, SEASON) & ~np.isnan(error) & ~np.isnan(before)

    def at(self, day: date) -> int:
        return (day - self.first).days

    def get(self, values: np.ndarray, day: date) -> float:
        i = self.at(day)
        return float(values[i]) if 0 <= i < len(values) else float("nan")


def _same_weekday(day: date, years_back: int) -> date | None:
    try:
        base = day.replace(year=day.year - years_back)
    except ValueError:
        return None
    shift = (day.weekday() - base.weekday() + 3) % 7 - 3
    return base + timedelta(days=shift)


def _analogs(p: Peaks, day: date, ahead: int, settings: Settings) -> np.ndarray:
    """Daily peaks after the same week of earlier years, divided by their trailing level.

    Row i is one earlier start date t: actual(t+1 ... t+ahead) / mean actual(t-L-1 ... t-2), the
    same window the live trailing level uses. Only paths complete before the deadline are kept.
    """
    latest = p.at(day) - 2
    rows = []
    for back in range(1, day.year - p.first.year + 1):
        base = _same_weekday(day, back)
        if base is None:
            continue
        for week in range(-settings.analog_weeks, settings.analog_weeks + 1):
            t = p.at(base + timedelta(days=7 * week))
            lo = t - settings.trailing_days - 1
            if lo < 0 or t + ahead > latest:
                continue
            level = p.actual[lo : t - 1]
            path = p.actual[t + 1 : t + ahead + 1]
            if np.isnan(level).sum() > settings.trailing_days // 2 or np.isnan(path).any():
                continue
            scale = np.nanmean(level)
            rows.append([np.log(p.actual[t] / scale), *(path / scale)])
    return np.array(rows).reshape(-1, ahead + 1)


@dataclass(frozen=True)
class Outlook:
    day: date
    probability: float
    hour_ending: int
    forecast_peak: float
    month_max: float | None
    month_max_day: date | None
    days_left: int
    analogs: int
    errors: int

    def reason(self) -> str:
        peak = f"Forecast peak {self.forecast_peak / 1000:.1f} GW at hour ending {self.hour_ending}"
        days = "day" if self.days_left == 1 else "days"
        left = f"{self.days_left} {days} left in the month after it"
        if self.month_max is None or self.month_max_day is None:
            month = calendar.month_name[self.day.month]
            return f"{peak}. No day of {month} was published by the deadline yet; {left}."
        gap = (self.forecast_peak - self.month_max) / 1000
        word = "above" if gap >= 0 else "below"
        return (
            f"{peak}, {abs(gap):.1f} GW {word} the month's highest published so far "
            f"({self.month_max / 1000:.1f} GW on {self.month_max_day:%-d %B}); {left}."
        )


def outlook(p: Peaks, day: date, settings: Settings) -> Outlook | None:
    """P(`day` holds its month's highest hourly load), from what was public at its deadline."""
    if day.month not in SEASON:
        return None
    forecast = p.get(p.model, day)
    if np.isnan(forecast):
        return None
    i = p.at(day)
    latest = i - 2  # the newest day whose load was published by the deadline
    rng = np.random.default_rng(day.toordinal())

    pool = np.flatnonzero(p.pairs[: latest + 1])
    pick = pool[rng.integers(len(pool), size=settings.draws)]
    tomorrow = forecast * np.exp(p.error[pick])
    rivals = np.full(settings.draws, -np.inf)

    month_start = p.at(day.replace(day=1))
    seen = p.actual[max(month_start, 0) : latest + 1] if latest >= month_start else np.array([])
    month_max = month_max_day = None
    if len(seen) and not np.isnan(seen).all():
        month_max = float(np.nanmax(seen))
        month_max_day = day.replace(day=1) + timedelta(days=int(np.nanargmax(seen)))
        rivals[:] = month_max

    today = day - timedelta(days=1)
    if today.month == day.month and not np.isnan(p.get(p.model, today)):
        rivals = np.maximum(rivals, p.get(p.model, today) * np.exp(p.error_before[pick]))

    ahead = calendar.monthrange(day.year, day.month)[1] - day.day
    analogs = 0
    level = p.actual[latest - settings.trailing_days + 1 : latest + 1]
    if ahead and not np.isnan(level).all():
        found = _analogs(p, day, ahead, settings)
        found = found[~np.isnan(found[:, 0])]
        analogs = len(found)
        if analogs:
            scale = float(np.nanmean(level))
            drawn = found[rng.integers(analogs, size=settings.draws)]
            # Hot spells persist: move each path by `anchor` times the gap between how unusual
            # tomorrow looks now and how unusual its start day was.
            shift = settings.anchor * (np.log(forecast / scale) - drawn[:, 0])
            future = scale * drawn[:, 1:] * np.exp(shift)[:, None]
            rivals = np.maximum(rivals, future.max(axis=1))

    he = p.get(p.model_he, day)
    return Outlook(
        day=day,
        probability=float(np.mean(tomorrow > rivals)),
        hour_ending=int(he),
        forecast_peak=forecast,
        month_max=month_max,
        month_max_day=month_max_day,
        days_left=ahead,
        analogs=analogs,
        errors=len(pool),
    )


# --- Scoring -------------------------------------------------------------------------------------


def _rule(p: Peaks, values: np.ndarray, day: date) -> bool | None:
    """Alert when a forecast's peak tops the published month-to-date maximum and its own forecast
    for the day before (also public by the deadline). None where the forecast is missing."""
    own = p.get(values, day)
    if np.isnan(own):
        return None
    i, start = p.at(day), p.at(day.replace(day=1))
    bar = -np.inf
    if i - 2 >= start:
        seen = p.actual[start : i - 1]
        if not np.isnan(seen).all():
            bar = float(np.nanmax(seen))
    today = day - timedelta(days=1)
    if today.month == day.month and not np.isnan(p.get(values, today)):
        bar = max(bar, p.get(values, today))
    return own > bar


def season_days(years: tuple[int, ...]) -> list[date]:
    return [d for y in years for d in panel.date_range(date(y, 6, 1), date(y, 10, 1))]


def evaluate_days(p: Peaks, official: pd.DataFrame, days: list[date], s: Settings) -> pd.DataFrame:
    lookup = {str(m): (r["day"], int(r["hour_ending"])) for m, r in official.iterrows()}
    rows = []
    for day in days:
        o = outlook(p, day, s)
        if o is None:
            raise ValueError(f"{day}: no model forecast to make a 4CP outlook from")
        peak_day, peak_hour = lookup[f"{day:%Y-%m}"]
        rows.append(
            {
                "day": day,
                "month": f"{day:%Y-%m}",
                "year": day.year,
                "probability": o.probability,
                "climatology": 1 / calendar.monthrange(day.year, day.month)[1],
                "is_4cp": day == peak_day,
                "true_hour": peak_hour,
                "model_hour": o.hour_ending,
                "ercot_hour": p.get(p.ercot_he, day),
                "actual_hour": p.get(p.actual_he, day),
                "model_rule": _rule(p, p.model, day),
                "ercot_rule": _rule(p, p.ercot, day),
            }
        )
    return pd.DataFrame(rows)


def _brier(prob: np.ndarray, outcome: np.ndarray) -> float:
    return float(np.mean((prob - outcome) ** 2))


def _alerts(table: pd.DataFrame, alert: pd.Series) -> dict[str, Any]:
    """Days alerted and 4CPs caught, per summer and on average."""
    years = sorted(table["year"].unique())
    alerted = [int(alert[table["year"] == y].sum()) for y in years]
    caught = [int((alert & table["is_4cp"])[table["year"] == y].sum()) for y in years]
    return {
        "days_per_summer": round(float(np.mean(alerted)), 1),
        "caught_per_summer": round(float(np.mean(caught)), 2),
        "caught": int(sum(caught)),
        "of": int(table["is_4cp"].sum()),
        "by_year": {
            str(y): {"days": a, "caught": c} for y, a, c in zip(years, alerted, caught, strict=True)
        },
    }


def summarise(table: pd.DataFrame) -> dict[str, Any]:
    y = table["is_4cp"].to_numpy(dtype=float)
    prob = table["probability"].to_numpy()
    clim = table["climatology"].to_numpy()
    model_rule = table["model_rule"].fillna(False).astype(bool)
    ercot_rule = table["ercot_rule"].fillna(False).astype(bool)
    brier, base = _brier(prob, y), _brier(clim, y)
    reliability = []
    for lo, hi in pairwise(BINS):
        inside = (prob >= lo) & ((prob < hi) if hi < 1 else (prob <= hi))
        if inside.any():
            reliability.append(
                {
                    "from": lo,
                    "to": hi,
                    "days": int(inside.sum()),
                    "mean_probability": round(float(prob[inside].mean()), 3),
                    "observed": round(float(y[inside].mean()), 3),
                    "peaks": int(y[inside].sum()),
                }
            )
    peaks = table[table["is_4cp"]]
    hours = {
        name: {
            "exact": round(float((peaks[col] == peaks["true_hour"]).mean()), 3),
            "within_one": round(float(((peaks[col] - peaks["true_hour"]).abs() <= 1).mean()), 3),
        }
        for name, col in (
            ("model", "model_hour"),
            ("ercot", "ercot_hour"),
            ("actual_hourly_peak", "actual_hour"),
        )
    }
    return {
        "summers": [int(v) for v in sorted(table["year"].unique())],
        "days": len(table),
        "peaks": int(y.sum()),
        "brier": {
            "model": round(brier, 5),
            "climatology": round(base, 5),
            "skill": round(1 - brier / base, 3),
            "model_rule": round(_brier(model_rule.to_numpy(dtype=float), y), 5),
            "ercot_rule": round(_brier(ercot_rule.to_numpy(dtype=float), y), 5),
        },
        "reliability": reliability,
        "thresholds": {f"{t:g}": _alerts(table, table["probability"] >= t) for t in THRESHOLDS},
        "rules": {
            "model": _alerts(table, model_rule),
            "ercot": _alerts(table, ercot_rule),
            "ercot_missing_days": int(table["ercot_rule"].isna().sum()),
        },
        "peak_hour": hours,
        "mean_probability_on_4cp_days": round(float(prob[y == 1].mean()), 3),
    }


def hourly_stand_in(p: Peaks, official: pd.DataFrame) -> dict[str, Any]:
    """How often hourly operational load points at ERCOT's 15-minute 4CP interval."""
    day_hits, hour_hits, months = 0, 0, []
    for month, row in official.iterrows():
        year, mo = (int(x) for x in str(month).split("-"))
        first = date(year, mo, 1)
        span = p.actual[p.at(first) : p.at(first) + calendar.monthrange(year, mo)[1]]
        if np.isnan(span).all():
            continue
        top = first + timedelta(days=int(np.nanargmax(span)))
        hour = p.get(p.actual_he, top)
        months.append(str(month))
        day_hits += top == row["day"]
        hour_hits += top == row["day"] and hour == row["hour_ending"]
    return {
        "months": len(months),
        "first": months[0],
        "last": months[-1],
        "same_day": int(day_hits),
        "same_day_and_hour": int(hour_hits),
    }


def tune() -> Settings:
    """Every trial on the validation summers; the lowest Brier score wins. Freezes the choice."""
    protocol.require_validation(date(max(VALIDATION) + 1, 1, 1))
    p, official = Peaks(read_peaks()), truth()
    days = season_days(VALIDATION)
    trials = []
    for s in GRID:
        result = summarise(evaluate_days(p, official, days, s))
        trials.append({"settings": asdict(s), **result})
        brier = result["brier"]
        print(f"{s}: Brier {brier['model']} (climatology {brier['climatology']})")
    best = min(range(len(GRID)), key=lambda i: (trials[i]["brier"]["model"], i))
    study.write_json(TRIALS, {"rule": "lowest Brier score on 2016-2021", "trials": trials,
                              "chosen": asdict(GRID[best])})  # fmt: skip
    freeze(GRID[best])
    return GRID[best]


def score(reason: str) -> None:
    """Opens the test summers once and logs it, like the forecast's test period."""
    settings = frozen()
    p, official = Peaks(read_peaks()), truth()
    log_test_run(settings, reason)
    out: dict[str, Any] = {"settings": fingerprint(settings), **asdict(settings)}
    for label, years in (("validation", VALIDATION), ("test", TEST)):
        table = evaluate_days(p, official, season_days(years), settings)
        out[label] = summarise(table)
    # Day by day for the test summers, for the site: the chance given and whether it was the 4CP.
    out["test_days"] = [
        [str(d), round(float(q), 3), int(bool(y))]
        for d, q, y in zip(table["day"], table["probability"], table["is_4cp"], strict=True)
    ]
    out["hourly_stand_in"] = hourly_stand_in(p, official)
    study.write_json(RESULTS, out)


def log_test_run(settings: Settings, reason: str, path: Path = protocol.TEST_LOG) -> None:
    entry = {
        "at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "config": fingerprint(settings),
        "study": "4cp",
        "reason": reason,
    }
    with path.open("a") as log:
        log.write(json.dumps(entry) + "\n")


# --- The daily job -------------------------------------------------------------------------------


def next_season(day: date) -> date:
    """The first day of the next 4CP season starting after `day`."""
    start = date(day.year, SEASON[0], 1)
    return start if day < start else date(day.year + 1, SEASON[0], 1)


def record(o: Outlook, settings: Settings) -> dict[str, Any]:
    return {
        "day": str(o.day),
        "settings": fingerprint(settings),
        "probability": round(o.probability, 3),
        "hour_ending": o.hour_ending,
        "forecast_peak": round(o.forecast_peak),
        "month_max": None
        if o.month_max is None
        else {"mw": round(o.month_max), "day": str(o.month_max_day)},
        "days_left": o.days_left,
        "reason": o.reason(),
        "analog_paths": o.analogs,
        "error_days": o.errors,
    }


def issue(
    ledger: Ledger,
    day: date,
    now: pd.Timestamp,
    base: pd.DataFrame | None = None,
    settings: Settings | None = None,
) -> dict[str, Any] | None:
    """Store the 4CP outlook for `day` beside its forecast, once. Nothing outside the season.

    It reads only what the forecast itself was allowed to: the forecasts for `day` and the day
    before, and load published by the deadline. So it gives the same answer whenever it runs.
    """
    if day.month not in SEASON or not ledger.has("forecasts", day) or ledger.has("fourcp", day):
        return None
    settings = settings or frozen()
    peaks = Peaks(live_peaks(ledger, read_peaks() if base is None else base))
    found = outlook(peaks, day, settings)
    if found is None:
        return None
    body = {
        **record(found, settings),
        "made_at": now.tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ"),
        "late": ledger.read("forecasts", day)["late"],
    }
    ledger.write("fourcp", day, body)
    return body
