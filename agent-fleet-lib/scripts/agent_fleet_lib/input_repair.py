"""Deterministic repair of bad input, before any refusal.

Satisfies R-LIB-031 (letters and enum values ignore case), R-LIB-032 (a declared default is filled and reported,
and the common timestamp forms are accepted), R-LIB-034 (a clear intent is fixed and reported, an escaped line
break is a line break, and event text stays on one line), and R-LIB-066 (one intended action is one call: resolve
an alias, a default, a derived value, or an oversized message, and refuse a real contradiction).

The steps, each a note ``step``, are ``case_fold``, ``separator_fold`` (underscore equals hyphen), ``alias``,
``strip_wrapper``, ``key_synonym`` (the canonical key wins), ``default``, ``derived``, ``key_order``,
``strip_null``, ``strip_unknown``, and ``close_match``, which only a field marked ``fuzzy`` takes. The alias
step reads the versioned dictionary the caller passes; that dictionary's home is ``assets/aliases.yaml``.
A refusal is retryable and carries ``reason``, ``steps_tried``, and ``candidates``.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime

from . import time_forms
from .errors import FleetError, UsageError, remedy
from .records import note

MIN_CLOSE_LENGTH = 5
MAX_CANDIDATES = 5
MAX_WHOLE_LIST = 12
INLINE_LIMIT = 2000
WRAPPERS = " \t\r\n`'\"*<>()[]{}:;,."
VALUE_STEPS = ("case_fold", "separator_fold", "alias", "strip_wrapper", "close_match")
KEY_STEPS = ("case_fold", "separator_fold", "strip_wrapper", "key_synonym")
_ID_BODY = re.compile(r"^([A-Za-z]+)-([0-9A-Fa-f]+)$")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_BREAK_RUN = re.compile(r"[ \t]*[\n\r\v\f\u2028\u2029][ \t\n\r\v\f\u2028\u2029]*")
_SPACE_RUN = re.compile(r" +")


class _Missing:
    """A field that declares no default."""


MISSING = _Missing()


class Ambiguous(ValueError):
    """One repair step matched two choices.

    The message is ``ambiguous <what>`` and names the choices.
    """

    def __init__(self, what: str, names: list[str]) -> None:
        self.what = what
        self.names = tuple(names)
        super().__init__(f"ambiguous {what}: {', '.join(names)}")


def _put(result: dict, key: str, item: object) -> None:
    """Store one record field when it has a value."""
    if not item:
        return
    if not isinstance(item, list):
        result[key] = item
        return
    if key == "remedies":
        result[key] = [dict(entry) for entry in item]
        return
    result[key] = list(item)


class InputError(FleetError):
    """A retryable refusal that names the steps it tried and the exit reason."""

    def __init__(self, code: str, message: str, subject: str | None = None,
                 candidates: list[str] | None = None, steps: tuple[str, ...] = ()) -> None:
        super().__init__(
            code, message, subject=subject, candidates=candidates,
            remedies=[remedy("Correct the input and run the command again.")])
        self.steps_tried = list(steps)

    def record(self) -> dict:
        """Return the error record, including the steps tried and the exit reason.

        pre: isinstance(self.steps_tried, list)
        post: __return__["code"] == self.code
        post: __return__["steps_tried"] == list(self.steps_tried)
        post: __return__["reason"] == self.reason
        """
        result = {
            "code": self.code,
            "message": self.message,
            "steps_tried": list(self.steps_tried),
            "reason": self.reason,
            "retryable": self.retryable,
        }
        _put(result, "subject", self.subject)
        _put(result, "candidates", self.candidates)
        _put(result, "remedies", self.remedies)
        return result


@dataclass(frozen=True)
class CloseMatch:
    """Whether close match applied one choice, and the candidates when it did not."""

    applied: bool
    value: str | None
    candidates: tuple[str, ...]
    note: dict | None
    ambiguous: bool = False


@dataclass(frozen=True)
class Field:
    """One argument: its closed list, its alias domain, and its default or derived source.

    Close match is opt-in: only a field marked ``fuzzy`` takes it. An unmarked field takes the exact, case,
    separator, alias, and wrapper steps, so a forgotten mark never rewrites a value.
    """

    name: str
    allowed: tuple[str, ...] | None = None
    alias_domain: str | None = None
    default: object = MISSING
    required: bool = False
    fuzzy: bool = False
    derived: str | None = None


@dataclass(frozen=True)
class CommandSpec:
    """The fields of one command and its key synonyms, folded synonym to field name."""

    name: str
    fields: tuple[Field, ...]
    synonyms: dict[str, str] = field(default_factory=dict)
    changes: bool = False

    def __post_init__(self) -> None:
        synonyms = dict(self.synonyms)
        object.__setattr__(self, "synonyms", synonyms)
        names = {item.name for item in self.fields}
        for synonym, target in synonyms.items():
            if target not in names or synonym != fold(synonym):
                raise ValueError(f"{self.name}: the synonym {synonym!r} must be folded and name a field")


@dataclass(frozen=True)
class Repaired:
    """The repaired arguments and one note for each repair."""

    arguments: dict
    notes: tuple[dict, ...]


def fold(text: str) -> str:
    """Return ``text`` case-folded, with underscore equal to hyphen.

    pre: isinstance(text, str)
    post: isinstance(__return__, str) and "_" not in __return__
    post: __return__ == __return__.casefold()
    """
    return text.casefold().replace("_", "-")


def strip_wrappers(text: str) -> str:
    """Return ``text`` without the spaces, quotes, brackets, or punctuation around it.

    pre: isinstance(text, str)
    post: isinstance(__return__, str)
    """
    return text.strip(WRAPPERS)


def _upper_ascii(value: str) -> str:
    """Return ``value`` in upper case when every character is an ASCII letter."""
    if value.isascii() and value.isalpha():
        return value.upper()
    return value


def fold_letter(value: str) -> str:
    """Return an option letter in upper case when it is only ASCII letters, otherwise unchanged.

    pre: isinstance(value, str)
    post: __return__ == value or __return__ == value.upper()
    """
    return _upper_ascii(value)


def fold_choice(value: str) -> str:
    """Return a choice in upper case when it is only ASCII letters, otherwise unchanged.

    pre: isinstance(value, str)
    post: __return__ == value or __return__ == value.upper()
    """
    return _upper_ascii(value)


def fold_id(text: str) -> str:
    """Return an id whose prefix is upper case and whose hex digits are lower case.

    Only the part after the last colon is folded. A text that is not a letter prefix, a hyphen, and hex
    digits is returned unchanged.

    pre: isinstance(text, str)
    post: isinstance(__return__, str)
    """
    head, colon, body = text.rpartition(":")
    match = _ID_BODY.fullmatch(body)
    if match is None:
        return text
    folded = f"{match.group(1).upper()}-{match.group(2).lower()}"
    if not colon:
        return folded
    return f"{head}:{folded}"


def listed_candidates(value: str, choices: list[str]) -> list[str]:
    """Return up to five close names, or every name when twelve or fewer exist and none is close.

    Case is folded before the comparison. The returned names keep the spelling in ``choices``.

    pre: isinstance(value, str) and isinstance(choices, list)
    post: len(__return__) <= max(len(choices), 0)
    """
    folded: dict[str, str] = {}
    order: list[str] = []
    for choice in choices:
        key = choice.casefold()
        if key in folded:
            continue
        folded[key] = choice
        order.append(key)
    found = difflib.get_close_matches(value.casefold(), order, n=MAX_CANDIDATES)
    if found:
        return [folded[key] for key in found]
    if len(choices) <= MAX_WHOLE_LIST:
        return list(choices)
    return []


def _one_edit(left: str, right: str) -> bool:
    """Return whether the texts differ by one insert, delete, substitution, or adjacent swap."""
    if left == right or abs(len(left) - len(right)) > 1:
        return False
    if len(left) != len(right):
        short, long = (left, right) if len(left) < len(right) else (right, left)
        return any(long[:index] + long[index + 1:] == short for index in range(len(long)))
    indexes = [index for index in range(len(left)) if left[index] != right[index]]
    if len(indexes) == 1:
        return True
    if len(indexes) != 2 or indexes[1] != indexes[0] + 1:
        return False
    low = indexes[0]
    return left[low] == right[low + 1] and left[low + 1] == right[low]


def _repaired(switch: str | None, old: str, new: str) -> dict:
    """Return the one ``repaired`` note of a close match."""
    return note("repaired", switch=switch, old=old, new=new, step="close_match")


def close_match(value: str, choices: list[str], *, destructive: bool = False,
                switch: str | None = None) -> CloseMatch:
    """Return the one choice a single edit away, or the candidates and no applied value.

    Case is folded first. The value is applied only when it has at least five characters, the field is not
    destructive, and exactly one choice is one edit away (a repeated choice counts once). Two choices one edit
    away are a refusal. Ids, delete and remove targets, agent and fleet names, and ``force`` are destructive:
    ``repair`` treats every field not marked ``fuzzy`` so, and the value is never applied.

    pre: isinstance(value, str) and isinstance(choices, list)
    pre: switch is None or isinstance(switch, str)
    post: __return__.applied is False or len(value) >= MIN_CLOSE_LENGTH
    post: (not destructive) or __return__.applied is False
    post: __return__.applied is False or __return__.value in choices
    """
    near = [choice for choice in dict.fromkeys(choices) if _one_edit(value.casefold(), choice.casefold())]
    if not destructive and len(value) >= MIN_CLOSE_LENGTH and len(near) == 1:
        chosen = near[0]
        return CloseMatch(True, chosen, (chosen,), _repaired(switch, value, chosen))
    shown = tuple(near) if near else tuple(listed_candidates(value, choices))
    return CloseMatch(False, None, shown, None, ambiguous=len(near) > 1)


def _changed(switch: str, old: str, new: str, step: str) -> dict:
    """Return the normalized note for one repair step."""
    return note("normalized", switch=switch, old=old, new=new, step=step)


def _resolve_member(value: str, choices: list[str], aliases: dict[str, str], what: str) -> tuple[str, str] | None:
    """Return the member and the step that matches ``value``, or None. Raise Ambiguous when a step matches two."""
    by_case = [choice for choice in choices if choice.casefold() == value.casefold()]
    if len(by_case) > 1:
        raise Ambiguous(what, sorted(by_case))
    if len(by_case) == 1:
        return by_case[0], "case_fold"
    by_separator = [choice for choice in choices if fold(choice) == fold(value)]
    if len(by_separator) > 1:
        raise Ambiguous(what, sorted(by_separator))
    if len(by_separator) == 1:
        return by_separator[0], "separator_fold"
    target = aliases.get(fold(value))
    if isinstance(target, str) and target in choices:
        return target, "alias"
    return None


def _refuse_value(what: str, candidates: list[str]) -> InputError:
    """Return the refusal for a value no step could resolve."""
    return InputError(
        "input_unrecognized", "The value is not one of the choices.",
        subject=what, candidates=candidates, steps=VALUE_STEPS)


def correct_choice(value: str, choices: list[str], what: str, aliases: dict[str, str] | None = None, *,
                   destructive: bool = False) -> tuple[str, dict | None]:
    """Return the resolved choice and the note of the one step that resolved it.

    The order is exact, case, separator, alias, strip wrapper, then close match. Two choices from one step
    raise ``ValueError`` ``ambiguous <what>`` naming them.

    pre: isinstance(value, str) and isinstance(choices, list) and isinstance(what, str)
    pre: aliases is None or isinstance(aliases, dict)
    post: __return__[0] in choices
    raises: ValueError, InputError
    """
    table = {} if aliases is None else aliases
    if value in choices:
        return value, None
    found = _resolve_member(value, choices, table, what)
    if found is not None:
        return found[0], _changed(what, value, found[0], found[1])
    stripped = strip_wrappers(value)
    if stripped != value:
        wrapped = _resolve_member(stripped, choices, table, what) if stripped not in choices else (stripped, "")
        if wrapped is not None:
            return wrapped[0], _changed(what, value, wrapped[0], "strip_wrapper")
    return _apply_close(value, stripped, choices, what, destructive)


def _apply_close(value: str, probe: str, choices: list[str], what: str, destructive: bool) -> tuple[str, dict]:
    """Return the close match of ``probe``, noted from the caller's original ``value``, or refuse it."""
    decided = close_match(probe, choices, destructive=destructive, switch=what)
    if decided.applied:
        chosen = str(decided.value)
        return chosen, _repaired(what, value, chosen)
    if decided.ambiguous:
        raise Ambiguous(what, sorted(decided.candidates))
    raise _refuse_value(what, list(decided.candidates))


