"""The raw-herdr audit the captain's kickoff runs.

Satisfies R-FLEET-027 and docs/specs/agent-fleet.md#documented-direct-herdr-last-resort: a search of the agent homes
for `herdr agent prompt`, `send-text`, and `herdr pane run`, each hit named by `path:line`. A hit is a documented
exception only when its line carries `fleet-send-exception: <id>` and the `send_exceptions` map of the monitor state
file holds that id with a target, a wrapper error, and a final result (`delivered` or `not-delivered`); every other
hit is unexplained, and a mention of the wrapper never exempts a line. An empty `unexplained` list is a pass.

A file is read only as far as the bounds allow (a size and a file count, so a hostile or huge folder cannot stall
kickoff), a link is never followed, and an inbox folder is skipped because its files are messages, not agent code.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator, Mapping
from pathlib import Path

from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fleet_config import FleetConfig

from . import inbox, monitor_state, state_paths

RAW_CALL = re.compile(r"herdr\s+agent\s+prompt|send-text|herdr\s+pane\s+run")
MARKER = re.compile(r"fleet-send-exception:[ \t]*([A-Za-z0-9][A-Za-z0-9_.-]*)")
FINAL_RESULTS = ("delivered", "not-delivered")
MAX_FILES = 5000
MAX_BYTES = 1_000_000


def _homes(config: FleetConfig) -> list[Path]:
    return [inbox.locate(config, key).home for key in config.agents]


def _files(homes: list[Path], skip: set[str]) -> Iterator[Path]:
    for home in homes:
        for folder, names, files in os.walk(home):
            names[:] = sorted(name for name in names if name not in skip and not name.startswith("."))
            for name in sorted(files):
                path = Path(folder) / name
                if not path.is_symlink():
                    yield path


def _hits(config: FleetConfig) -> tuple[list[tuple[Path, int, str]], int, bool]:
    """Return the hits as `(file, line number, line)`, the number of files read, and whether the file bound was hit."""
    found: list[tuple[Path, int, str]] = []
    count = 0
    skip = {Path(inbox.locate(config, key).inbox).name for key in config.agents} | {inbox.READ_FOLDER}
    for path in _files(_homes(config), skip):
        if count >= MAX_FILES:
            return found, count, True
        count += 1
        try:
            if path.stat().st_size > MAX_BYTES:
                continue
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        found += [(path, number, line) for number, line in enumerate(text.splitlines(), 1) if RAW_CALL.search(line)]
    return found, count, False


def _records(config: FleetConfig, environ: Mapping[str, str], problems: list[FleetError]) -> dict:
    """Return the `send_exceptions` map of the monitor state; none exists before a daemon has written one."""
    path = state_paths.state_file(environ, str(config.fleet))
    if not path.is_file():
        return {}
    try:
        return monitor_state.load(path)["send_exceptions"]
    except FleetError as error:
        problems.append(error)
        return {}


def _classify(line: str, records: dict) -> tuple[str, str]:
    """Return the id (empty without a marker) and the reason code of one hit; `documented` is the exemption."""
    marker = MARKER.search(line)
    if marker is None:
        return "", "no_marker"
    record = records.get(marker.group(1))
    if record is None:
        return marker.group(1), "no_record"
    if not record.get("target") or not record.get("wrapper_error"):
        return marker.group(1), "incomplete_record"
    if record.get("result") not in FINAL_RESULTS:
        return marker.group(1), "result_not_final"
    return marker.group(1), "documented"


def run(config: FleetConfig, environ: Mapping[str, str], problems: list[FleetError]) -> dict:
    """Return the audit: `status`, the two hit lists, and how many files were read."""
    hits, files, limited = _hits(config)
    records = _records(config, environ, problems)
    unexplained: list[dict] = []
    documented: list[dict] = []
    for path, number, line in hits:
        marker_id, reason = _classify(line, records)
        place = f"{path.relative_to(config.work_root)}:{number}"
        if reason == "documented":
            documented.append({"at": place, "id": marker_id, "reason": reason})
        else:
            unexplained.append({"at": place, **({"id": marker_id} if marker_id else {}), "reason": reason})
    return {"status": "flagged" if unexplained else "pass", "unexplained": unexplained,
            "documented_exceptions": documented, "scanned": {"files": files, "limit_reached": limited}}
