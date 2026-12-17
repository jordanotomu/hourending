"""Fetch every raw file the backtest needs."""

from __future__ import annotations

from datetime import date
from typing import Final

from hourending import fetch, paths
from hourending.sources import eia930, ercot_4cp, ercot_history, ercot_metrics, ghcnh, mos
from hourending.zones import ALL_STATIONS

#: The backtest snapshot stops here (exclusive), the last month ERCOT had settled at publication.
SNAPSHOT_END: Final = date(2026, 12, 1)

SOURCES: Final = ("load", "eia", "metrics", "weather", "observed", "fourcp")


def run(sources: tuple[str, ...] = SOURCES, accept_revisions: bool = False) -> None:
    with fetch.client() as http:
        for source in sources:
            # Each source gets its own view of the manifest so they can run side by side.
            store = fetch.Store(
                paths.RAW,
                fetch.Manifest(paths.ROOT / "data" / f"manifest.{source}.json"),
                http,
                accept_revisions,
            )
            if source == "load":
                ercot_history.download(store)
            elif source == "eia":
                eia930.download(store, SNAPSHOT_END)
            elif source == "metrics":
                ercot_metrics.download(store)
            elif source == "weather":
                mos.download(store, ALL_STATIONS, SNAPSHOT_END)
            elif source == "observed":
                ghcnh.download(store, SNAPSHOT_END)
            elif source == "fourcp":
                ercot_4cp.download(store)
            else:
                raise ValueError(f"unknown source {source!r}; choose from {', '.join(SOURCES)}")
            print(f"{source}: {len(store.manifest.entries)} files ready", flush=True)