def check_dictionary(data: dict[str, object]) -> dict[str, object]:
    """Return ``data`` when it has an integer version and every alias key is folded.

    pre: isinstance(data, dict) and all(isinstance(key, str) for key in data)
    post: __return__ is data
    raises: ValueError
    """
    version = None
    values = None
    for key, item in data.items():
        if key == "version":
            version = item
        elif key == "values":
            values = item
    if not isinstance(version, int):
        raise ValueError("the alias dictionary needs an integer version")
    if not isinstance(values, dict):
        raise ValueError("the alias dictionary needs a values mapping")
    for domain, aliases in values.items():
        if not isinstance(aliases, dict):
            raise ValueError(f"{domain}: aliases are a mapping")
        _check_aliases(domain, aliases)
    return data


def _check_aliases(domain: str, aliases: dict) -> None:
    """Reject an alias key that is not folded, and a target that is not a string."""
    for alias, target in aliases.items():
        if not isinstance(alias, str) or alias != fold(alias):
            raise ValueError(f"{domain}: the alias {alias!r} is not in folded form")
        if not isinstance(target, str):
            raise ValueError(f"{domain}: the alias {alias!r} must name a string")


def _expand(text: str) -> str:
    """Return ``text`` with each ``\\n`` that is not itself escaped turned into a line feed."""
    parts: list[str] = []
    index = 0
    size = len(text)
    while index < size:
        escaped = text[index] == "\\" and index + 1 < size and text[index + 1] == "n"
        preceded = index > 0 and text[index - 1] == "\\"
        if escaped and not preceded:
            parts.append("\n")
            index += 2
            continue
        parts.append(text[index])
        index += 1
    return "".join(parts)


