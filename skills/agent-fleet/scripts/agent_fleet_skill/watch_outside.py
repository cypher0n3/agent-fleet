"""The default outside of the budget watch: the operator inbox file and the urgent push command.

Satisfies docs/specs/fleet-budget.md#stops-and-breaches (one keyed file in the operator inbox that
`quartermaster.operator_inbox` names, as the watchdog does) and #urgent-push (the role holder's `urgent_push`, run
without a shell with the alert's text as the last argument and ended after 30 seconds; a run that fails is a `blocked`
outcome of the recipient `operator`, tried again on the next tick).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from agent_fleet_lib import fileio, yaml_subset

from . import meter

PUSH_TIMEOUT_SECONDS = 30
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


def file_inbox(folder: str | None) -> Callable[[str, str], None] | None:
    """Return the writer of the operator inbox: it writes `<key>.yaml` with the alert's text, or None for no inbox."""
    if not folder:
        return None

    def write(key: str, text: str) -> None:
        target = Path(folder)
        target.mkdir(parents=True, exist_ok=True)
        name = _UNSAFE.sub("-", f"budget-{key}").strip("-") + ".yaml"
        fileio.write_text_atomic(target / name, yaml_subset.dumps({"kind": "budget-alert", "key": key, "text": text}))

    return write


def command_push(argv: tuple[str, ...], run: meter.Run = meter.run_command) -> Callable[[str], str] | None:
    """Return the push: it runs `argv` with the text added, and is `delivered` on exit 0, else `blocked`."""
    if not argv:
        return None

    def push(text: str) -> str:
        try:
            status, _ = run([*argv, text], PUSH_TIMEOUT_SECONDS)
        except (meter.Timeout, OSError):
            return "blocked"
        return "blocked" if status else "delivered"

    return push
