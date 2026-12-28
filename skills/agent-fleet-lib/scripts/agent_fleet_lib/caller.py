"""Who is calling: the agent whose home holds the working directory, and its fleet, as `name@fleet`.

Satisfies R-FLEET-069 and R-PEER-004 (the agent is found from the working directory with no option naming it:
the nearest agent home under `layout.agents_file`, a `+<lane>` folder allowed just before the name component, a
subfolder of a home is the same agent, a lane or `_` data folder is not a home), R-PEER-012 (the name is matched
to the agents map in any case, and the map key's spelling is kept), R-FLEET-218 and R-ROLE-019 (the fleet is the
loaded configuration's fleet), R-FMT-018 (the address form `name@fleet`), R-FMT-033 and R-FMT-034 (the caller is
also one identity record `name`, `fleet`, `type`, and `tui`, for history `by`, interim `applied_by`, and claim
`by`). The `type` is the agents map entry's `type`, else its `role` when that is an installed agent type; it is
checked against the closed list of the agent definitions and the built-in types (`identity.agent_types`).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .errors import FleetError, remedy
from .fleet_config import FLEET_VARIABLE, FleetConfig
from .records import note
from .identity import TUI_PATTERN, agent_types, check_name, definitions_folder, definitions_source
from .input_repair import MAX_CANDIDATES


SKILLS_ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class Caller:
    """The calling agent: its name as the agents map spells it, fleet, `name@fleet` address, type, and TUI name."""

    name: str
    fleet: str
    address: str
    type: str
    tui: str | None = None

    def record(self) -> dict:
        """Return the stored identity record: `name`, `fleet`, `type`, and `tui` when it is known."""
        result = {"name": self.name, "fleet": self.fleet, "type": self.type}
        if self.tui is not None:
            result["tui"] = self.tui
        return result


def _unknown(message: str, config: FleetConfig, subject: object) -> FleetError:
    names = sorted(config.agents)
    return FleetError("caller_unknown", message, subject=str(subject), candidates=names[:MAX_CANDIDATES],
                      candidates_total=len(names), remedies=[remedy("run the command from an agent's own folder")])


def _relative(config: FleetConfig, cwd: Path) -> tuple[str, ...]:
    for base, here in ((config.work_root, cwd), (config.work_root.resolve(), cwd.resolve())):
        if here.is_relative_to(base):
            return here.relative_to(base).parts
    raise _unknown(f"{cwd} is outside the work root {config.work_root}", config, cwd)


def agent_name(config: FleetConfig, cwd: Path) -> str:
    """Return the agents map key whose home holds `cwd`, or raise `caller_unknown` listing the known agents."""
    parts = [part.lower() for part in _relative(config, cwd)]
    before, after = config.home_pattern()
    start = len(before)
    if parts[:start] == before:
        if len(parts) > start and parts[start].startswith("+"):
            start += 1
        name = parts[start] if len(parts) > start else ""
        tail = parts[start + 1:start + 1 + len(after)]
        key = config.entry_key(name) if name and not name.startswith(("_", "+")) and tail == after else None
        if key is not None:
            return key
    raise _unknown(f"{cwd} is not inside the home of a configured agent", config, cwd)


def _type_of(config: FleetConfig, name: str, types: frozenset[str]) -> str:
    entry = config.agents[name]
    for candidate in (entry.get("type"), entry.get("role")):
        if candidate in types:
            return candidate
    raise FleetError("agent_type_unknown", f"the agent type of {name} is not known: set `type` on its entry in the "
                     "agents map to an installed agent type", subject=name, candidates=sorted(types),
                     remedies=[remedy(f"set `type` on {name} in the agents map")])


def identify(config: FleetConfig, cwd: Path, types: frozenset[str] | None = None,
             notes: list[dict] | None = None) -> Caller:
    """Return the caller: the agent of `cwd`, the fleet of the configuration, and its identity record fields.

    A mixed-case agents-map name is folded to lowercase, with a `case_fold` repair note in `notes`.

    `types` is the closed list of agent types; the default reads the agent definitions folder named by the
    configuration key `agent_types.source`, else the folder `agent_sources` beside the skills root.
    """
    key = agent_name(config, cwd)
    name = key.lower()
    if name != key and notes is not None:
        notes.append(note("repaired", switch="agents", old=key, new=name, step="case_fold"))
    if config.fleet is None:
        raise _unknown(f"the fleet of {name} is unknown: name it with --fleet, {FLEET_VARIABLE}, or the fleet key",
                       config, name)
    check_name(name)
    if types is None:
        source = definitions_folder(SKILLS_ROOT, config.body.get("agent_types", {}).get("source"))
        types = agent_types(definitions_source(source, notes))
    tui = config.agents[key].get("tui")
    return Caller(name, config.fleet, f"{name}@{check_name(config.fleet, 'fleet')}", _type_of(config, key, types),
                  tui if isinstance(tui, str) and TUI_PATTERN.fullmatch(tui) else None)
