"""The state-machine core.

Satisfies R-LIB-060 (closed states and transitions, one stored field, named refusals, a table test), R-LIB-063
(the stored field is the state; a count or a time is not a state), and R-LIB-065 (a transition applies the field
changes it implies and reports each as a note, and contradictory values are a usage error).

Each owning module builds one Machine and is the only writer of its state field, through `transition`. The gate
compares a machine registered in `PUBLISHED` with the `Machine:` item of the same name in the specifications.
The owning module registers its machine with `register(table, PUBLISHED)`; building a machine registers nothing.

This module folds the case of a stored or a requested state and nothing more. A close match or an alias is
repaired by the input-repair step (L12) before a value reaches `transition`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .errors import FleetError, UsageError
from .records import note

ANY = "*"
ABSENT = "absent"
PUBLISHED: dict[str, "Machine"] = {}
_SNAKE = re.compile(r"[a-z][a-z0-9_]*\Z")
_COUNT_OR_TIME = re.compile(r"(?:^|_)(?:count|counter|time|timestamp)$|_at\Z")


class MachineDefinitionError(ValueError):
    """A table that breaks the rules of a machine; raised when the table is built."""

    def __init__(self, message: str, states: tuple[str, ...] = ()) -> None:
        """Record `states` when the defect is a non-final state with no way out and no waiting entry.

        pre: isinstance(message, str) and message != "" and isinstance(states, tuple)
        post: self.states == states
        """
        self.states = states
        super().__init__(message)


class MachineError(FleetError):
    """A state refusal. Exit 10 when a later call can clear it, and 1 when none can."""

    def __init__(self, code: str, subject: str, details: dict[str, object], exit_status: int) -> None:
        """Build the refusal from the closed code, the subject, the named fields, and the exit status.

        pre: isinstance(subject, str) and subject != "" and exit_status in (1, 10)
        post: self.exit_status == exit_status and self.subject == subject
        raises: ValueError
        """
        self.exit_status = exit_status
        self.details = {key: list(value) if isinstance(value, list) else value for key, value in details.items()}
        # `super().__init__` makes check-crosshair fail with a TypeError ("missing a required argument: 'subject'")
        # in every method that can raise this error, so the parent is named.
        FleetError.__init__(self, code, subject=subject)

    @property
    def exit_code(self) -> int:
        """Return 10 when a later call can clear this refusal, otherwise 1.

        pre: self.exit_status in (1, 10)
        post: __return__ == self.exit_status
        """
        return self.exit_status

    @property
    def retryable(self) -> bool:
        """Return whether a later call can clear this refusal.

        pre: self.exit_status in (1, 10)
        post: __return__ == (self.exit_status == 10)
        """
        return self.exit_status == 10

    def record(self) -> dict:
        """Return the error record, including the state fields this refusal names.

        pre: isinstance(self.subject, str)
        post: __return__["code"] == self.code and __return__["subject"] == self.subject
        post: __return__["retryable"] == self.retryable
        """
        result = super().record()
        for key, value in self.details.items():
            result[key] = list(value) if isinstance(value, list) else value
        return result


@dataclass(frozen=True)
class Transition:
    """One allowed change from `source` to `target` on `event`. A guarded one needs its guard named."""

    source: str
    target: str
    event: str
    guarded: bool = False


@dataclass(frozen=True)
class Effect:
    """Fields one transition clears or may set. A missing source, target, or event matches any."""

    clear: tuple[str, ...] = ()
    sets: tuple[str, ...] = ()
    source: str | None = None
    target: str | None = None
    event: str | None = None


def register(table: "Machine", registry: dict[str, "Machine"]) -> "Machine":
    """Add `table` to `registry` under its name; the owning module passes `PUBLISHED`.

    The gate compares each registered machine with its `Machine:` item. Registering the same machine twice is
    harmless; a different machine under a taken name is refused. The registry is a parameter so that no call
    writes module state the caller did not name.

    pre: isinstance(table, Machine)
    post: registry[table.name] is table
    raises: MachineDefinitionError
    """
    held = registry.get(table.name)
    if held is not None and held is not table:
        raise MachineDefinitionError(f"{table.name}: already registered by another machine")
    registry[table.name] = table
    return table


def is_count_or_time(name: str) -> bool:
    """Return whether `name` is a count or a time, which cannot be a state.

    pre: isinstance(name, str)
    post: isinstance(__return__, bool)
    """
    return _COUNT_OR_TIME.search(name) is not None


def rule(sources: str | tuple[str, ...], targets: str | tuple[str, ...], event: str,
         guarded: bool = False) -> tuple:
    """Return one table rule: every source to every target on `event`.

    `*` stands for every state. The source `absent` is an entry, how a new item gets its first state.
    A guarded rule is taken only when the caller names its event.

    pre: isinstance(event, str) and event != "" and isinstance(guarded, bool)
    post: len(__return__) == 4 and __return__[2] == event and __return__[3] == guarded
    """
    one = (sources,) if isinstance(sources, str) else tuple(sources)
    two = (targets,) if isinstance(targets, str) else tuple(targets)
    return one, two, event, guarded


def table_defects(name: str, states: tuple[str, ...], final: tuple[str, ...], rules: tuple,
                  waiting: dict[str, str] | None = None) -> tuple[str, ...]:
    """Return the non-final states that have no ordinary exit and no waiting entry.

    Any other broken table is a definition error, not one of these defects.

    pre: isinstance(name, str) and isinstance(states, tuple) and isinstance(final, tuple)
    pre: isinstance(rules, tuple)
    post: isinstance(__return__, tuple)
    raises: MachineDefinitionError
    """
    try:
        Machine(name, states, final, rules, waiting)
    except MachineDefinitionError as error:
        if error.states:
            return error.states
        raise
    return ()


def _builtin_effects(states: tuple[str, ...]) -> tuple[Effect, ...]:
    """Return the field effects every machine applies when it has the states they name."""
    found: list[Effect] = []
    if "blocked" in states:
        found.append(Effect(target="blocked", sets=("blocked_reason",)))
        found.append(Effect(source="blocked", clear=("blocked_reason",)))
    if "done" in states:
        found.append(Effect(target="done", clear=("claim",)))
    return tuple(found)


def _matches(effect: Effect, source: str, target: str, event: str | None) -> bool:
    """Return whether `effect` applies to this source, target, and event."""
    if effect.source not in (None, source):
        return False
    if effect.target not in (None, target):
        return False
    return effect.event in (None, event)


def _transition_key(item: Transition) -> tuple:
    return item.source, item.target, item.event, item.guarded


class Machine:
    """A closed set of states and transitions. Build it once, in the module that owns the field."""

    def __init__(self, name: str, states: tuple[str, ...], final: tuple[str, ...], rules: tuple,
                 waiting: dict[str, str] | None = None, effects: tuple[Effect, ...] = ()) -> None:
        """Build the table and reject a table that breaks the machine rules.

        pre: isinstance(name, str) and isinstance(states, tuple) and isinstance(final, tuple)
        pre: isinstance(rules, tuple) and isinstance(effects, tuple)
        post: self.name == name and self.states == states
        raises: MachineDefinitionError
        """
        if not isinstance(name, str) or not name:
            raise MachineDefinitionError("a machine needs a name")
        if not isinstance(states, tuple) or not isinstance(final, tuple) or not isinstance(rules, tuple):
            raise MachineDefinitionError(f"{name}: states, final, and rules are tuples")
        if not isinstance(effects, tuple) or any(not isinstance(effect, Effect) for effect in effects):
            raise MachineDefinitionError(f"{name}: effects is a tuple of effects")
        if waiting is None:
            waiting = {}
        elif not isinstance(waiting, dict):
            raise MachineDefinitionError(f"{name}: waiting is a mapping of state to limit")
        self.name = name
        self.states = states
        self.final = frozenset(final)
        self.waiting = dict(waiting)
        self.effects = _builtin_effects(states) + effects
        self.entries: tuple[tuple[str, str], ...] = ()
        self.transitions: tuple[Transition, ...] = ()
        self._validate(rules)

    def known(self, value: object) -> bool:
        """Return whether `value` is one of the states.

        pre: True
        post: __return__ == (value in self.states)
        """
        return value in self.states

    def allowed(self, current: str) -> tuple[str, ...]:
        """Return the sorted states that may follow `current` without naming a guard.

        pre: isinstance(current, str)
        post: list(__return__) == sorted(set(__return__))
        """
        found = {item.target for item in self.transitions if item.source == current and not item.guarded}
        return tuple(sorted(found))

    def read_state(self, item: dict, field: str = "state", subject: str | None = None) -> str:
        """Return the stored state, folded to the table's spelling, and ignore every other field.

        A value that is not a state, even after case folding, raises `state_unknown_value`. The read does
        not write `item` and does not look at a log.

        pre: isinstance(item, dict) and isinstance(field, str) and field != ""
        post: __return__ in self.states
        raises: MachineError
        """
        canonical = self._canonical(item.get(field))
        if canonical is None:
            raise self._unknown(item.get(field), subject)
        return canonical

    def enter(self, event: str, subject: str | None = None) -> str:
        """Return the state a new item takes on `event`.

        pre: isinstance(event, str) and event != ""
        post: __return__ in self.states
        raises: MachineError
        """
        for entry_event, target in self.entries:
            if entry_event == event:
                return target
        targets = tuple(sorted({target for _, target in self.entries}))
        raise MachineError(
            "transition_refused", subject or self.name,
            {"current": ABSENT, "requested": event, "allowed": list(targets)},
            10 if targets else 1)

    def check(self, current: str, requested: str, subject: str | None = None,
              guard: str | None = None, event: str | None = None) -> Transition:
        """Return the transition from `current` to `requested`.

        When several events join the two states, `event` names the one to take. A guarded transition is taken
        only when `guard` names its event. This does not write.

        pre: isinstance(requested, str)
        post: __return__.source in self.states and __return__.target in self.states
        raises: MachineError
        """
        canonical = self._canonical(current)
        if canonical is None:
            raise self._unknown(current, subject)
        wanted = self._folded(requested)
        found = self._take(canonical, wanted, guard, event, subject)
        if found is None:
            raise self._refused(canonical, wanted, subject)
        return found

    def transition(self, item: dict, requested: str, *, field: str = "state", subject: str | None = None,
                   guard: str | None = None, event: str | None = None, assigns: dict | None = None) -> list:
        """Move `item[field]` to `requested` and apply the field changes that move implies.

        When several events join the current and requested states, `event` names the one to take. Each
        implied change is a normalized note with step `derived`. A refusal writes nothing. A request that sets
        a field the move does not set, or one that no effect of this machine sets, writes nothing and is a
        usage error.

        pre: isinstance(item, dict) and isinstance(requested, str) and isinstance(field, str) and field != ""
        post: item[field] == self._canonical(requested)
        raises: MachineError, UsageError
        """
        raw = item.get(field)
        canonical = self._canonical(raw)
        if canonical is None:
            raise self._unknown(raw, subject)
        wanted = self._folded(requested)
        taken = self._take(canonical, wanted, guard, event, subject)
        given = self._assign_map(assigns, subject)
        if taken is None:
            raise self._refused(canonical, wanted, subject)
        bad = self._contradiction(canonical, wanted, taken.event, given)
        if bad is not None:
            raise UsageError(subject=subject or bad)
        updated = dict(item)
        notes = self._apply(updated, canonical, wanted, taken.event, given)
        updated[field] = wanted
        item.clear()
        item.update(updated)
        return notes

    def _validate(self, rules: tuple) -> None:
        self._check_state_names()
        known = set(self.states)
        self._check_final_and_waiting(known)
        self._check_effects(known)
        self._store_edges(self._expand(rules), known)
        self._check_exits()

    def _check_state_names(self) -> None:
        seen: set[str] = set()
        for state in self.states:
            if not isinstance(state, str) or _SNAKE.fullmatch(state) is None:
                raise MachineDefinitionError(f"{self.name}: {state!r} is not a lowercase snake_case state")
            if is_count_or_time(state):
                raise MachineDefinitionError(f"{self.name}: {state} is a count or a time, not a state")
            if state in seen:
                raise MachineDefinitionError(f"{self.name}: {state} is listed twice")
            seen.add(state)

    def _check_final_and_waiting(self, known: set[str]) -> None:
        extra = set(self.final) - known
        if extra:
            raise MachineDefinitionError(f"{self.name}: final states {sorted(extra)} are not states")
        bad_wait = set(self.waiting) - (known - set(self.final))
        if bad_wait:
            raise MachineDefinitionError(f"{self.name}: only a non-final state can wait, not {sorted(bad_wait)}")
        for state, limit in self.waiting.items():
            if not isinstance(limit, str) or not limit:
                raise MachineDefinitionError(f"{self.name}: {state} needs a waiting limit")

    def _check_effects(self, known: set[str]) -> None:
        for effect in self.effects:
            if not isinstance(effect.clear, tuple) or not isinstance(effect.sets, tuple):
                raise MachineDefinitionError(f"{self.name}: an effect lists its fields as a tuple")
            self._check_effect_fields(effect, known)

    def _check_effect_fields(self, effect: Effect, known: set[str]) -> None:
        for field in effect.clear + effect.sets:
            if not isinstance(field, str) or not field:
                raise MachineDefinitionError(f"{self.name}: an effect names a field")
        for label in (effect.source, effect.target):
            if label is not None and label not in known:
                raise MachineDefinitionError(f"{self.name}: an effect names {label}, which is not a state")
        if effect.event is not None and (not isinstance(effect.event, str) or not effect.event):
            raise MachineDefinitionError(f"{self.name}: an effect names an event")

    def _expand(self, rules: tuple) -> list[Transition]:
        found: list[Transition] = []
        for rule_row in rules:
            sources, targets, event, guarded = self._rule_parts(rule_row)
            source_names = self.states if ANY in sources else sources
            target_names = self.states if ANY in targets else targets
            for source in source_names:
                for target in target_names:
                    found.append(Transition(source, target, event, guarded))
        return found

    def _rule_parts(self, rule_row: object) -> tuple:
        if not isinstance(rule_row, tuple) or len(rule_row) != 4:
            raise MachineDefinitionError(f"{self.name}: a rule is sources, targets, event, and guarded")
        sources, targets, event, guarded = rule_row
        if not isinstance(sources, tuple) or not isinstance(targets, tuple) or not (
                all(isinstance(name, str) for name in sources) and all(isinstance(name, str) for name in targets)):
            raise MachineDefinitionError(f"{self.name}: a rule lists sources and targets")
        if not isinstance(event, str) or not event or not isinstance(guarded, bool):
            raise MachineDefinitionError(f"{self.name}: a rule names an event")
        return sources, targets, event, guarded

    def _store_edges(self, expanded: list[Transition], known: set[str]) -> None:
        entries: dict[str, str] = {}
        moves: list[Transition] = []
        for item in expanded:
            if item.source == ABSENT:
                self._add_entry(entries, item, known)
                continue
            if item.source not in known or item.target not in known:
                raise MachineDefinitionError(f"{self.name}: {item.source} to {item.target} is outside the table")
            moves.append(item)
        self.entries = tuple(sorted(entries.items()))
        self.transitions = tuple(sorted(moves, key=_transition_key))

    def _add_entry(self, entries: dict[str, str], item: Transition, known: set[str]) -> None:
        if item.target not in known:
            raise MachineDefinitionError(f"{self.name}: an entry targets {item.target!r}, which is not a state")
        previous = entries.get(item.event)
        if previous is not None and previous != item.target:
            raise MachineDefinitionError(f"{self.name}: {item.event} enters both {previous} and {item.target}")
        entries[item.event] = item.target

    def _check_exits(self) -> None:
        stuck: list[str] = []
        for state in self.states:
            unguarded = [item for item in self.transitions if item.source == state and not item.guarded]
            if state in self.final:
                if unguarded:
                    raise MachineDefinitionError(f"{self.name}: the final state {state} has an exit")
                continue
            way_out = [item for item in unguarded if item.target != state]
            if not way_out and state not in self.waiting:
                stuck.append(state)
        if stuck:
            joined = ", ".join(stuck)
            raise MachineDefinitionError(
                f"{self.name}: {joined} is neither final nor has a way out", tuple(stuck))

    def _canonical(self, value: object) -> str | None:
        if isinstance(value, str) and value in self.states:
            return value
        if not isinstance(value, str):
            return None
        folded = value.casefold()
        matches = [state for state in self.states if state.casefold() == folded]
        if len(matches) == 1:
            return matches[0]
        return None

    def _folded(self, requested: str) -> str:
        """Return the requested state in the table's spelling, or the value as given when it is no state."""
        canonical = self._canonical(requested)
        return requested if canonical is None else canonical

    def _unknown(self, value: object, subject: str | None) -> MachineError:
        return MachineError(
            "state_unknown_value", subject or self.name,
            {"value": value, "allowed": sorted(self.states)}, 10)

    def _refused(self, current: str, requested: str, subject: str | None) -> MachineError:
        # Exit 10 when some later call can reach the requested state, otherwise 1.
        exit_status = 10 if self._later_call_can_clear(current, requested) else 1
        return MachineError(
            "transition_refused", subject or self.name,
            {"current": current, "requested": requested, "allowed": list(self.allowed(current))},
            exit_status)

    def _event_refused(self, current: str, requested: str, events: list[str],
                       subject: str | None) -> MachineError:
        """Refuse a move whose event is missing or wrong, naming the events that would be taken."""
        return MachineError(
            "transition_refused", subject or self.name,
            {"current": current, "requested": requested, "allowed": list(self.allowed(current)),
             "events": events}, 10)

    def _later_call_can_clear(self, current: str, requested: str) -> bool:
        if requested not in self.states:
            return False
        if any(item.source == current and item.target == requested and item.guarded for item in self.transitions):
            return True
        seen: set[str] = set()
        pending = [item.target for item in self.transitions if item.source == current]
        while pending:
            state = pending.pop()
            if state in seen:
                continue
            seen.add(state)
            if any(item.source == state and item.target == requested for item in self.transitions):
                return True
            pending.extend(item.target for item in self.transitions if item.source == state)
        return False

    def _take(self, current: str, requested: str, guard: str | None, event: str | None,
              subject: str | None) -> Transition | None:
        matches = [item for item in self.transitions if item.source == current and item.target == requested]
        ordinary = sorted((item for item in matches if not item.guarded), key=lambda item: item.event)
        events = sorted({item.event for item in ordinary})
        if event is not None:
            named = [item for item in ordinary if item.event == event]
            if named:
                return named[0]
            if ordinary:
                raise self._event_refused(current, requested, events, subject)
        elif len(events) > 1:
            raise self._event_refused(current, requested, events, subject)
        elif ordinary:
            return ordinary[0]
        if guard is None:
            return None
        guarded = sorted(
            (item for item in matches if item.guarded and item.event == guard), key=lambda item: item.event)
        if guarded and event is not None and event != guarded[0].event:
            raise self._event_refused(current, requested, [guarded[0].event], subject)
        if guarded:
            return guarded[0]
        return None

    def _assign_map(self, assigns: dict | None, subject: str | None) -> dict:
        if assigns is None:
            return {}
        if not isinstance(assigns, dict) or any(not isinstance(key, str) or not key for key in assigns):
            raise UsageError(subject=subject or self.name)
        return assigns

    def _contradiction(self, source: str, target: str, event: str | None, assigns: dict) -> str | None:
        """Return the first assigned field this move does not set: a contradiction or a field no effect sets."""
        settable = {field for effect in self.effects if _matches(effect, source, target, event)
                    for field in effect.sets}
        for field in sorted(assigns):
            if field not in settable:
                return field
        return None

    def _apply(self, item: dict, source: str, target: str, event: str, assigns: dict) -> list:
        matching = [effect for effect in self.effects if _matches(effect, source, target, event)]
        settable = {field for effect in matching for field in effect.sets}
        clearing = self._cleared_fields(matching, event)
        notes = []
        for field in clearing:
            if field in settable or field not in item:
                continue
            notes.append(note("normalized", switch=field, old=item.pop(field), step="derived"))
        for field in sorted(assigns):
            notes.extend(self._assign_field(item, field, assigns[field]))
        return notes

    def _cleared_fields(self, matching: list[Effect], event: str) -> list[str]:
        clearing: list[str] = []
        for effect in matching:
            for field in effect.clear:
                if field not in clearing:
                    clearing.append(field)
        if event != "reopen":
            return clearing
        for effect in self.effects:
            if effect.target != "done":
                continue
            for field in effect.sets:
                if field not in clearing:
                    clearing.append(field)
        return clearing

    def _assign_field(self, item: dict, field: str, new: object) -> list:
        if field in item and item[field] == new:
            return []
        old = item.get(field)
        item[field] = new
        return [note("normalized", switch=field, old=old, new=new, step="derived")]
