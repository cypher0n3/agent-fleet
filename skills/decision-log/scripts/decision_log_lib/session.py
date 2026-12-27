"""What one command run knows: the log's path, the environment, the clock, and the notes it collected.

Satisfies R-OUT-011 (a value the tool defaulted, normalized, or repaired is a note record in the one output
document), R-FMT-018 and R-FMT-019 (a bare name is resolved to `name@fleet` before it is stored), R-FLEET-075
(the pane that recorded a change comes from `HERDR_PANE_ID`).

The fleet of a bare name is `FLEET_MONITOR_FLEET`, else the fleet of the selected fleet configuration (R-FLEET-218),
else the log's own identifier when that is a valid fleet name. The recording agent (`recorded_by.agent`) is the
agent whose home holds the working directory, found by the shared `caller` module (R-FLEET-069).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from agent_fleet_lib import caller, fleet_config, identity, records, time_forms
from agent_fleet_lib.errors import FleetError

NO_FLEET = "no fleet is known for this log; write the name as name@fleet"


@dataclass
class Session:
    """The path of the log, the environment, the clock, and the notes of one run."""

    path: Path
    environ: Mapping[str, str]
    clock: Callable[[], datetime] = time_forms.now_datetime
    notes: list[dict] = field(default_factory=list)
    log_id: str | None = None
    config: fleet_config.FleetConfig | None = None
    cwd: Path | None = None

    def now(self) -> datetime:
        """Return the current instant."""
        return self.clock()

    def stamp(self) -> str:
        """Return the current instant in the stored form."""
        return time_forms.format_instant(self.now())

    def note(self, code: str, switch: str | None = None, old: object = None, new: object = None,
             step: str | None = None) -> None:
        """Collect one note record."""
        self.notes.append(records.note(code, switch, None, old, new, step))

    def fleet(self) -> str | None:
        """Return the fleet that completes a bare name, or None when none is known."""
        named = self.environ.get("FLEET_MONITOR_FLEET") or (self.config.fleet if self.config else None)
        if named:
            return named
        return self.log_id if self.log_id and identity.NAME_PATTERN.fullmatch(self.log_id) else None

    def address(self, text: str, switch: str) -> str:
        """Return the `name@fleet` form of a typed name or address, noting a change; refuse a bad one, retryably."""
        given = text.strip()
        try:
            fleet = self.fleet()
            if "@" not in given and fleet is None:
                raise FleetError("identity_invalid", f"{switch} {NO_FLEET}", subject=given)
            result = identity.resolve(given.lower(), fleet)
        except FleetError as error:
            error.details["switch"] = switch
            raise
        if result != text:
            self.note("normalized", switch, text, result)
        return result

    def recorder(self, by: str | None) -> str | None:
        """Return who recorded a change: the `--by` address, or None when nobody said."""
        return self.address(by, "--by") if by else None

    def agent(self) -> str | None:
        """Return the `name@fleet` address of the agent whose home holds the working directory, else None."""
        if self.cwd is None:
            return None
        try:
            config = self.config or fleet_config.load(None, self.environ, self.cwd)
            if config.fleet is None and self.fleet():
                config = fleet_config.FleetConfig(config.work_root, config.path, self.fleet(), config.body)
            return caller.identify(config, self.cwd).address
        except FleetError:
            return None

    def pane(self) -> str | None:
        """Return the herdr pane id of the caller, or None outside herdr."""
        return self.environ.get("HERDR_PANE_ID") or None