def free_text(switch: str, text: str, *, from_stream: bool = False) -> tuple[str, tuple[dict, ...]]:
    """Return free text with escaped line breaks expanded, and one normalized note when it changed.

    A value read from a file or from standard input is returned unchanged and with no note.

    pre: isinstance(switch, str) and isinstance(text, str)
    post: isinstance(__return__[0], str) and isinstance(__return__[1], tuple)
    post: from_stream is False or __return__ == (text, ())
    """
    if from_stream:
        return text, ()
    converted = _expand(text)
    if converted == text:
        return text, ()
    return converted, (note("normalized", switch=switch, old=text, new=converted),)


def _blocked_char(char: str) -> bool:
    """Return whether ``char`` is non-printable and is not a space, tab, or line break."""
    if char in " \t\n\r\v\f\u2028\u2029":
        return False
    return unicodedata.category(char).startswith("C")


def _fold_runs(text: str) -> str:
    """Join each line-break run with `` / `` and drop a run at either end."""
    pieces: list[str] = []
    cursor = 0
    for match in _BREAK_RUN.finditer(text):
        pieces.append(text[cursor:match.start()])
        if match.start() and match.end() != len(text):
            pieces.append(" / ")
        cursor = match.end()
    pieces.append(text[cursor:])
    return "".join(pieces)


