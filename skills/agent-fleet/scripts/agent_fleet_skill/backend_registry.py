"""The host-wide backend registry: its schema, its cross-key rules, and the readers every tool shares.

Satisfies docs/specs/backend-capacity.md#backend-registry and R-FLEET-140 (a `local` or `cloud` entry; `endpoint`,
`models`, and `load` belong to `local`, `tuis` to `cloud`), R-FLEET-141 (`notes` of at most 500 characters),
R-FLEET-052 (`local_backend`, the one function that says whether an agent counts as local), and
docs/specs/file-formats-agent-fleet.md#backend-registry (`reserved_for`, `away_until`, and the suspect fields) with
docs/specs/state-machines-agent-fleet.md#backend-status (an `away` entry past its return time reads as `available`).

Nothing here writes the file; `backend_edit` is the one writer.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from agent_fleet_lib import envelope, fleet_config, time_forms
from agent_fleet_lib.errors import FleetError, remedy
from agent_fleet_lib.schema_lite import iter_errors, schema_for

KIND = "agent-fleet-backend-registry"
FILE_NAME = "backends.yaml"
TYPES = ("local", "cloud")
STATUSES = ("available", "reserved", "away", "suspect")
LOAD_TYPES = ("prometheus", "ollama_ps")
NOTES_LIMIT = 500
_STR = {"type": "string"}
_STRINGS = {"type": "array", "items": _STR}
_INSTANT = {"type": "string", "x-format": "instant"}


def _object(properties: dict, required: tuple[str, ...] = ()) -> dict:
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


LANE_LIMIT = _object({"holder": _STR, "lanes": {"type": "integer", "minimum": 0},
                      "agents": {"type": "integer", "minimum": 0}, "ruling": _STR}, ("holder", "lanes", "ruling"))
ENTRY = _object({
    "name": {"type": "string", "pattern": r"^[a-z][a-z0-9_-]{0,31}$"}, "type": {"enum": list(TYPES)},
    "lanes": {"type": "integer", "minimum": 1}, "status": {"enum": list(STATUSES)}, "endpoint": _STR,
    "models": _STRINGS,
    "load": _object({"type": {"enum": list(LOAD_TYPES)}, "path": _STR, "metric": _STR}, ("type", "path")),
    "tuis": _STRINGS, "notes": {"type": "string", "maxLength": NOTES_LIMIT},
    "lane_limits": {"type": "array", "items": LANE_LIMIT},
    "reserved_for": _STR, "away_until": _INSTANT, "suspect_since": _INSTANT, "last_check_at": _INSTANT,
    "consecutive_failures": {"type": "integer", "minimum": 0}, "set_by": _STR, "set_at": _INSTANT},
    ("name", "type", "lanes", "status"))
SCHEMA = schema_for(KIND, _object({"backends": {"type": "array", "items": ENTRY}}, ("backends",)))
LOCAL_ONLY = ("endpoint", "models", "load")
CLOUD_ONLY = ("tuis",)


def default_path(environ: Mapping[str, str]) -> Path:
    """Return the host's registry: `backends.yaml` in the configuration folder."""
    return fleet_config.config_folder(environ) / FILE_NAME


def _problem(name: object, text: str, key: str | None = None) -> dict:
    return {"backend": name, "problem": text, **({"key": key} if key else {})}


def _type_problems(entry: Mapping) -> list[dict]:
    name, kind = entry.get("name"), entry.get("type")
    found = []
    if kind == "local":
        found += [_problem(name, f"{key} is required for a local backend", key)
                  for key in ("endpoint", "models") if not entry.get(key)]
        found += [_problem(name, f"{key} is refused for a local backend", key) for key in CLOUD_ONLY if key in entry]
        if entry.get("load", {}).get("type") == "prometheus" and not entry["load"].get("metric"):
            found.append(_problem(name, "load.metric is required for a prometheus load", "load"))
    else:
        found += [_problem(name, f"{key} is refused for a cloud backend", key) for key in LOCAL_ONLY if key in entry]
    return found


def _status_problems(entry: Mapping) -> list[dict]:
    name, status = entry.get("name"), entry.get("status")
    found = []
    for key, needed in (("reserved_for", "reserved"), ("away_until", "away")):
        if status == needed and not entry.get(key):
            found.append(_problem(name, f"{key} is required when the status is {needed}", key))
        elif status != needed and key in entry:
            found.append(_problem(name, f"{key} is refused unless the status is {needed}", key))
    return found


