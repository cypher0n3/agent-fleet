"""Find the shared skill and the sibling skills from a tool's own location.

Satisfies R-PKG-003 (the shared code is the skill `agent-fleet-lib`), R-PKG-005 (found from the tool's own
location, never a fixed path under a home folder), R-PKG-007 (a missing skill is an error that names it
and says how to install it), R-OUT-008 (the error record).

A skills root is the folder that holds the tool's own skill folder. The tool's absolute path is tried
first, without resolving links; the path with links resolved is tried second. This covers an installer
that links skill folders one by one and an installer that links the whole folder. A skill counts as
present only when its folder holds a `SKILL.md`. The entry bootstrap (assets/entry_bootstrap.py) does the
same lookup for `agent-fleet-lib` itself before anything here can be imported.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from .errors import FleetError, remedy


def skills_roots(tool_file: str | os.PathLike) -> list[Path]:
    """Return the skills roots to search for a tool at `tool_file`: unresolved first, then link-resolved."""
    roots = [Path(os.path.abspath(tool_file)).parents[2], Path(os.path.realpath(tool_file)).parents[2]]
    return [root for index, root in enumerate(roots) if root not in roots[:index]]


def find_skill(name: str, tool_file: str | os.PathLike) -> Path | None:
    """Return the folder of skill `name` as seen from the tool, or None when no searched root holds it."""
    for root in skills_roots(tool_file):
        if (root / name / "SKILL.md").is_file():
            return root / name
    return None


def require_skill(name: str, tool_file: str | os.PathLike | None = None) -> Path:
    """Return the `scripts` folder of skill `name`, first on the module search path; raise `skill_missing` if absent.

    `tool_file` is the calling tool's file; it defaults to the running script (`__main__`).
    """
    if tool_file is None:
        tool_file = getattr(sys.modules["__main__"], "__file__", None) or __file__
    folder = find_skill(name, tool_file)
    if folder is None:
        raise FleetError("skill_missing", f"the skill {name} is not installed; install the whole agent-fleet suite",
                         subject=name, candidates=[str(root / name) for root in skills_roots(tool_file)],
                         remedies=[remedy("install the whole agent-fleet suite", skill=name)])
    scripts = str(folder / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    return folder / "scripts"