def fold_breaks(switch: str, text: str) -> tuple[str, tuple[dict, ...]]:
    """Return event text on one line, or a usage error when it is empty or not printable.

    Each run of line breaks (including U+2028 and U+2029), with the spaces and tabs beside it, becomes
    `` / ``. A run at either end is dropped. One ``folded_breaks`` note is returned when the text changes.

    pre: isinstance(switch, str) and switch != "" and isinstance(text, str)
    post: isinstance(__return__[0], str) and isinstance(__return__[1], tuple)
    raises: UsageError
    """
    if any(_blocked_char(char) for char in text):
        raise UsageError("The text holds a character that is not printable.", subject=switch)
    folded = _fold_runs(text)
    if not folded:
        raise UsageError("The text is empty after folding.", subject=switch)
    if folded == text:
        return text, ()
    return folded, (note("folded_breaks", switch=switch, old=text, new=folded),)


def one_line(text: str) -> str:
    """Return one inert line: every control and every whitespace run becomes one space, then the ends are trimmed.

    pre: isinstance(text, str)
    post: isinstance(__return__, str)
    """
    chars = [" " if unicodedata.category(char).startswith("C") or char in "\u2028\u2029" else char
             for char in text]
    return _SPACE_RUN.sub(" ", "".join(chars)).strip()