def _limit_problems(entry: Mapping) -> list[dict]:
    seen: set[str] = set()
    found = []
    for item in entry.get("lane_limits", []):
        if item["holder"] in seen:
            found.append(_problem(entry.get("name"), f"the holder {item['holder']} has two limits", "lane_limits"))
        seen.add(item["holder"])
    return found


def problems(body: object) -> list[dict]:
    """Return every problem of the registry: the schema's, then the rules a schema cannot hold.

    Each problem names its backend, or its path when the schema found it.
    """
    found = [{"path": item["path"], "problem": item["problem"]} for item in iter_errors(
        {"schema": SCHEMA.version, "kind": SCHEMA.kind, **(body if isinstance(body, dict) else {})}, SCHEMA.root)]
    if found:
        return found
    seen: set[str] = set()
    for entry in body["backends"]:
        if entry["name"] in seen:
            found.append(_problem(entry["name"], "the name is used twice", "name"))
        seen.add(entry["name"])
        found += _type_problems(entry) + _status_problems(entry) + _limit_problems(entry)
    return found


def check(body: dict, path: Path | str) -> None:
    """Raise `validation_failed` naming each problem when the registry breaks a rule."""
    found = problems(body)
    if found:
        raise FleetError("validation_failed", f"{path} would break the backend registry rules", subject=str(path),
                         problem_count=len(found), problems=found[:20])


def load(path: Path) -> dict:
    """Return the registry's body; a missing, unparsable, or invalid file is the `registry_unreadable` error."""
    try:
        body = envelope.load(path, SCHEMA)
    except FleetError as error:
        raise FleetError("registry_unreadable", f"the backend registry {path} cannot be read: {error.message}",
                         subject=str(path), cause=error.code,
                         remedies=[remedy("validate the registry", ["fleet_backends.py", "validate"])]) from error
    found = problems(body)
    if found:
        raise FleetError("registry_unreadable", f"the backend registry {path} breaks its rules: "
                         f"{found[0]['problem']}", subject=str(path), cause="validation_failed", problems=found[:20])
    return body


def effective_status(entry: Mapping, now: datetime) -> str:
    """Return the entry's status; an `away` entry past its return time reads as `available`."""
    if entry["status"] == "away" and time_forms.parse(entry["away_until"]) <= now:
        return "available"
    return entry["status"]


@dataclass(frozen=True)
class Registry:
    """A registry read once: its entries by name and the file they came from."""

    path: Path
    entries: tuple[dict, ...]

    @classmethod
    def read(cls, path: Path) -> Registry:
        """Return the registry at `path`; raise `registry_unreadable` when it cannot be read."""
        return cls(path, tuple(load(path)["backends"]))

    def get(self, name: object) -> dict | None:
        """Return the entry named `name`, or None."""
        return next((entry for entry in self.entries if entry["name"] == name), None)

    def names(self) -> list[str]:
        """Return the entry names in file order."""
        return [entry["name"] for entry in self.entries]

    def kind_backends(self, tui: str | None) -> list[dict]:
        """Return the cloud entries whose `tuis` lists `tui`, the one function that lists them (R-FLEET-052)."""
        wanted = (tui or "").lower()
        return [entry for entry in self.entries if entry["type"] == "cloud" and wanted
                and wanted in (item.lower() for item in entry.get("tuis", []))]


def local_backend(registry: Registry | None, agent_entry: Mapping | None) -> bool:
    """Return whether an agent counts as local: its entry names one readable `local` registry entry (R-FLEET-052).

    Every other agent counts as cloud: no entry, no `backend`, a name the registry lacks, a `cloud` entry, a list of
    names, or no readable registry.
    """
    named = (agent_entry or {}).get("backend")
    found = registry.get(named) if registry is not None and isinstance(named, str) else None
    return found is not None and found["type"] == "local"


def lane_limit(entry: Mapping, holders: tuple[str, ...]) -> dict | None:
    """Return the fleet's limit on the backend: the entry of the first of its `holders` that has one."""
    by_holder = {item["holder"]: item for item in entry.get("lane_limits", [])}
    return next((by_holder[holder] for holder in holders if holder in by_holder), None)
