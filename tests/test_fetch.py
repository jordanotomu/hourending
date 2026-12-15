from pathlib import Path

import httpx
import pytest

from hourending import fetch


def _store(root: Path, body: bytes, accept: bool = False) -> fetch.Store:
    http = httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, content=body)))
    return fetch.Store(root / "raw", fetch.Manifest(root / "manifest.json"), http, accept)


def test_download_is_recorded_and_cached(tmp_path: Path) -> None:
    path = _store(tmp_path, b"one").fetch("a.csv", "https://example.test/a")
    assert path.read_bytes() == b"one"
    entry = fetch.Manifest(tmp_path / "manifest.json").entries["a.csv"]
    assert entry.sha256 == fetch.sha256(b"one")
    # A second store would get different bytes, but the cached file still matches.
    assert _store(tmp_path, b"two").fetch("a.csv", "https://example.test/a").read_bytes() == b"one"


def test_revised_source_is_an_error_unless_accepted(tmp_path: Path) -> None:
    path = _store(tmp_path, b"one").fetch("a.csv", "https://example.test/a")
    path.unlink()
    with pytest.raises(fetch.RevisedError, match="revised"):
        _store(tmp_path, b"two").fetch("a.csv", "https://example.test/a")
    accepted = _store(tmp_path, b"two", accept=True).fetch("a.csv", "https://example.test/a")
    assert accepted.read_bytes() == b"two"


def test_throttling_is_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fetch.time, "sleep", lambda _: None)
    answers = iter([429, 503, 200])
    http = httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(next(answers), content=b"ok"))
    )
    assert fetch.get(http, "https://example.test/").content == b"ok"


def test_refusal_is_not_retried() -> None:
    calls = []

    def refuse(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(403)

    http = httpx.Client(transport=httpx.MockTransport(refuse))
    with pytest.raises(fetch.SourceError, match="403"):
        fetch.get(http, "https://example.test/")
    assert len(calls) == 1
