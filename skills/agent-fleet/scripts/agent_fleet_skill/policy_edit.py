"""Setting dotted keys of the fleet's policy file, all or nothing, and reading them back.

Satisfies docs/specs/agent-fleet.md#fleet-monitor-daemon for `set` and `show`: one or more KEY VALUE pairs go to one
copy that is validated once and written once; a list item is addressed by index, and an index one past the end adds
an item; a key under `budget.grants` is refused (a grant is added with `fleet-budget add grant`). A value is read as a
YAML scalar or flow list, else as text. Not built: the policy schema's check of each key, and `get`, `unset`,
`prompt`, and `check`.
"""

from __future__ import annotations

from agent_fleet_lib import yaml_subset
from agent_fleet_lib.errors import FleetError, UsageError, remedy
from agent_fleet_lib.records import change

GRANTS = ("budget", "grants")


def value_of(text: str) -> object:
    """Return `text` as the YAML scalar or flow collection it spells, else as the text."""
    try:
        return yaml_subset.loads(f"v: {text}\n")["v"]
    except (yaml_subset.YamlError, TypeError):
        return text


def _step(node: object, part: str, key: str) -> object:
    """Return the child of a mapping or list `node` at `part`; one list index past the end adds an empty item."""
    if isinstance(node, dict):
        return node.get(part)
    if isinstance(node, list) and part.isdigit() and int(part) <= len(node):
        if int(part) == len(node):
            node.append(None)
        return node[int(part)]
    raise FleetError("invalid_input", f"{key}: {part!r} does not name a place in the policy", subject=key)


def _put(node: dict | list, part: str, value: object) -> None:
    if isinstance(node, dict):
        node[part] = value
    else:
        node[int(part)] = value


def set_key(body: dict, key: str, value: object) -> dict:
    """Set the dotted `key` of `body` to `value`, making the mappings and lists on the way; return the change."""
    parts = key.split(".")
    if tuple(parts[:2]) == GRANTS:
        raise FleetError("invalid_input", f"{key}: a budget grant is not set in the policy", subject=key,
                         remedies=[remedy("add the grant", ["fleet_budget.py", "add", "grant"])])
    node: object = body
    for part, following in zip(parts[:-1], parts[1:]):
        child = _step(node, part, key)
        if child is None:
            child = [] if following.isdigit() else {}
            _put(node, part, child)
        node = child
    old = _step(node, parts[-1], key)
    _put(node, parts[-1], value)
    return change(key, old, value)


def refuse_grant(key: str) -> None:
    """Refuse an unset of a budget grant, which is a record of the budget store and not a policy key."""
    if tuple(key.split(".")[:2]) == GRANTS:
        raise FleetError("invalid_input", f"{key}: a budget grant is not in the policy", subject=key,
                         remedies=[remedy("remove the grant", ["fleet_budget.py", "end", "grant"])])


def unset_key(body: dict, key: str) -> dict | None:
    """Remove the dotted `key` (a setting, a section, or a list item by index); None when the policy holds none."""
    *parents, last = key.split(".")
    try:
        node = get_key(body, ".".join(parents)) if parents else body
        old = get_key({"v": node}, f"v.{last}")
    except FleetError:
        return None
    if isinstance(node, dict):
        del node[last]
    else:
        del node[int(last)]
    return change(key, old, None)


def get_key(body: dict, key: str) -> object:
    """Return the value at the dotted `key`; a key the policy does not hold is `invalid_input`."""
    node: object = body
    for part in key.split("."):
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            raise FleetError("invalid_input", f"the policy holds no {key}", subject=key)
    return node


def pairs(items: list[str]) -> list[tuple[str, str]]:
    """Return the KEY VALUE pairs of a `set` call; an odd count is a usage error."""
    if not items or len(items) % 2:
        raise UsageError("set takes KEY VALUE pairs, so it needs an even number of arguments", subject="items")
    return list(zip(items[::2], items[1::2]))
