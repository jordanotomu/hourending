"""Validation first, test once.

Choices are made on 2019 to 2021. The test years stay sealed: scoring them needs a frozen
configuration file, and every time it happens a line is appended to `results/test_log.jsonl` with
the configuration's fingerprint and the reason. A second look is allowed, after a bug fix for
example, but it cannot be a secret one.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Final

from hourending import paths
from hourending.models import BoostingConfig, CalibrationConfig, Config, RegressionConfig

#: First delivery day with an out-of-sample regression forecast to learn residuals from.
CHAIN_FROM: Final = date(2015, 1, 1)
PANEL_FROM: Final = date(2013, 1, 3)

VALIDATION: Final = (date(2019, 1, 1), date(2022, 1, 1))
TEST: Final = (date(2022, 1, 1), date(2026, 12, 1))

FROZEN: Final = paths.ROOT / "config" / "frozen.json"
TEST_LOG: Final = paths.RESULTS / "test_log.jsonl"


class SealedError(RuntimeError):
    """The test period was asked for without a frozen configuration."""


def fingerprint(config: Config) -> str:
    text = json.dumps(asdict(config), sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def freeze(config: Config, path: Path = FROZEN) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {"fingerprint": fingerprint(config), "config": asdict(config)}
    path.write_text(json.dumps(body, indent=2) + "\n")


def frozen(path: Path = FROZEN) -> Config:
    if not path.exists():
        raise SealedError("no frozen configuration: choose one on validation data first")
    body: dict[str, Any] = json.loads(path.read_text())
    raw = body["config"]
    config = Config(
        regression=RegressionConfig(**raw["regression"]),
        boosting=BoostingConfig(**raw["boosting"]),
        calibration=CalibrationConfig(**raw["calibration"]),
    )
    if fingerprint(config) != body["fingerprint"]:
        raise SealedError(f"{path.name} was edited by hand: its fingerprint does not match")
    return config


def require_validation(stop: date) -> None:
    if stop > VALIDATION[1]:
        raise SealedError(f"{stop} is in the test period; tuning may not touch it")


def log_test_run(config: Config, reason: str, path: Path = TEST_LOG) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "config": fingerprint(config),
        "reason": reason,
    }
    with path.open("a") as log:
        log.write(json.dumps(entry) + "\n")
