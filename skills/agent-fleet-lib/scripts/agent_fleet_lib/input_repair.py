"""Deterministic repair of bad command input, before any refusal.

Satisfies owner ruling OQ-05 (repair first; a refusal caused by bad input is retryable), R-OUT-011 (each repair
is a note with a step token), R-OUT-008 and R-OUT-009 (a refusal is an error record with candidates and a
remedy, apart from the reason), R-OUT-013 (no meaning is read from wording).

Repair follows xorc and is deterministic only. The steps, in order, are:

- keys: `case_fold`, `separator_fold` (`-` and spaces read as `_`), `key_synonym` (the command's own table),
  then `unknown_key_stripped`; a null value is `null_stripped`.
- values of a closed list: `case_fold`, `separator_fold`, `alias_dictionary` (the versioned list in
  `assets/aliases.yaml`).
- a missing key: `default_filled`, only from a default the command's specification declares.

- `close_match` (owner rulings Q-DYM and Q-DYM-2, a narrow amendment to OQ-05a): a value of at least
  MIN_CLOSE_LENGTH characters that no step maps, and that is one edit (insert, delete, substitute, or swap of two
  neighbours) from exactly one allowed value, is read as that value. A field marked `exact` is never corrected, and
  two values one edit away are an ambiguity that is refused with both as candidates. A switch name is never
  corrected (BR-02): its close names are candidates only.

There is no other fuzzy matching, no invented value, and no guessed default. A value that no step maps is refused
with the steps tried and candidates: the allowed values that difflib finds close, at most MAX_CANDIDATES, or all
of them when none is close and there are at most MAX_WHOLE_LIST.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field

from .assets import load_asset
from .errors import FleetError, remedy
from .records import note

MAX_CANDIDATES = 5
MAX_WHOLE_LIST = 12
MIN_CLOSE_LENGTH = 5
KEY_STEPS = ["punctuation_strip", "case_fold", "separator_fold", "key_synonym"]
VALUE_STEPS = ["punctuation_strip", "case_fold", "separator_fold", "alias_dictionary"]
WRAPPERS = " \t\r\n`'\"*<>()[]{}:;,."


class _Missing:
    """The type of MISSING: a field that declares no default."""


MISSING = _Missing()


def strip_wrappers(text: str) -> str:
    """Return text without the whitespace, quotes, backticks, brackets, and punctuation around it."""
    return text.strip(WRAPPERS)


def fold(text: str) -> str:
    """Return text in lowercase with `-` and spaces read as `_`, the form every comparison uses."""
    return text.strip().lower().replace("-", "_").replace(" ", "_")


@dataclass(frozen=True)
class Field:
    """One argument key of a command: its closed list of values if it has one, its alias domain, and its rule."""

    name: str
    allowed: tuple[str, ...] | None = None
    alias_domain: str | None = None
    default: object = MISSING
    required: bool = False
    exact: bool = False  # ids, delete targets, agent and fleet names, --force: a close match is only a candidate


@dataclass(frozen=True)
class CommandSpec:
    """The argument keys of one command, and its own key synonyms (folded synonym to field name)."""

    name: str
    fields: tuple[Field, ...]
    synonyms: dict[str, str] = field(default_factory=dict)
    changes: bool = False  # a command that changes something refuses an unknown key; a read-only one strips it

    def __post_init__(self) -> None:
        names = {item.name for item in self.fields}
        for synonym, target in self.synonyms.items():
            if target not in names or synonym != fold(synonym):
                raise ValueError(f"{self.name}: the synonym {synonym!r} must be folded and name a field")


@dataclass(frozen=True)
class Repaired:
    """The repaired arguments and the note of each repair."""

    arguments: dict
    notes: list[dict]


def load_dictionary() -> dict:
    """Read and check the alias dictionary: a version and, for each domain, folded aliases to values."""
    data = load_asset("aliases.yaml")
    if not isinstance(data.get("version"), int):
        raise ValueError("the alias dictionary needs an integer version")
    for domain, aliases in data["values"].items():
        for alias in aliases:
            if alias != fold(alias):
                raise ValueError(f"{domain}: the alias {alias!r} is not in folded form")
    return data


DICTIONARY = load_dictionary()


def candidates_for(text: str, names: list[str]) -> list[str]:
    """Return the names close to `text`: difflib matches, at most MAX_CANDIDATES, else every name if few."""
    close = difflib.get_close_matches(text, sorted(names), n=MAX_CANDIDATES)
    return close or (list(names) if len(names) <= MAX_WHOLE_LIST else [])


def _one_edit(first: str, second: str) -> bool:
    """Return whether the texts differ by one insert, delete, substitution, or swap of two neighbours."""
    if first == second or abs(len(first) - len(second)) > 1:
        return False
    if len(first) != len(second):
        short, long = sorted((first, second), key=len)
        return any(long[:index] + long[index + 1:] == short for index in range(len(long)))
    differing = [index for index in range(len(first)) if first[index] != second[index]]
    if len(differing) == 1:
        return True
    low, high = differing[0], differing[-1]
    return len(differing) == 2 and high == low + 1 and first[low] == second[high] and first[high] == second[low]


def one_edit_names(text: str, names: list[str]) -> list[str]:
    """Return the names a single edit from `text`; none for a text shorter than MIN_CLOSE_LENGTH (Q-DYM-2)."""
    if len(text) < MIN_CLOSE_LENGTH:
        return []
    return [name for name in names if _one_edit(text, fold(name))]


def _unknown_switch(spec: CommandSpec, names: set[str], key: str) -> FleetError:
    """Return the usage error for a switch a command that changes something does not declare (BR-02).

    The candidates are the declared switches whose names are close, or all of them when none is close and there
    are few. A close name is only ever a candidate and is never applied (a value is another matter: `repair_value`).
    """
    return FleetError("unknown_switch", f"{key!r} is not a switch of {spec.name or 'the tool'}", subject=key,
                      candidates=candidates_for(fold(key), sorted(names)),
                      steps_tried=["case_fold", "separator_fold", "key_synonym"],
                      remedies=[remedy("use a declared switch, and run the command again")])


def _refuse(message: str, subject: object, steps: list[str], candidates: list | None = None,
            **details: object) -> FleetError:
    return FleetError("input_unrecognized", message, subject=subject, candidates=candidates, steps_tried=list(steps),
                      remedies=[remedy("correct the input and run the command again")], **details)


def _folded_member(base: str, names: object) -> tuple[str, str] | None:
    """Return the step and the member of `names` that `base` matches once both sides are put in one form."""
    members = [name for name in names if isinstance(name, str)]
    for step, probe, form in (("punctuation_strip", base, str), ("case_fold", base.lower(), str.lower),
                              ("separator_fold", fold(base), fold)):
        for member in members:
            if form(member) == probe:
                return step, member
    return None


def _resolve_key(spec: CommandSpec, names: set[str], key: str, notes: list[dict]) -> str | None:
    """Return the field `key` names after key repair, or None when no step maps it."""
    if key in names:
        return key
    base = strip_wrappers(key)
    found = _folded_member(base, names)
    if found is not None:
        notes.append(note("repaired", switch=key, old=key, new=found[1], step=found[0]))
        return found[1]
    target = spec.synonyms.get(fold(base))
    if target is not None:
        notes.append(note("repaired", switch=key, old=key, new=target, step="key_synonym"))
    return target


def resolve_field(spec: CommandSpec, key: str) -> str | None:
    """Return the field `key` names after key repair, or None when no step maps it; no note is made."""
    return _resolve_key(spec, {item.name for item in spec.fields}, key, [])


def repair_value(item: Field, value: object, dictionary: dict, notes: list[dict]) -> object:
    """Return `value` as a member of the field's closed list, or raise `input_unrecognized`."""
    allowed = item.allowed or ()
    if value in allowed:
        return value
    near: list[str] = []
    if isinstance(value, str):
        aliases = dictionary["values"].get(item.alias_domain, {})
        base = strip_wrappers(value)
        found = _folded_member(base, allowed)
        if found is None and aliases.get(fold(base)) in allowed:
            found = "alias_dictionary", aliases[fold(base)]
        if found is not None:
            notes.append(note("repaired", switch=item.name, old=value, new=found[1], step=found[0]))
            return found[1]
        near = one_edit_names(fold(base), list(allowed))
        if len(near) == 1 and not item.exact:
            notes.append(note("repaired", switch=item.name, old=value, new=near[0], step="close_match"))
            return near[0]
    shown = near if len(near) > 1 else candidates_for(fold(value) if isinstance(value, str) else "", list(allowed))
    raise _refuse(f"{value!r} is not a value of {item.name}", item.name, VALUE_STEPS, shown, value=value)


