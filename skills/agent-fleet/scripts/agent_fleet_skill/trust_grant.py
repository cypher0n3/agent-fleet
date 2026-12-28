"""The trust switch `--trust`: decide before anything starts, and write the TUI's own trust record when it is proven.

Satisfies R-FLEET-241 to R-FLEET-243 and docs/specs/fleet-config.md#the-trust-switch. The decision, which reads the
record as strict JSON, runs before the exit or the start, in a dry run too, and a refusal leaves every record as it
was. Built here: the `claude_json` form.
Every other form with a trust step is refused with a clear error, so the folder stays untrusted and the operator
accepts the dialog once; a TUI whose step is `none` needs nothing, and one whose `start_args` carry a trust flag
already has it on every start.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from agent_fleet_lib.errors import FleetError, remedy

from . import trust_file, trust_records, trust_repo

WRITABLE = "claude_json"


def _refuse(message: str, home: Path, **details: object) -> FleetError:
    return FleetError("trust_refused", message, subject=str(home), remedies=[remedy(
        "start the TUI in the folder yourself, accept its dialog, exit it, and run the command again")], **details)


def decide(definition: dict, home: Path, environ: Mapping[str, str]) -> dict:
    """Return the grant of one agent home: its `action`, `home`, `main_checkout`, and `record`; refuse when unproven."""
    trust = definition.get("trust", {"step": "none"})
    record = trust_records.record_path(definition, environ)
    found = {"action": "none needed", "home": str(home), "main_checkout": None, "record": str(record or "")}
    if trust["step"] == "none":
        flagged = any("trust" in argument for argument in definition.get("start_args", []))
        return {**found, "action": "flag" if flagged else "none needed"}
    if trust_records.trusted(definition, home, environ):
        return {**found, "action": "already trusted"}
    if trust.get("form") != WRITABLE:
        raise _refuse(f"--trust writes only the {WRITABLE} form of trust record, not {trust.get('form')!r}", home,
                      record=found["record"])
    main = trust_repo.main_checkout(home)
    if main is None:
        raise _refuse(f"{home} is not in a worktree list with a main checkout, so there is nothing to prove", home)
    if not trust_records.proves(definition, main, environ):
        raise _refuse(f"the main checkout {main} is not trusted in {record}", home, main_checkout=str(main),
                      record=found["record"])
    trust_file.preview(record, str(home))
    return {**found, "action": "write", "main_checkout": str(main)}


def apply(definition: dict, grant: dict, environ: Mapping[str, str]) -> None:
    """Write the grant's record entry; a grant of any other action writes nothing."""
    if grant["action"] == "write":
        path = trust_records.record_path(definition, environ)
        trust_file.grant_claude_json(path, grant["home"])
