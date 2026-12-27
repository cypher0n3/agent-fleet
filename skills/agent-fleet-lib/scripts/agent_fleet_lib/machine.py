"""A small explicit state-machine framework.

Satisfies R-STATE-001 (closed states), R-STATE-002 (closed transitions), R-STATE-004 (one state field),
R-STATE-005 (a refused transition names current, requested, and allowed), R-STATE-006 (an unknown stored
state is an error, never a default), R-STATE-015 (every state is final or has a way out; waiting states
say what ends the wait).

A final state has no ordinary way out. It may have a guarded transition, such as a reopen, which a
caller takes only by naming the guard.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from .errors import FleetError

ANY = "*"


class MachineDefinitionError(ValueError):
    """A table that breaks the rules of a machine; raised when the table is built."""


@dataclass(frozen=True)
class Transition:
    """One allowed change from `source` to `target`, caused by `event`."""

    source: str
    target: str
    event: str


def rule(sources: str | Iterable[str], targets: str | Iterable[str], event: str) -> tuple:
    """Return one table rule: every source to every target on `event`; `*` stands for every state."""
    one = (sources,) if isinstance(sources, str) else tuple(sources)
    two = (targets,) if isinstance(targets, str) else tuple(targets)
    return one, two, event


class Machine:
    """A closed set of states and transitions; build it once, in one module."""

    def __init__(self, name: str, states: Iterable[str], final: Iterable[str], rules: Iterable[tuple], *,
                 waiting: dict[str, str] | None = None, entries: Iterable[tuple[str, str]] = (),
                 guarded: Iterable[str] = ()) -> None:
        self.name = name
        self.states = tuple(states)
        self.final = frozenset(final)
        self.waiting = dict(waiting or {})
        self.guarded = frozenset(guarded)
        self.entries = frozenset(entries)
        self.transitions = frozenset(self._expand(rules))
        self._validate()

    def _expand(self, rules: Iterable[tuple]) -> Iterable[Transition]:
        for sources, targets, event in rules:
            for source in self.states if ANY in sources else sources:
                for target in self.states if ANY in targets else targets:
                    yield Transition(source, target, event)

    def _validate(self) -> None:
        known = set(self.states)
        if len(known) != len(self.states):
            raise MachineDefinitionError(f"{self.name}: a state is listed twice")
        if not self.final <= known:
            raise MachineDefinitionError(f"{self.name}: final states {sorted(self.final - known)} are not states")
        if not set(self.waiting) <= known - self.final:
            raise MachineDefinitionError(f"{self.name}: only a non-final state can wait")
        for item in self.transitions:
            if item.source not in known or item.target not in known:
                raise MachineDefinitionError(f"{self.name}: {item} names a state outside the table")
        for _, target in self.entries:
            if target not in known:
                raise MachineDefinitionError(f"{self.name}: an entry targets {target!r}, which is not a state")
        for state in self.states:
            ordinary = [item for item in self.transitions
                        if item.source == state and item.target != state and item.event not in self.guarded]
            if state in self.final and ordinary:
                raise MachineDefinitionError(f"{self.name}: the final state {state} has a way out")
            if state not in self.final and not ordinary:
                raise MachineDefinitionError(f"{self.name}: the state {state} is neither final nor has a way out")

    def known(self, value: object) -> bool:
        """Return whether value is one of the states."""
        return value in self.states

    def allowed(self, current: str) -> tuple[str, ...]:
        """Return the sorted states that may follow `current` without a guard."""
        return tuple(sorted({item.target for item in self.transitions
                             if item.source == current and item.event not in self.guarded}))

    def require_known(self, value: object, subject: object = None) -> str:
        """Return a stored state value, or raise `state_unknown_value` naming the subject and the allowed states."""
        if not self.known(value):
            raise FleetError("state_unknown_value", f"{value!r} is not a state of {self.name}", subject=subject,
                             value=value, allowed=sorted(self.states))
        return str(value)

    def enter(self, event: str, subject: object = None) -> str:
        """Return the state a new item starts in on `event`, or raise `transition_refused` from `absent`."""
        for entry_event, target in self.entries:
            if entry_event == event:
                return target
        raise FleetError("transition_refused", f"{self.name} has no entry on {event}", subject=subject,
                         current="absent", requested=event, allowed=sorted(name for name, _ in self.entries))

    def check(self, current: str, requested: str, *, subject: object = None, guard: str | None = None,
              exit_code: int = 1) -> Transition:
        """Return the transition from `current` to `requested`, or raise `transition_refused`.

        A guarded transition is taken only when `guard` names its event. The refusal holds the subject,
        the current and requested states, and the sorted states that are allowed next.
        """
        self.require_known(current, subject)
        for item in self.transitions:
            if item.source == current and item.target == requested and (
                    item.event not in self.guarded or item.event == guard):
                return item
        guarded = sorted({item.target for item in self.transitions
                          if item.source == current and item.event in self.guarded})
        details = {"guarded": guarded} if guarded else {}
        raise FleetError("transition_refused", f"{self.name} cannot change from {current} to {requested}",
                         subject=subject, exit_code=exit_code, current=current, requested=requested,
                         allowed=list(self.allowed(current)), **details)

    def transition(self, item: dict, requested: str, *, field: str = "state", subject: object = None,
                   guard: str | None = None, exit_code: int = 1) -> Transition:
        """Move `item[field]` to `requested` when the table allows it; a refusal writes nothing."""
        taken = self.check(item.get(field), requested, subject=subject, guard=guard, exit_code=exit_code)
        item[field] = requested
        return taken
