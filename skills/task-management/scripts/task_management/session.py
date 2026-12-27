"""What one run of `todos.py` knows: the board file, who is calling, the clock, the agent types, and the notes.

Satisfies R-TODOS-002 (the board file is `--file`, else `TODOS_FILE`, else `todos.yaml` here), R-OUT-011 (every
repair, default, or normalisation is a note in the one output document), R-FMT-019 (a bare name is resolved to
`name@fleet` on input), R-FMT-033 (an actor is stored as an identity record), P-16 and R-PEER-006 (a start
records a claim only when the caller is identified in a fleet).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from agent_fleet_lib import identity, records, time_forms

DEFAULT_FILE = "todos.yaml"
LOCAL_FLEET = "local"
LOCAL_CALLER = {"name": "operator", "fleet": LOCAL_FLEET, "type": "human"}


@dataclass(frozen=True)
class Caller:
    """The identified caller: its identity record, and the lane it belongs to in the fleet configuration."""

    record: dict
    lane: str | None = None


@dataclass
class Repairs:
    """What the last read of the board repaired: its text as it was, and the tasks whose history disagrees."""

    original: str | None = None
    conflicts: dict[str, dict] = field(default_factory=dict)


@dataclass
class Session:
    """The run state that commands share; tests pass their own clock, environment, and agent types."""

    path: Path
    caller: Caller | None = None
    environment: Mapping[str, str] = field(default_factory=dict)
    clock: Callable[[], datetime] = time_forms.now_datetime
    type_source: identity.TypeSource = field(default=lambda: [])
    notes: list = field(default_factory=list)
    repairs: Repairs = field(default_factory=Repairs)

    @property
    def by(self) -> dict:
        """The identity record stored as the actor of a change: the caller, else the local operator (R-FMT-033)."""
        return dict(self.caller.record if self.caller else LOCAL_CALLER)

    @property
    def in_fleet(self) -> bool:
        """Whether the caller was identified as an agent of a fleet."""
        return self.caller is not None

    @property
    def fleet(self) -> str | None:
        """The caller's fleet, when the caller was identified."""
        return self.caller.record["fleet"] if self.caller else None

    @property
    def lane(self) -> str | None:
        """The lane the caller belongs to, when it has one."""
        return self.caller.lane if self.caller else None

    def now(self) -> str:
        """Return the current instant in the stored form."""
        return time_forms.format_instant(self.clock())

    def types(self) -> frozenset[str]:
        """Return the closed list of identity types: the agent types, `human`, and `lane`."""
        return identity.agent_types(self.type_source)

    def note(self, code: str, switch: str | None = None, file: str | None = None, old: object = None,
             new: object = None) -> None:
        """Add one note record to the document this run prints."""
        self.notes.append(records.note(code, switch, file, old, new))

    def attach(self, document: dict) -> dict:
        """Return the document with this run's notes, when there are any."""
        if self.notes:
            document["notes"] = list(self.notes)
        return document


def board_path(given: str | None, environment: Mapping[str, str]) -> Path:
    """Return the board file: `--file`, else `$TODOS_FILE`, else `todos.yaml` in the current directory."""
    return Path(given or environment.get("TODOS_FILE") or DEFAULT_FILE)