def read_timestamp(text: str) -> time_forms.Parsed:
    """Return the stored instant of one timestamp, or a usage error that names the accepted form.

    pre: isinstance(text, str)
    post: time_forms.is_stored(__return__.instant)
    raises: UsageError
    """
    try:
        return time_forms.parse(text)
    except ValueError:
        raise UsageError(
            f"The accepted form is {time_forms.ACCEPTED_FORM}.", subject=text.strip() or None) from None


def _current(now: datetime | None) -> datetime:
    """Return ``now`` when it carries an offset, otherwise the current instant."""
    if now is None:
        return datetime.now().astimezone()
    if now.tzinfo is None:
        raise ValueError("now must carry an offset")
    return now


def read_backdate(text: str, *, now: datetime | None = None) -> time_forms.Parsed:
    """Return a backdated instant. A date alone is the start of that UTC day, and a future value is a usage error.

    There is no allowance for a clock that runs ahead.

    pre: isinstance(text, str)
    pre: now is None or isinstance(now, datetime)
    post: time_forms.is_stored(__return__.instant)
    raises: UsageError, ValueError
    """
    stripped = text.strip()
    if _DATE.fullmatch(stripped):
        parsed = read_timestamp(f"{stripped}T00:00:00Z")
        parsed = time_forms.Parsed(
            parsed.instant, note("defaulted", old=text, new=parsed.instant, step="default"))
    else:
        parsed = read_timestamp(text)
    if datetime.fromisoformat(parsed.instant) > _current(now):
        raise UsageError("A backdated time must not be in the future.", subject=stripped)
    return parsed


def _chunks(text: str, limit: int) -> list[str]:
    """Split ``text`` at a line break, otherwise a space, otherwise at ``limit``."""
    chunks: list[str] = []
    rest = text
    while rest:
        if len(rest) <= limit:
            chunks.append(rest)
            break
        window = rest[:limit]
        line_at = window.rfind("\n")
        cut = line_at if line_at > 0 else window.rfind(" ")
        if cut <= 0:
            cut = limit
        chunks.append(rest[:cut])
        rest = rest[cut:]
        if rest.startswith(("\n", " ")):
            rest = rest[1:]
    return chunks


