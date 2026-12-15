"""Cached, paced, checksummed downloads.

Every file under `data/raw` has an entry in a `data/manifest.*.json` with its URL, size and SHA-256.
A cached file is reused only if it still matches, and a fresh download that no longer matches the
manifest is reported as a revision rather than silently accepted: sources do restate history, and
a backtest that quietly changed underneath its published numbers would be worthless.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

import httpx

USER_AGENT = "hourending/0.1 (open-source load forecasting; paced requests)"
RETRY_STATUS = {408, 429, 500, 502, 503, 504}


class RevisedError(RuntimeError):
    """The source now serves different bytes from the ones the published results used."""


class SourceError(RuntimeError):
    """A source did not answer, or answered with something that is not data."""


@dataclass(frozen=True)
class Entry:
    url: str
    sha256: str
    bytes: int
    retrieved_at: str


class Manifest:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.entries: dict[str, Entry] = {}
        if path.exists():
            raw = json.loads(path.read_text())
            self.entries = {name: Entry(**e) for name, e in raw["files"].items()}

    def save(self) -> None:
        files = {name: asdict(self.entries[name]) for name in sorted(self.entries)}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"files": files}, indent=1) + "\n")
        tmp.replace(self.path)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Pacer:
    """Keeps at least `seconds` between the end of one request and the start of the next."""

    def __init__(self, seconds: float) -> None:
        self.seconds = seconds
        self._last = 0.0

    def wait(self) -> None:
        delay = self._last + self.seconds - time.monotonic()
        if delay > 0:
            time.sleep(delay)

    def done(self) -> None:
        self._last = time.monotonic()


def get(
    client: httpx.Client, url: str, pacer: Pacer | None = None, attempts: int = 6
) -> httpx.Response:
    """GET with pacing and exponential backoff on throttling or server errors."""
    backoff = 8.0
    problem = "no attempt made"
    for attempt in range(attempts):
        if pacer:
            pacer.wait()
        try:
            response = client.get(url)
        except httpx.TransportError as exc:
            problem = f"{type(exc).__name__}: {exc}"
        else:
            if response.status_code == 200:
                if pacer:
                    pacer.done()
                return response
            problem = f"HTTP {response.status_code}"
            if response.status_code not in RETRY_STATUS:
                break
        if pacer:
            pacer.done()
        if attempt + 1 < attempts:
            time.sleep(backoff)
            backoff = min(backoff * 2, 120)
    raise SourceError(f"{url}: {problem}")


def client(timeout: float = 120) -> httpx.Client:
    return httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=timeout, follow_redirects=True)


@dataclass
class Store:
    """Raw files on disk plus their manifest."""

    root: Path
    manifest: Manifest
    http: httpx.Client
    accept_revisions: bool = False

    def fetch(
        self,
        name: str,
        url: str,
        pacer: Pacer | None = None,
        transform: Callable[[bytes], bytes] | None = None,
    ) -> Path:
        """Return the local path of `name`, downloading it only if needed.

        `transform` reduces a large download to the part that is kept (EIA's national files are
        40 MB each, of which one balancing authority matters). The checksum covers what is kept.
        """
        path = self.root / name
        known = self.manifest.entries.get(name)
        if path.exists() and known and sha256(path.read_bytes()) == known.sha256:
            return path

        body = get(self.http, url, pacer).content
        if transform:
            body = transform(body)
        digest = sha256(body)
        if known and digest != known.sha256 and not self.accept_revisions:
            raise RevisedError(
                f"{name} has been revised at the source since {known.retrieved_at}. Results will "
                "differ from the published ones. Re-run with --accept-revisions to use it."
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".part")
        tmp.write_bytes(body)
        tmp.replace(path)
        self.manifest.entries[name] = Entry(
            url=url,
            sha256=digest,
            bytes=len(body),
            retrieved_at=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
        self.manifest.save()
        return path
