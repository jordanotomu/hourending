"""Command line. `hourending daily` is what the scheduled job runs."""

from __future__ import annotations

import argparse
import sys
import time
from datetime import timedelta

import pandas as pd

from hourending import (
    audit,
    clock,
    dataset,
    download,
    export,
    fourcp,
    live,
    models,
    panel,
    paths,
    protocol,
    study,
    tune,
    writeup,
)


def _daily(args: argparse.Namespace) -> None:
    began = time.monotonic()
    now = pd.Timestamp(args.now) if args.now else pd.Timestamp.now(tz="UTC")
    if now.tzinfo is None:
        raise SystemExit("--now needs a time zone, for example 2026-12-16T12:30-06:00")
    history, quantiles = live.read_history()
    ledger = live.Ledger()
    done = live.run(ledger, live.NetworkFeed(), history, quantiles, now, protocol.frozen())
    for day in done["scored"]:
        s = ledger.read("scores", day)["series"]["ERCOT"]
        print(f"{day}: scored, model {s['model']['mape']}%, ERCOT {s['ercot']['mape']}%")
    if day := done["issued"]:
        body = ledger.read("forecasts", day)
        peak = max(body["series"]["ERCOT"]["p50"])
        late = "late, after the deadline" if body["late"] else "on time"
        print(
            f"{day}: issued {late}, peak {peak:,} MW, load through "
            f"{body['inputs']['load_through']} from {body['inputs']['load_source']}, weather "
            + ", ".join(f"{m} {r[11:13]}Z" for m, r in body["inputs"]["weather_runs"].items())
        )
    tomorrow = now.tz_convert(clock.CENTRAL).date() + timedelta(days=1)
    if made := fourcp.issue(ledger, tomorrow, now):
        print(f"{tomorrow}: 4CP chance {made['probability']:.0%}. {made['reason']}")
    print(f"done in {time.monotonic() - began:.0f} s")


def _history(_: argparse.Namespace) -> None:
    """The compact training data and recent raw quantiles that the daily job starts from."""
    stop = protocol.TEST[1]
    whole = study.full_panel(dataset.read(), stop)
    live.HISTORY.mkdir(exist_ok=True)
    panel.to_table(whole).to_parquet(
        live.HISTORY / "panel.parquet", compression="zstd", compression_level=19, index=False
    )
    table = pd.read_parquet(study.PREDICTIONS)
    recent = table[table["day"] >= stop - timedelta(days=200)]
    columns = ["series", "day", "hour"]
    names = [live.quantile_name(q) for q in models.QUANTILES]
    kept = recent[columns + [f"raw_{n}" for n in names]].rename(
        columns={f"raw_{n}": n for n in names}
    )
    kept[names] = kept[names].round(5)
    kept.to_parquet(
        live.HISTORY / "quantiles.parquet", compression="zstd", compression_level=19, index=False
    )


def main() -> None:
    parser = argparse.ArgumentParser(prog="hourending", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    fetch = commands.add_parser("fetch", help="download the raw data, about 25 minutes when cold")
    fetch.add_argument("sources", nargs="*", default=list(download.SOURCES))
    fetch.add_argument("--accept-revisions", action="store_true")
    fetch.set_defaults(run=lambda a: download.run(tuple(a.sources), a.accept_revisions))

    build = commands.add_parser("build", help="turn raw files into the processed tables")
    build.set_defaults(run=lambda _: dataset.build())

    auditing = commands.add_parser(
        "audit", help="check which load and which issue ERCOT is scored on"
    )
    auditing.set_defaults(run=lambda _: audit.run())

    tuning = commands.add_parser("tune", help="run every validation trial (about 40 minutes)")
    tuning.set_defaults(run=lambda _: tune.run())

    settling = commands.add_parser(
        "settle", help="choose settings from the trials, tune calibration, freeze (validation only)"
    )
    settling.set_defaults(run=lambda _: print(f"frozen: {tune.settle()}"))

    predict = commands.add_parser("predict", help="rolling backtest of every model and zone")
    predict.set_defaults(run=lambda _: study.predict())

    score = commands.add_parser(
        "score", help="score the backtest; opens the test period and logs it"
    )
    score.add_argument("--reason", required=True)
    score.set_defaults(run=lambda a: study.score(a.reason))

    ablate = commands.add_parser("ablate", help="rerun the test period with one part changed")
    ablate.set_defaults(run=lambda _: study.ablate())

    writing = commands.add_parser("writeup", help="fill the tables in README.md and docs/")
    writing.add_argument("--check", action="store_true", help="fail if any table is out of date")
    writing.set_defaults(run=_writeup)

    peaks = commands.add_parser("fourcp", help="the 4CP study: truth, peaks, tuning, test")
    steps = peaks.add_subparsers(dest="step", required=True)
    building = steps.add_parser("build", help="ERCOT's 4CP intervals and the daily peaks table")
    building.set_defaults(run=_fourcp_build)
    tuning4 = steps.add_parser("tune", help="choose settings on 2016-2021 summers and freeze them")
    tuning4.set_defaults(run=lambda _: print(f"frozen: {fourcp.tune()}"))
    opening = steps.add_parser("score", help="score the 2022-2026 summers; logs the opening")
    opening.add_argument("--reason", required=True)
    opening.set_defaults(run=lambda a: fourcp.score(a.reason))

    history = commands.add_parser("history", help="write the data the daily job starts from")
    history.set_defaults(run=_history)

    daily = commands.add_parser("daily", help="score finished days, then issue tomorrow's forecast")
    daily.add_argument("--now", help="pretend it is this time (testing only)")
    daily.set_defaults(run=_daily)

    site = commands.add_parser("export", help="write the site's data files")
    site.add_argument("--static", action="store_true", help="include the backtest files")
    site.set_defaults(run=_export)

    args = parser.parse_args()
    try:
        args.run(args)
    except (protocol.SealedError, FileNotFoundError) as exc:
        print(f"hourending: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


def _fourcp_build(_: argparse.Namespace) -> None:
    fourcp.write_truth()
    if not fourcp.EARLY.exists():
        fourcp.early_summers()
    fourcp.write_peaks()


def _writeup(args: argparse.Namespace) -> None:
    stale = writeup.run(args.check)
    for path in stale:
        print(f"{'out of date' if args.check else 'updated'}: {path.relative_to(paths.ROOT)}")
    if args.check and stale:
        raise SystemExit(1)


def _export(args: argparse.Namespace) -> None:
    if args.static:
        export.static()
    if (paths.ROOT / "live" / "forecasts").exists():
        export.daily()


if __name__ == "__main__":
    main()
