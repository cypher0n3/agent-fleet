"""The record of a fleet unit move: `.<fleet>.unit-move.json` beside the new fleet folder.

Satisfies the "Installed Units" section of docs/specs/moved-specifications.md. The record is JSON, as that
section names it. It holds the fleet, the old and new folders, the label handed to the helper, each job's name,
plist file, and original `running` and `disabled` flags, the move's `state`, and the `failure` that undid it.
A job without flags means running and enabled; a flag that is not a boolean is refused. The record is read and
written whole, and keys this module does not know are kept.
"""

from __future__ import annotations

import json
from pathlib import Path

from agent_fleet_lib import fleet_config
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fileio import write_text_atomic


def fleets_folder(environ: dict) -> Path:
    """Return the folder that holds the fleet's folder, its move record, and its move lock."""
    return fleet_config.config_folder(environ) / "fleets"


def record_path(environ: dict, fleet: str) -> Path:
    """Return the path of the fleet's unit-move record."""
    return fleets_folder(environ) / f".{fleet}.unit-move.json"


def lock_base(environ: dict, fleet: str) -> Path:
    """Return the path whose sidecar `.lock` is `.<fleet>.move.lock`, the fleet's move lock."""
    return fleets_folder(environ) / f".{fleet}.move"


def _invalid(path: Path, message: str) -> FleetError:
    return FleetError("file_invalid", f"{path} {message}", subject=str(path))


def _job(path: Path, job: object) -> dict:
    if not isinstance(job, dict) or not all(isinstance(job.get(key), str) and job[key] for key in ("label", "plist")):
        raise _invalid(path, "has a job without a label and a plist file name")
    flags = {"running": True, "disabled": False, **{key: job[key] for key in ("running", "disabled") if key in job}}
    if not all(isinstance(value, bool) for value in flags.values()):
        raise _invalid(path, f"has the job {job['label']} with a running or disabled flag that is not a boolean")
    return {**job, **flags}


def load(path: Path, fleet: str) -> dict:
    """Read and revalidate the record of the fleet; a missing or unusable one is an error."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise FleetError("file_missing", f"{path} does not exist; there is no move to finish",
                         subject=str(path)) from error
    try:
        data = json.loads(text)
    except ValueError as error:
        raise _invalid(path, f"is not JSON: {error}") from error
    if not isinstance(data, dict) or data.get("fleet") != fleet:
        raise _invalid(path, f"is not the record of the fleet {fleet}")
    if not all(isinstance(data.get(key), str) and data[key] for key in ("old", "new")):
        raise _invalid(path, "does not name the old and new folders")
    if not isinstance(data.get("jobs"), list) or not data["jobs"]:
        raise _invalid(path, "has no jobs")
    data["jobs"] = [_job(path, job) for job in data["jobs"]]
    return data


def save(path: Path, data: dict) -> None:
    """Write the record in one atomic replace, so an interrupted write leaves the old record."""
    write_text_atomic(path, json.dumps(data, indent=2, sort_keys=True) + "\n")
