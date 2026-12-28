"""The one write of the trust switch: set a folder's trust in a TUI's own JSON record (claude's `~/.claude.json`).

Satisfies docs/specs/fleet-config.md#the-trust-switch (The write): the write follows a symbolic link to the real
file, reads it, changes only the one entry, writes a temporary file in the same directory with the file's mode and
flushes it, reads the file again just before the replace and makes the change again from the new content when it
differs (up to three times, then it refuses), replaces the file with `os.replace`, and removes the temporary file on
any failure. JSON is parsed strictly (a repeated key or an unexpected shape is refused) and written back with the
indent it had.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path

from agent_fleet_lib.errors import FleetError, remedy

ATTEMPTS = 3
_INDENT = re.compile(r"\n([ \t]+)\S")


def _refuse(path: Path, message: str) -> FleetError:
    return FleetError("trust_refused", f"{path}: {message}", subject=str(path),
                      remedies=[remedy("accept the trust dialog once in the folder yourself")])


def _pairs(items: list[tuple[str, object]]) -> dict:
    keys = [key for key, _ in items]
    if len(keys) != len(set(keys)):
        raise ValueError("a key is repeated")
    return dict(items)


def _changed(text: str, home: str, path: Path) -> str:
    """Return the text of the record with `home` trusted, or refuse a record that is not the expected shape."""
    try:
        data = json.loads(text, object_pairs_hook=_pairs)
    except ValueError as error:
        raise _refuse(path, f"the record is not strict JSON ({error})") from error
    projects = data.get("projects", {}) if isinstance(data, dict) else None
    entry = projects.get(home, {}) if isinstance(projects, dict) else None
    if not isinstance(entry, dict):
        raise _refuse(path, "the record is not the expected shape")
    data["projects"] = {**projects, home: {**entry, "hasTrustDialogAccepted": True}}
    found = _INDENT.search(text)
    return json.dumps(data, indent=found.group(1) if found else None, ensure_ascii=False) + (
        "\n" if text.endswith("\n") else "")


def _replace(real: Path, text: str, content: str) -> bool:
    """Write `content` beside `real` and replace it, unless `real` no longer holds `text`; return whether it did."""
    descriptor, name = tempfile.mkstemp(dir=real.parent, prefix=f".{real.name}.")
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, real.stat().st_mode & 0o7777)
        if real.read_text(encoding="utf-8") != text:
            return False
        os.replace(temporary, real)
        return True
    finally:
        temporary.unlink(missing_ok=True)


def preview(path: Path, home: str) -> None:
    """Refuse, as the write would, when the record at `path` is not strict JSON of the expected shape."""
    real = path.resolve()
    try:
        text = real.read_text(encoding="utf-8")
    except OSError as error:
        raise _refuse(real, f"the record cannot be read ({error})") from error
    _changed(text, home, real)


def grant_claude_json(path: Path, home: str) -> None:
    """Set `projects."<home>".hasTrustDialogAccepted` to true in the record at `path`."""
    real = path.resolve()
    for _ in range(ATTEMPTS):
        text = real.read_text(encoding="utf-8")
        if _replace(real, text, _changed(text, home, real)):
            return
    raise _refuse(real, f"the record changed under the write {ATTEMPTS} times")