def _parts(text: str, limit: int) -> list[str]:
    """Return ordered parts labelled ``(part N of M)``, each body cut so the label fits in ``limit`` when it can."""
    overhead = len(f"(part {len(text)} of {len(text)}) ")
    chunks = _chunks(text, max(1, limit - overhead))
    total = len(chunks)
    return [f"(part {index} of {total}) {chunk}" for index, chunk in enumerate(chunks, start=1)]


def plan_long_message(text: str, target: str, *, limit: int = INLINE_LIMIT,
                      inbox_path: str | None = None) -> dict:
    """Return how one message is delivered in this same call, to ``target``.

    At or under ``limit`` the text stays inline. Over the limit, a given inbox path is a file with a pointer;
    with no path the text is ordered parts. A note reports either oversized handling.

    pre: isinstance(text, str) and isinstance(target, str) and isinstance(limit, int)
    pre: inbox_path is None or isinstance(inbox_path, str)
    post: __return__["target"] == target
    post: __return__["mode"] in ("inline", "inbox", "parts")
    """
    if len(text) <= limit:
        return {"target": target, "mode": "inline", "text": text, "notes": ()}
    if inbox_path is not None:
        return {
            "target": target, "mode": "inbox", "pointer": inbox_path,
            "notes": (note("created", path=inbox_path, new=target),),
        }
    parts = _parts(text, limit)
    return {
        "target": target, "mode": "parts", "parts": tuple(parts),
        "notes": (note("split_message", old=target, new=len(parts)),),
    }


def _unknown(spec: CommandSpec, key: str) -> InputError:
    """Return the refusal for a switch a command that changes something does not declare."""
    names = [item.name for item in spec.fields]
    return InputError(
        "unknown_switch", "The switch is not one this command declares.",
        subject=key, candidates=listed_candidates(key, names), steps=KEY_STEPS)


def _key_target(spec: CommandSpec, key: str) -> tuple[str | None, dict | None]:
    """Return the field ``key`` names and the note, or None when no step maps it."""
    names = [item.name for item in spec.fields]
    if key in names:
        return key, None
    found = _resolve_member(key, names, {}, spec.name)
    if found is not None:
        return found[0], _changed(key, key, found[0], found[1])
    target = spec.synonyms.get(fold(key))
    if target is not None:
        return target, _changed(key, key, target, "key_synonym")
    stripped = strip_wrappers(key)
    if stripped != key:
        inner, _ignored = _key_target(spec, stripped)
        if inner is not None:
            return inner, _changed(key, key, inner, "strip_wrapper")
    return None, None


def _place(result: dict, given: dict[str, tuple[str, dict | None]], target: str, key: str,
           key_note: dict | None, value: object, notes: list[dict]) -> None:
    """Store one value and its key note. The canonical key wins; two synonyms with different values contradict.

    A dropped key leaves only its ``dropped`` note, never its key repair note.
    """
    if target in result:
        held_key, held_note = given[target]
        if key != target and held_key != target and result[target] != value:
            raise UsageError("The values contradict each other.", subject=target)
        if key != target:
            notes.append(note("dropped", switch=key, step="key_synonym"))
            return
        notes.append(note("dropped", switch=held_key, step="key_synonym"))
        notes.remove(held_note)
    result[target] = value
    given[target] = (key, key_note)
    if key_note is not None:
        notes.append(key_note)


def _take_keys(spec: CommandSpec, arguments: dict, notes: list[dict], result: dict,
               given: dict[str, tuple[str, dict | None]]) -> None:
    """Resolve every given key. A command that changes something refuses an unknown key before any repair."""
    if spec.changes:
        for key in arguments:
            if _key_target(spec, str(key))[0] is None:
                raise _unknown(spec, str(key))
    for key, value in arguments.items():
        text = str(key)
        target, key_note = _key_target(spec, text)
        if target is None:
            notes.append(note("unknown_key_stripped", switch=text, step="strip_unknown"))
            continue
        if value is None:
            notes.append(note("dropped", switch=text, step="strip_null"))
            continue
        _place(result, given, target, text, key_note, value, notes)


