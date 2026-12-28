"""Who may set a pool's meter command, and which commands the quartermaster may set.

Satisfies docs/specs/fleet-budget.md#meter-commands: the allowlist is the shipped `references/meter-allowlist.yaml`
(an executable by its base name, and the switches it accepts with their value forms), a caller outside herdr (the
operator) may set any command, the quartermaster's pane may set only a command whose first word is on the allowlist
and whose later words are switches the entry names or values of the form the switch names, and every other caller
is refused with the guard's message. A switch is matched exactly, never by prefix or similarity. Every change appends
a `meter_command` event with each argument shown as a single-line word.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from pathlib import Path

from agent_fleet_lib import yaml_subset
from agent_fleet_lib.errors import UsageError
from agent_fleet_lib.fileio import read_text

from . import budget_records

ASSET = Path(__file__).resolve().parents[2] / "references" / "meter-allowlist.yaml"
_NUMBER = re.compile(r"-?\d+(\.\d+)?")


def entries(asset: Path = ASSET) -> dict[str, dict]:
    """Return the allowlist as a map from an executable's base name to its switches and their value forms."""
    found = yaml_subset.loads(read_text(asset)).get("entries", [])
    return {item["executable"]: item.get("switches", {}) for item in found}


def _refuse(word: str) -> UsageError:
    return UsageError(f"the meter command {word} is not on the allowlist; the operator sets it", subject=word)


def _value_fits(form: object, value: str, pools: list[str]) -> bool:
    if form == "pool":
        return value in pools
    if form == "number":
        return _NUMBER.fullmatch(value) is not None
    return isinstance(form, list) and value in form


def check(command: list[str], allowed: Mapping[str, dict], pools: list[str]) -> None:
    """Raise a usage error naming the first word or switch of `command` that the allowlist does not allow."""
    name = Path(command[0]).name if command else ""
    if not command or command[0] != name or name not in allowed:
        raise _refuse(command[0] if command else "")
    switches, index = allowed[name], 1
    while index < len(command):
        word = command[index]
        if word not in switches:
            raise _refuse(word)
        if switches[word] == "none":
            index += 1
            continue
        if index + 1 >= len(command) or not _value_fits(switches[word], command[index + 1], pools):
            raise _refuse(command[index + 1] if index + 1 < len(command) else word)
        index += 2


def authorize(environ: Mapping[str, str], roles: budget_records.Roles, live: budget_records.LiveSeats | None,
              command: list[str], pools: list[str], allowed: Mapping[str, dict] | None = None) -> dict:
    """Return the caller's `set_by` record when it may set `command`; raise the guard's refusal or the allowlist's."""
    caller = budget_records.authorize(environ, roles, live, False)
    if caller["role"] != "operator":
        check(command, entries() if allowed is None else allowed, pools)
    return caller


def single_line(word: str) -> str:
    """Return an argument as one printable word: line breaks and other control characters shown as escapes."""
    return "".join(char if char.isprintable() else char.encode("unicode_escape").decode() for char in word)


def record_change(audit: Callable[..., None], pool: str, caller: Mapping, command: list[str]) -> None:
    """Append the `meter_command` event of a change, with the command's words in the event's detail."""
    audit("meter_command", {"pool": pool, "name": caller["address"].partition("@")[0]},
          " ".join(single_line(word) for word in command))
