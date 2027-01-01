"""Pick the Python modules the symbolic contract check must cover (agent-fleet-lib: The Gate, step 6).

Usage: select_crosshair_paths.py < changed-files. Reads one repository-relative path per line and prints, one per
line and sorted, each path that is a Python module in a `scripts` folder of a skill folder (a top-level folder
holding a SKILL.md). Prints nothing when no path qualifies. Exit 0.
"""

from __future__ import annotations

import sys
from pathlib import Path, PurePosixPath


def select_modules(changed: list[str], skills: set[str]) -> list[str]:
    """Return the changed paths that are Python modules under `<skill>/scripts/`, sorted and unique.

    pre: every name in changed is a repository-relative path with forward slashes
    post: every returned path ends in .py
    post: every returned path is one of the changed paths
    """
    chosen = set()
    for name in changed:
        parts = PurePosixPath(name).parts
        if len(parts) >= 3 and parts[0] in skills and parts[1] == "scripts" and name.endswith(".py"):
            chosen.add(name)
    return sorted(chosen)


def main() -> int:
    """Print the selected modules for the changed paths on standard input.

    pre: the working directory is the repository root
    post: __return__ == 0
    """
    skills = {skill.parent.name for skill in Path(".").glob("*/SKILL.md")}
    changed = [line.strip() for line in sys.stdin if line.strip()]
    for name in select_modules(changed, skills):
        print(name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