def _settle(result: dict, given: dict[str, str], target: str, key: str, value: object, notes: list[dict]) -> None:
    """Two keys name one field: the canonical key wins and the other is dropped with a note; two spellings of a
    non-canonical key are a conflict."""
    if key == target:
        notes.append(note("dropped", switch=given[target], step="key_synonym"))
        result[target], given[target] = value, key
    elif given[target] == target:
        notes.append(note("dropped", switch=key, step="key_synonym"))
    else:
        raise _refuse(f"{key!r} repeats the field {target}", target, KEY_STEPS, conflict=[key, given[target]])


def repair(spec: CommandSpec, arguments: dict, dictionary: dict | None = None, partial: bool = False) -> Repaired:
    """Return the arguments of a command after every deterministic repair, with a note for each.

    Raises `input_unrecognized` (retryable) when a value or a required key cannot be repaired, or when two keys
    name the same field. A command whose spec has `changes` refuses an unknown key. A `partial` repair is for
    arguments that only override another source: it neither fills defaults nor requires a key.
    """
    dictionary = dictionary or DICTIONARY
    names = {item.name for item in spec.fields}
    notes: list[dict] = []
    result: dict = {}
    given: dict[str, str] = {}
    for key, value in arguments.items():
        target = _resolve_key(spec, names, key, notes)
        if target is None and spec.changes:
            raise _unknown_switch(spec, names, key)
        if target is None:
            notes.append(note("dropped", switch=key, step="unknown_key_stripped"))
        elif value is None:
            notes.append(note("dropped", switch=key, step="null_stripped"))
        elif target in result:
            _settle(result, given, target, key, value, notes)
        else:
            result[target] = value
            given[target] = key
    for item in spec.fields:
        if item.allowed is not None and item.name in result:
            result[item.name] = repair_value(item, result[item.name], dictionary, notes)
        if item.name in result or partial:
            continue
        if item.default is not MISSING:
            result[item.name] = item.default
            notes.append(note("defaulted", switch=item.name, new=item.default, step="default_filled"))
        elif item.required:
            raise _refuse(f"{item.name} is required", item.name, KEY_STEPS)
    return Repaired(result, notes)
