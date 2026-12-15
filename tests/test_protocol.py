from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from hourending import protocol
from hourending.models import Config


def test_frozen_configuration_round_trips(tmp_path: Path) -> None:
    config = replace(Config(), regression=replace(Config().regression, ridge=9.0))
    protocol.freeze(config, tmp_path / "frozen.json")
    assert protocol.frozen(tmp_path / "frozen.json") == config


def test_hand_edited_configuration_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "frozen.json"
    protocol.freeze(Config(), path)
    path.write_text(path.read_text().replace('"ridge": 3.0', '"ridge": 4.0'))
    with pytest.raises(protocol.SealedError, match="fingerprint"):
        protocol.frozen(path)


def test_tuning_cannot_reach_the_test_period() -> None:
    protocol.require_validation(date(2022, 1, 1))
    with pytest.raises(protocol.SealedError):
        protocol.require_validation(date(2022, 1, 2))


def test_test_period_needs_a_frozen_configuration(tmp_path: Path) -> None:
    with pytest.raises(protocol.SealedError):
        protocol.frozen(tmp_path / "missing.json")
