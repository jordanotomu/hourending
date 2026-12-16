"""Fills the tables in README.md and docs/ from results/*.json.

Anything between `<!-- table: name -->` and `<!-- end -->` is generated, so a published number
cannot drift from the run that produced it. `--check` fails if a file is out of date.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Final

from hourending import paths
from hourending.zones import ZONE_NAMES, ZONES

FILES: Final = (
    "README.md",
    "docs/RESULTS.md",
    "docs/EXPERIMENTS.md",
    "docs/LEAKAGE.md",
    "docs/DATA.md",
)
_BLOCK: Final = re.compile(r"(<!-- table: ([\w-]+) -->\n).*?(<!-- end -->)", re.S)

Json = dict[str, Any]


def _read(name: str) -> Any:
    return json.loads((paths.RESULTS / name).read_text())


def _table(head: list[str], rows: list[list[str]]) -> str:
    align = ["---"] + ["---:"] * (len(head) - 1)
    lines = [head, align, *rows]
    return "\n".join("| " + " | ".join(cells) + " |" for cells in lines) + "\n"


def _pc(value: float, digits: int = 2) -> str:
    return f"{value:.{digits}f}%"


def _signed(value: float, digits: int = 0) -> str:
    return f"{value:+.{digits}f}".replace("-", "\N{MINUS SIGN}")


def _p(value: float) -> str:
    return "<0.001" if value < 0.001 else f"{value:.3f}"


def _row(name: str, s: Json) -> list[str]:
    ours, theirs = s["points"]["model"], s["points"]["ercot"]
    band = s["intervals"]
    return [
        name,
        _pc(ours["mape"]),
        _pc(theirs["mape"]),
        _signed(ours["mape"] - theirs["mape"], 2),
        _p(s["against_ercot"]["p_value"]),
        _pc(s["days_better_than_ercot"], 0),
        _pc(band["coverage80"], 1),
        _pc(band["coverage95"], 1),
    ]


_HEAD: Final = [
    "", "Model MAPE", "ERCOT MAPE", "Gap", "p-value", "Days closer", "In 80% range", "In 95% range",
]  # fmt: skip


def headline(b: Json) -> str:
    s = b["test"]["overall"]
    ours, theirs = s["points"]["model"]["mape"], s["points"]["ercot"]["mape"]
    better = ours < theirs
    return (
        f"From January 2022 to November 2026 the model's average error was **{_pc(ours)}**, "
        f"against **{_pc(theirs)}** for ERCOT's own forecast: "
        f"{'better' if better else 'worse'} by {abs(ours - theirs):.2f} points.\n"
    )


def by_year(b: Json) -> str:
    rows = [_row(y, s) for y, s in b["test"]["year"].items()]
    rows.append([f"**{c}**" for c in _row("All", b["test"]["overall"])])
    return _table(["Year", *_HEAD[1:]], rows)


def by_condition(b: Json) -> str:
    rows = [
        _row(name.capitalize(), s)
        for kind in ("season", "extreme")
        for name, s in b["test"][kind].items()
    ]
    return _table(["Days", *_HEAD[1:]], rows)


def all_models(b: Json) -> str:
    names = {
        "naive": "Same hour last week",
        "vanilla": "Benchmark regression (Hong)",
        "regression": "Hourly regression, summed over zones",
        "model": "**Model**",
        "ercot": "ERCOT",
        "blend": "Model and ERCOT blended (not issuable)",
    }
    points = b["test"]["overall"]["points"]
    rows = [
        [label, _pc(points[k]["mape"]), f"{points[k]['mae']:,.0f}", _signed(points[k]["bias"])]
        for k, label in names.items()
    ]
    return _table(["Forecast", "MAPE", "MAE, MW", "Bias, MW"], rows)


def by_zone(b: Json) -> str:
    rows = []
    for zone in ZONES:
        shared = b["zones"][zone]["hours_with_ercot_zone_forecast"]
        full = b["zones"][zone]["all_hours"]
        rows.append(
            [
                ZONE_NAMES[zone],
                _pc(shared["points"]["model"]["mape"]),
                _pc(shared["points"]["ercot"]["mape"]),
                _p(shared["against_ercot"]["p_value"]),
                _pc(full["points"]["model"]["mape"]),
                _pc(full["intervals"]["coverage80"], 1),
                _pc(full["intervals"]["coverage95"], 1),
            ]
        )
    return _table(
        ["Zone", "Model", "ERCOT", "p-value", "Model, all hours", "In 80% range", "In 95% range"],
        rows,
    )


def intervals(b: Json) -> str:
    rows = []
    for name, s in [*b["test"]["year"].items(), ("All", b["test"]["overall"])]:
        i = s["intervals"]
        rows.append(
            [
                name,
                _pc(i["coverage80"], 1),
                _pc(i["coverage95"], 1),
                _pc(i["below80"], 1),
                _pc(i["above80"], 1),
                f"{i['width80'] / 1000:.1f}",
                f"{i['width95'] / 1000:.1f}",
                f"{i['pinball']:.0f}",
            ]
        )
    return _table(
        ["Year", "In 80%", "In 95%", "Below 80%", "Above 80%", "80% width, GW", "95% width, GW",
         "Pinball, MW"],
        rows,
    )  # fmt: skip


def against_native(b: Json) -> str:
    table = b["against_native_load"]
    rows = [
        [
            name,
            _pc(s["model"]["mape"]),
            _pc(s["ercot"]["mape"]),
            _signed(s["model"]["bias"]),
            _signed(s["ercot"]["bias"]),
        ]
        for name, s in [*table["year"].items(), ("All", table["overall"])]
    ]
    return _table(["Year", "Model", "ERCOT", "Model bias, MW", "ERCOT bias, MW"], rows)


def ablations() -> str:
    found = _read("ablations.json")
    base = found[0]["mape"]
    rows = [
        [
            a["name"],
            _pc(a["mape"]),
            "" if a is found[0] else _signed(a["mape"] - base, 2),
            a["note"],
        ]
        for a in found
    ]
    out = _table(["Change", "MAPE", "Difference", "What it means"], rows)
    return out.replace("---: |\n", "--- |\n", 1)


def trials() -> str:
    body = _read("validation.json")
    rows = [
        [label, *[_pc(r[y]) for y in ("2019", "2020", "2021")], _pc(r["mape"])]
        for label, r in (
            ("Same hour last week", body["references"]["naive"]),
            ("Benchmark regression", body["references"]["vanilla"]),
            ("ERCOT", body["references"]["ercot"]),
        )
    ]
    for t in body["trials"]:
        name = f"**{t['name']}**" if t["group"] in ("start", "chosen") else t["name"]
        m = t["model"]
        rows.append([name, *[_pc(m[y]) for y in ("2019", "2020", "2021")], _pc(m["mape"])])
    return _table(["Trial", "2019", "2020", "2021", "All"], rows)


def calibration() -> str:
    rows = [
        [
            t["name"],
            _pc(t["coverage80"], 1),
            _pc(t["coverage95"], 1),
            f"{t['width80'] / 1000:.2f}",
            f"{t['pinball']:.1f}",
        ]
        for t in _read("validation.json")["calibration"]
    ]
    return _table(["Window", "In 80%", "In 95%", "80% width, GW", "Pinball, MW"], rows)


def weather_error() -> str:
    found = _read("audit.json")["weather_error_system_mean"]
    names = {"GFS": "GFS MOS", "NBS": "National Blend"}
    rows = [
        [names[k], f"{v['mean_absolute_error_f']:.2f} °F", f"{_signed(v['bias_f'], 2)} °F"]
        for k, v in found.items()
    ]
    return _table(["Bulletin", "Mean absolute error", "Bias"], rows)


def scramble() -> str:
    rows = [
        [
            s["day"],
            f"{s['loads_replaced']:,}",
            f"{s['bulletin_rows_replaced']:,}",
            f"{s['largest_change_mw']:g} MW",
        ]
        for s in _read("audit.json")["scramble"]
    ]
    return _table(
        ["Forecast day", "Hours of load replaced", "Bulletin rows replaced", "Largest change"], rows
    )


def load_series() -> str:
    rows = [
        [
            year,
            *[
                f"{_pc(s[f'ercot_mape_vs_{k}'])} ({_signed(s[f'ercot_bias_vs_{k}'])})"
                for k in ("operational", "eia_demand", "native")
            ],
        ]
        for year, s in _read("audit.json")["load_series"].items()
    ]
    return _table(["Year", "Operational", "EIA demand column", "Settled native"], rows)


def render(text: str) -> str:
    b = _read("backtest.json")
    makers = {
        "headline": lambda: headline(b),
        "by-year": lambda: by_year(b),
        "by-condition": lambda: by_condition(b),
        "all-models": lambda: all_models(b),
        "by-zone": lambda: by_zone(b),
        "intervals": lambda: intervals(b),
        "against-native": lambda: against_native(b),
        "ablations": ablations,
        "trials": trials,
        "calibration": calibration,
        "weather-error": weather_error,
        "scramble": scramble,
        "load-series": load_series,
    }
    return _BLOCK.sub(lambda m: f"{m[1]}{makers[m[2]]()}{m[3]}", text)


def run(check: bool = False) -> list[Path]:
    """Update every file, or with `check` only report which are stale."""
    stale = []
    for name in FILES:
        path = paths.ROOT / name
        text = path.read_text()
        fresh = render(text)
        if fresh != text:
            stale.append(path)
            if not check:
                path.write_text(fresh)
    return stale
