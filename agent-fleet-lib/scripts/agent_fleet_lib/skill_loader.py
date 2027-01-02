"""Find a sibling skill from a tool's own file.

Satisfies R-LIB-002. The lookup is the entry bootstrap's two roots: the folder two levels above the
tool file, without resolving links, then that folder with links resolved. A skill is present only when
``<root>/<name>/SKILL.md`` is a file. ``require_skill`` puts that skill's ``scripts`` folder on the
module path and returns it. A missing skill is ``skill_missing`` (exit 13): ``subject`` is the skill,
``candidates`` are the roots searched, and the remedy says to install the whole suite from the
repository's git address.
"""

from __future__ import annotations

import sys
from pathlib import Path

from .errors import FleetError, remedy

_INSTALL = "Install the whole suite from the repository's git address."


def _caller_file(tool_file: str | Path | None) -> Path:
    """Return the tool file, or the running script when the caller passes none."""
    if tool_file is not None:
        return Path(tool_file)
    found = getattr(sys.modules.get("__main__"), "__file__", None)
    if isinstance(found, str) and found:
        return Path(found)
    raise ValueError("require_skill needs the tool file")


def _roots(tool_file: Path) -> list[Path]:
    """Return the skills roots for `tool_file`, unresolved first, with no repeat."""
    found: list[Path] = []
    paths = (tool_file.absolute(), tool_file.resolve())
    if any(len(path.parents) < 3 for path in paths):
        raise ValueError("a tool file sits at <skills root>/<skill>/scripts/<tool>")
    for root in (path.parents[2] for path in paths):
        if root not in found:
            found.append(root)
    return found


def _find(name: str, roots: list[Path]) -> Path | None:
    """Return the first skill folder among `roots` whose SKILL.md is a file."""
    for root in roots:
        folder = root / name
        if (folder / "SKILL.md").is_file():
            return folder
    return None


def require_skill(name: str, tool_file: str | Path | None = None) -> Path:
    """Return the ``scripts`` folder of sibling skill `name`, placed on the module path.

    `tool_file` is the calling tool's file. When it is omitted, the running script is used.
    A missing skill raises FleetError ``skill_missing`` (exit 13).

    pre: isinstance(name, str) and name != ""
    pre: tool_file is None or isinstance(tool_file, (str, Path))
    post: __return__.name == "scripts" and str(__return__) in sys.path
    raises: FleetError
    raises: ValueError
    """
    if not isinstance(name, str) or not name:
        raise ValueError("a skill name is a non-empty string")
    roots = _roots(_caller_file(tool_file))
    folder = _find(name, roots)
    if folder is None:
        raise FleetError("skill_missing", subject=name, candidates=[str(root) for root in roots],
                         remedies=[remedy(_INSTALL)])
    scripts = folder / "scripts"
    entry = str(scripts)
    if entry not in sys.path:
        sys.path.insert(0, entry)
    return scripts
