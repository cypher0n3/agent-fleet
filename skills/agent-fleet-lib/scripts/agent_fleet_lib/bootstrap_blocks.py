"""Keep the generated entry bootstrap block of every tool equal to its one source copy.

Satisfies R-PKG-004 (one source copy of shared code; any other copy is generated from it and checked
by the gate), R-PKG-005 (the block finds `agent-fleet-lib` from the tool's own location).

A tool is a top-level `scripts/*.py` file of a skill other than `agent-fleet-lib`. Its block sits between
the BEGIN and END marker lines; the source copy is `assets/entry_bootstrap.py`.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TextIO

from . import records
from .assets import ASSETS_DIR
from .errors import UsageError

LIB_NAME = "agent-fleet-lib"
BEGIN = "# BEGIN agent-fleet entry bootstrap (generated from agent-fleet-lib/assets/entry_bootstrap.py; do not edit)"
END = "# END agent-fleet entry bootstrap"


def source_text() -> str:
    """Return the source copy of the bootstrap."""
    return (ASSETS_DIR / "entry_bootstrap.py").read_text(encoding="utf-8")


def render_block(source: str) -> str:
    """Return the marker lines and the source between them, ending in a newline; a leading docstring stays out."""
    if source.startswith('"""'):
        source = source.split('"""', 2)[2].lstrip("\n")
    return f"{BEGIN}\n{source.rstrip()}\n{END}\n"


def tool_files(skills_root: Path) -> list[Path]:
    """Return the tools under skills_root: top-level scripts of every skill but the shared one."""
    return sorted(path for skill in skills_root.iterdir() if skill.is_dir() and skill.name != LIB_NAME
                  for path in (skill / "scripts").glob("*.py") if not path.name.startswith("_"))


def sync_text(text: str, source: str) -> str | None:
    """Return text with its block replaced by the one rendered from `source`, or None when text has no marker pair."""
    start = text.find(BEGIN)
    end = text.find(END)
    if start < 0 or end < start:
        return None
    line_end = text.find("\n", end)
    return text[:start] + render_block(source) + (text[line_end + 1:] if line_end >= 0 else "")


def run_sync(skills_root: Path, check_only: bool) -> dict:
    """Check or rewrite every tool's block; return the report document."""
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
    return {"checked": len(files), "stale": stale, "missing_block": missing}


def main(argv: list[str], stdout: TextIO | None = None, stderr: TextIO | None = None,
         default_root: Path | None = None) -> int:
    """Command line `[--check] [SKILLS_ROOT]`; exit 1 when a block is missing, or stale under --check."""
    stdout, stderr = stdout or sys.stdout, stderr or sys.stderr
    flags = [arg for arg in argv if arg.startswith("-")]
    positional = [arg for arg in argv if not arg.startswith("-")]
    if flags not in ([], ["--check"]) or len(positional) > 1:
        return records.emit_error(UsageError("usage: sync_bootstrap.py [--check] [SKILLS_ROOT]"), stdout, stderr)
    root = Path(positional[0]) if positional else default_root or Path(__file__).resolve().parents[3]
    report = run_sync(root, bool(flags))
    records.emit(report, stdout)
    return 1 if report["missing_block"] or (flags and report["stale"]) else 0
