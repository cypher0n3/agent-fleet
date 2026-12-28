"""Reading a TUI's own trust record: whether it trusts a home (the launch check) or a main checkout (the proof).

Two forms are read: `claude_json`, where `projects."<folder>".hasTrustDialogAccepted` is `true`, and `trusted_list`,
where `trustedWorkspaces` holds the folder itself. A record of another form, a missing or unreadable file, or another
shape is not a proof (docs/specs/fleet-config.md#the-trust-switch).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path


def record_path(definition: dict, environ: Mapping[str, str]) -> Path | None:
    """Return the path of the TUI's trust record with `~` read as the caller's home, or None."""
    record = definition.get("trust", {}).get("record")
    return Path(str(record).replace("~", environ.get("HOME", "~"), 1)) if record else None


def _listed(path: Path, folders: list[Path]) -> bool:
    """Return whether the `trustedWorkspaces` list of the JSON record at `path` holds one of the folders."""
    try:
        found = json.loads(path.read_text(encoding="utf-8")).get("trustedWorkspaces", [])
    except (OSError, ValueError, AttributeError):
        return False
    return isinstance(found, list) and any(str(folder) in found for folder in folders)


def _accepted(definition: dict, environ: Mapping[str, str], folders: list[Path]) -> bool:
    path = record_path(definition, environ)
    form = definition.get("trust", {}).get("form")
    if form not in ("claude_json", "trusted_list") or path is None or not path.is_file():
        return False
    if form == "trusted_list":
        return _listed(path, folders[:1])
    try:
        projects = json.loads(path.read_text(encoding="utf-8")).get("projects", {})
    except (OSError, ValueError, AttributeError):
        return False
    return any(isinstance(projects.get(str(folder)), dict)
               and projects[str(folder)].get("hasTrustDialogAccepted") is True for folder in folders)


def trusted(definition: dict, home: Path, environ: Mapping[str, str]) -> bool:
    """Return whether the record trusts `home` or an ancestor up to the git root; a `none` step is always trusted."""
    if definition.get("trust", {"step": "none"})["step"] == "none":
        return True
    folders = [home, *home.parents]
    cut = next((number for number, folder in enumerate(folders) if (folder / ".git").exists()), 0)
    return _accepted(definition, environ, folders[:cut + 1])


def proves(definition: dict, main: Path, environ: Mapping[str, str]) -> bool:
    """Return whether the record lists the main checkout itself; an ancestor does not count."""
    return _accepted(definition, environ, [main])
