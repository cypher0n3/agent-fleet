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

from agent_fleet_lib import caller, closed_lists, fleet_config, identity, records, time_forms
from agent_fleet_lib.address import NAME_PATTERN
from agent_fleet_lib.errors import FleetError, remedy

NO_FLEET = "no fleet is known for this log; write the name as name@fleet"


@dataclass(frozen=True)
class Setting:
    """Where the command ran: the selected fleet configuration, the working directory, and the `--fleet` name."""

    config: fleet_config.FleetConfig | None = None
    cwd: Path | None = None
    fleet_name: str | None = None


@dataclass
class Session:
    """The path of the log, the environment, the clock, and the notes of one run."""

    path: Path
    environ: Mapping[str, str]
    clock: Callable[[], datetime] = time_forms.now_datetime
    notes: list[dict] = field(default_factory=list)
    log_id: str | None = None
    setting: Setting = field(default_factory=Setting)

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
        named = (self.setting.fleet_name or (self.setting.config.fleet if self.setting.config else None)
                 or self.environ.get("FLEET_MONITOR_FLEET"))
        if named:
            return named
        return self.log_id if self.log_id and NAME_PATTERN.fullmatch(self.log_id) else None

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

    def _config(self) -> fleet_config.FleetConfig | None:
        """Return the fleet configuration, completed with the known fleet name, or None outside a fleet."""
        if self.setting.cwd is None:
            return None
        try:
            setting = self.setting
            config = setting.config or fleet_config.load(None, self.environ, setting.cwd, setting.fleet_name)
        except FleetError as error:
            if error.code == "work_root_not_found":
                return None
            raise
        if config.fleet is None and self.fleet():
            config = fleet_config.FleetConfig(config.work_root, config.path, self.fleet(), config.body)
        return config

    def _caller(self) -> caller.Caller | None:
        """Return the agent whose home holds the working directory, or None."""
        config = self._config()
        try:
            return caller.identify(config, self.setting.cwd, notes=self.notes) if config else None
        except FleetError as error:
            if error.code == "caller_unknown":
                return None
            raise

    def agent(self) -> str | None:
        """Return the `name@fleet` address of the agent whose home holds the working directory, else None."""
        found = self._caller()
        return found.address if found else None

    def _identity(self, address: str) -> dict:
        """Return the identity record of `name@fleet`: a reserved operator name is a human, else the agents map says."""
        name, fleet = identity.parse_address(address)
        if identity.is_reserved(name):
            return identity.make_identity(name, fleet, "human", closed_lists.BUILTIN_TYPES).record()
        config = self._config()
        entry = config.agents.get(config.entry_key(name) or "", {}) if config else {}
        folder = identity.definitions_folder(caller.SKILLS_ROOT, (config.body if config else {})
                                             .get("agent_types", {}).get("source"))
        found = entry.get("type")
        if found is None or found not in identity.agent_types(identity.definitions_source(folder)):
            raise FleetError("agent_type_unknown", f"--by {address}: its agent type is not known; name an agent of the "
                             "agents map, whose entry sets `type`, or run from the agent's folder", subject=address,
                             switch="--by")
        return identity.make_identity(name, fleet, found, identity.agent_types(identity.definitions_source(folder)),
                                      entry.get("tui")).record()

    def recorder(self, by: str | None) -> dict:
        """Return the identity record of who acted: the `--by` agent, else the caller; refuse when neither is known."""
        if by:
            return self._identity(self.address(by, "--by"))
        found = self._caller()
        if found is None:
            raise FleetError("input_invalid", "who is acting is not known: this is not run from an agent's folder, "
                             "and no --by was given", subject="--by", switch="--by",
                             remedies=[remedy("name the actor", ["--by", "NAME@FLEET"])])
        return found.record()

    def pane(self) -> str | None:
        """Return the herdr pane id of the caller, or None outside herdr."""
        return self.environ.get("HERDR_PANE_ID") or None
