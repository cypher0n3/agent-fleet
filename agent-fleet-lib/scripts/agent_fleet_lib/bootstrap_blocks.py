"""Keep the generated entry bootstrap block of every tool equal to its one source copy.

Satisfies R-LIB-002 (each tool finds its library from its own location) and the spec section Repository and
Loading: the source copy is `assets/entry_bootstrap.py`, and `scripts/sync_bootstrap.py` writes it between the
BEGIN and END marker lines of every tool, or with `--check` reports the tools whose block differs.

A tool is a top-level `scripts/*.py` file, not starting with `_`, of a skill folder (one with a `SKILL.md`)
other than `agent-fleet-lib`.
The markers equal the ones in `tools/pylint_skip_bootstrap.py`, which keeps the duplicate-code check off the
block; a test ties the two pairs together, so change both together.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import NamedTuple, TextIO

LIB_NAME = "agent-fleet-lib"
BEGIN = "# BEGIN agent-fleet entry bootstrap (generated from agent-fleet-lib/assets/entry_bootstrap.py; do not edit)"
END = "# END agent-fleet entry bootstrap"
SOURCE = Path(__file__).resolve().parents[2] / "assets" / "entry_bootstrap.py"
USAGE = "sync_bootstrap.py [--check] [SKILLS_ROOT]"
EXIT_USAGE = 2


class Report(NamedTuple):
    """The outcome of one pass: how many tools were checked, which blocks were stale, which tools had none."""

    checked: int
    stale: list[str]
    missing_block: list[str]


def source_text() -> str:
    """Return the source copy of the bootstrap.

    pre: SOURCE.is_file()
    post: __return__ != ""
    raises: OSError, ValueError
    """
    return SOURCE.read_text(encoding="utf-8")


def render_block(source: str) -> str:
    """Return the marker lines and the source between them, ending in a newline; a leading docstring stays out.

    Raise ValueError when the source opens a docstring it never closes.

    pre: source != ""
    post: __return__.startswith(BEGIN + chr(10))
    post: __return__.endswith(END + chr(10))
    raises: ValueError
    """
    if source.startswith('"""'):
        parts = source.split('"""', 2)
        if len(parts) < 3:
            raise ValueError("the source opens a docstring it never closes")
        source = parts[2].lstrip("\n")
    return f"{BEGIN}\n{source.rstrip()}\n{END}\n"


def _tool_scripts(scripts: Path) -> list[Path]:
    """Return the `*.py` files directly in `scripts` whose names do not start with `_`; none when it is no folder.

    Lists the folder instead of globbing because CrossHair cannot run `Path.glob`.
    """
    if not scripts.is_dir():
        return []
    return [path for path in scripts.iterdir() if path.name.endswith(".py") and not path.name.startswith("_")]


def tool_files(skills_root: Path) -> list[Path]:
    """Return the tools under skills_root: top-level scripts of every skill folder but the shared one, sorted.

    A skill folder is a folder that holds a `SKILL.md`.

    pre: skills_root.is_dir()
    post: __return__ == sorted(__return__)
    raises: OSError
    """
    found = []
    for skill in skills_root.iterdir():
        if (skill / "SKILL.md").is_file() and skill.name != LIB_NAME:
            found.extend(_tool_scripts(skill / "scripts"))
    return sorted(found)


def sync_text(text: str, source: str) -> str | None:
    """Return text with its block replaced by the one rendered from source, or None when text has no marker pair.

    pre: source != ""
    post: __return__ is None or BEGIN in __return__
    """
    start = text.find(BEGIN)
    end = text.find(END)
    if start < 0 or end < start:
        return None
    line_end = text.find("\n", end)
    return text[:start] + render_block(source) + (text[line_end + 1:] if line_end >= 0 else "")


def run_sync(skills_root: Path, check_only: bool) -> Report:
    """Check or rewrite every tool's block; return the report with the count, stale paths, and paths with no block.

    pre: skills_root.is_dir()
    post: __return__.checked == len(tool_files(skills_root))
    raises: OSError, ValueError
    """
    source = source_text()
    stale: list[str] = []
    missing: list[str] = []
    files = tool_files(skills_root)
    for path in files:
        text = path.read_text(encoding="utf-8")
        wanted = sync_text(text, source)
        if wanted is None:
            missing.append(str(path))
        elif wanted != text:
            stale.append(str(path))
            if not check_only:
                path.write_text(wanted, encoding="utf-8")
    return Report(len(files), stale, missing)


def _yaml_list(key: str, items: list[str]) -> list[str]:
    """Return the YAML lines of one list; a path is double-quoted, which is valid YAML."""
    return [f"{key}: []"] if not items else [f"{key}:"] + [f"  - {json.dumps(item)}" for item in items]


def render_report(report: Report) -> str:
    """Return the report as a YAML document.

    pre: report.checked >= 0
    post: __return__.endswith(chr(10))
    """
    lines = [f"checked: {report.checked}"]
    lines += _yaml_list("stale", report.stale)
    lines += _yaml_list("missing_block", report.missing_block)
    return "\n".join(lines) + "\n"


def main(argv: list[str], stdout: TextIO | None = None, default_root: Path | None = None) -> int:
    """Run the command line `[--check] [SKILLS_ROOT]`.

    Exit 0 when every block is current; 1 when a tool has no block (with or without --check), or has a stale
    one under --check; 2 with a YAML error record for any other switch, more than one folder, or a folder that
    does not exist or is not a directory.

    pre: all(isinstance(arg, str) for arg in argv)
    post: __return__ in (0, 1, EXIT_USAGE)
    raises: OSError, ValueError
    """
    stdout = stdout or sys.stdout
    flags = [arg for arg in argv if arg.startswith("-")]
    positional = [arg for arg in argv if not arg.startswith("-")]
    root = Path(positional[0]) if positional else default_root or Path(__file__).resolve().parents[3]
    if flags not in ([], ["--check"]) or len(positional) > 1 or not root.is_dir():
        stdout.write("error:\n  code: usage_error\n  message: unknown switch, more than one folder, or no such folder\n"
                     f"  usage: {json.dumps(USAGE)}\n  retryable: false\n")
        return EXIT_USAGE
    report = run_sync(root, bool(flags))
    stdout.write(render_report(report))
    return 1 if report.missing_block or (flags and report.stale) else 0
