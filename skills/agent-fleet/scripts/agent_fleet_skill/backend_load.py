"""Read the live load of a local backend, honestly.

Satisfies R-FLEET-145 and docs/specs/backend-capacity.md#counting-use (a value that cannot be read is `unknown`,
never `0`; Ollama's `/api/ps` lists loaded models, not requests in flight, so it is reported as the load `unknown`
with `<n> models loaded`), and `backends.timeout_seconds` (each live read is bounded).

The page is fetched through one small seam, `Fetch`, so a test serves the pages and the real fetch is `urllib`.
"""

from __future__ import annotations

import json
import math
import re
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass

Fetch = Callable[[str, float], str]
MAX_BYTES = 4_000_000


@dataclass(frozen=True)
class Load:
    """A load reading: requests in flight (None when unknown) and, for Ollama, the loaded-model count."""

    in_flight: int | None = None
    models_loaded: int | None = None

    def text(self, lanes: int) -> str:
        """Return the wake wording: `load 3 of 4`, `load unknown (2 models loaded)`, or `load unknown`."""
        if self.in_flight is not None:
            return f"load {self.in_flight} of {lanes}"
        if self.models_loaded is not None:
            return f"load unknown ({self.models_loaded} models loaded)"
        return "load unknown"

    def record(self) -> dict:
        """Return the reading as a record for the capacity view; unreadable values are the word `unknown`."""
        found: dict = {"in_flight": "unknown" if self.in_flight is None else self.in_flight}
        if self.models_loaded is not None:
            found["models_loaded"] = self.models_loaded
        return found


def urllib_fetch(url: str, timeout: float) -> str:
    """Fetch a page, at most `MAX_BYTES` of it, within `timeout` seconds; raise `OSError` on any failure."""
    if not url.startswith(("http://", "https://")):
        raise OSError(f"{url} is not an http address")
    try:
        with urllib.request.urlopen(url, timeout=timeout) as page:
            return page.read(MAX_BYTES).decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        error.close()
        raise OSError(f"{url} answered {error.code}") from error


def _prometheus(text: str, metric: str) -> int | None:
    pattern = re.compile(rf"^{re.escape(metric)}(?:\{{[^}}]*\}})?\s+([-+0-9.eE]+|NaN|[+-]?Inf)\s*$", re.MULTILINE)
    found = pattern.search(text)
    try:
        value = float(found.group(1)) if found else None
    except ValueError:
        return None
    return int(value) if value is not None and math.isfinite(value) and value >= 0 else None


def _ollama(text: str) -> int | None:
    try:
        models = json.loads(text).get("models")
    except (ValueError, AttributeError):
        return None
    return len(models) if isinstance(models, list) else None


def read(entry: Mapping, timeout: float, fetch: Fetch = urllib_fetch) -> Load:
    """Read a local backend's load; an entry with no `load`, or a read that fails or parses badly, is unknown."""
    spec = entry.get("load")
    if not spec:
        return Load()
    try:
        text = fetch(entry["endpoint"].rstrip("/") + "/" + spec["path"].lstrip("/"), timeout)
    except (OSError, ValueError):
        return Load()
    if spec["type"] == "ollama_ps":
        return Load(models_loaded=_ollama(text))
    return Load(in_flight=_prometheus(text, spec["metric"]))