def _repair_value(item: Field, value: object, values: dict, notes: list[dict]) -> object:
    """Return one closed-list value after repair, appending its note."""
    if not isinstance(value, str):
        raise _refuse_value(item.name, list(item.allowed or ()))
    domain = values.get(item.alias_domain, {}) if item.alias_domain else {}
    chosen, repaired = correct_choice(value, list(item.allowed or ()), item.name, domain, destructive=not item.fuzzy)
    if repaired is not None:
        notes.append(repaired)
    return chosen


def _fill_missing(item: Field, sources: dict, notes: list[dict], result: dict) -> None:
    """Fill a missing field from its declared default or its derived source, or refuse a required one."""
    if item.default is not MISSING:
        result[item.name] = item.default
        notes.append(note("defaulted", switch=item.name, new=item.default, step="default"))
        return
    source_name = item.derived
    if source_name is not None and source_name in sources and sources[source_name] is not None:
        result[item.name] = sources[source_name]
        notes.append(note("defaulted", switch=item.name, old=source_name, new=sources[source_name], step="derived"))
        return
    if source_name is not None or item.required:
        raise UsageError("The value could not be derived.", subject=source_name or item.name)


def _fill(spec: CommandSpec, values: dict, sources: dict, notes: list[dict], result: dict) -> None:
    """Repair present closed-list values and fill the fields the caller left out."""
    for item in spec.fields:
        if item.name in result and item.allowed is not None:
            result[item.name] = _repair_value(item, result[item.name], values, notes)
        if item.name not in result:
            _fill_missing(item, sources, notes, result)


def _order(spec: CommandSpec, result: dict, given: list[str]) -> tuple[dict, bool]:
    """Return the arguments in field order, and whether that order differs from the order the caller gave."""
    names = [item.name for item in spec.fields]
    canonical = [name for name in names if name in result]
    return {name: result[name] for name in canonical}, given != [name for name in canonical if name in given]


def _ambiguous(error: Ambiguous, steps: tuple[str, ...]) -> InputError:
    """Return the refusal for a step that matched two choices."""
    return InputError(
        "usage", "The value matches more than one choice.",
        subject=error.what, candidates=list(error.names), steps=steps)


def repair(spec: CommandSpec, arguments: dict, dictionary: dict | None = None,
           sources: dict | None = None) -> Repaired:
    """Return the arguments after every deterministic repair, with a note for each.

    An unknown key of a command that changes something is refused before anything else. A read-only command
    strips it with one note. A null value is stripped. A declared default fills a missing field. A derived
    field is filled from its source and never replaces a value the caller gave. The canonical key wins over a
    synonym; two synonyms with different values are a usage error and the caller's mapping is left unchanged.

    pre: isinstance(spec, CommandSpec) and isinstance(arguments, dict)
    pre: dictionary is None or isinstance(dictionary, dict)
    pre: sources is None or isinstance(sources, dict)
    post: isinstance(__return__, Repaired)
    raises: FleetError, ValueError
    """
    if dictionary is None:
        checked: dict = {"version": 1, "values": {}}
    elif any(not isinstance(key, str) for key in dictionary):
        raise ValueError("the alias dictionary keys must be strings")
    else:
        checked = check_dictionary(dictionary)
    provided = {} if sources is None else sources
    notes: list[dict] = []
    result: dict = {}
    given: dict[str, tuple[str, dict | None]] = {}
    try:
        _take_keys(spec, dict(arguments), notes, result, given)
    except Ambiguous as error:
        raise _ambiguous(error, KEY_STEPS) from error
    given_order = list(result)
    try:
        _fill(spec, checked["values"], provided, notes, result)
    except Ambiguous as error:
        raise _ambiguous(error, VALUE_STEPS) from error
    ordered, moved = _order(spec, result, given_order)
    if moved:
        notes.append(note("normalized", step="key_order"))
    return Repaired(ordered, tuple(notes))
