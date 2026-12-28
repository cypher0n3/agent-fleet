"""`agent launch`: start a listed agent that is not running, in its home, and name its session.

Satisfies R-FLEET-124 and the order of docs/specs/fleet-config.md#agent-tool: (1) refuse an unverified TUI
(`template_unconfirmed`), an agent that is running, and a start the budget or allocation checks refuse; (2) use the
given pane, which must be at a shell prompt; (3) read the TUI's trust step before starting and stop at `needs_trust`
when its dialog shows; (4) start the agent and wait until herdr reports it ready; (5) name the session with the TUI's
`naming` command, where only a send reported `sent` counts. `--dry-run` prints the generated commands and the checks'
results and changes nothing (R-FLEET-133). The tool never answers a dialog, kills a process, or closes a tab.

Built here: the `claude_json` trust record read. The trust switch (`--trust`), a missing PANE (a new tab), the
`agent_not_ready` wait for a registered name, and the seat's `session` record are not built.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

from agent_fleet_lib import identity
from agent_fleet_lib.errors import FleetError, UsageError, remedy
from agent_fleet_lib.fleet_config import FleetConfig

from . import agent_auth, event_writer, tuis

START_TIMEOUT_MS = 60000


def _home(config: FleetConfig, key: str) -> Path:
    return config.resolve_path(config.agents_file, key).parent.resolve()


def _record_path(definition: dict, environ: Mapping[str, str]) -> Path | None:
    record = definition.get("trust", {}).get("record")
    return Path(str(record).replace("~", environ.get("HOME", "~"), 1)) if record else None


def trusted(definition: dict, home: Path, environ: Mapping[str, str]) -> bool:
    """Return whether the TUI's own record trusts `home` or an ancestor up to the git root (claude_json only).

    A TUI whose trust step is `none` is always trusted; a record form that is not read here, or a missing or
    unreadable record, is not a proof.
    """
    trust = definition.get("trust", {"step": "none"})
    if trust["step"] == "none":
        return True
    path = _record_path(definition, environ)
    if trust.get("form") != "claude_json" or path is None or not path.is_file():
        return False
    try:
        projects = json.loads(path.read_text(encoding="utf-8")).get("projects", {})
    except (OSError, ValueError, AttributeError):
        return False
    folders = [home, *home.parents]
    cut = next((number for number, folder in enumerate(folders) if (folder / ".git").exists()), 0)
    return any(isinstance(projects.get(str(folder)), dict)
               and projects[str(folder)].get("hasTrustDialogAccepted") is True for folder in folders[:cut + 1])


def _naming(definition: dict, name: str) -> str | None:
    naming = definition.get("naming")
    return naming["command"].replace("{name}", name) if naming else None


def _remaining(commands: list[list[str]]) -> list[dict]:
    return [{"argv": argv} for argv in commands]


def _event(config: FleetConfig, process: object, key: str, step: str, outcome: str, pane: str) -> None:
    event_writer.record(process.environ, config.fleet, process.clock(),
                        ("agent_launch", identity.format_address(key.lower(), config.fleet), None),
                        {"agent": key.lower(), "action": "launch", "pane": pane, "step": step, "outcome": outcome})


def launch(config: FleetConfig, process: object, name: str, pane: str | None, overrides: Mapping[str, bool],
           dry_run: bool) -> dict:
    """Run the launch, or with `dry_run` the same checks and the commands it would run; return the document."""
    key = config.entry_key(name)
    if key is None:
        raise FleetError("agent_not_found", f"{name!r} is not in the agents map", subject=name,
                         candidates=sorted(config.agents)[:8])
    entry = config.agents[key]
    definition = tuis.merged(config)[entry["tui"]]
    tuis.require_verified(entry["tui"], definition)
    agent_auth.authorize(config, process.environ, process.cwd, "launch", key)
    if pane is None:
        raise UsageError(f"agent launch {key} needs the PANE of a shell prompt; starting in a new tab is not built",
                         subject="pane")
    herdr = process.herdr()
    if any(str(row.get("name") or "").lower() == key.lower() for row in herdr.agents()):
        raise FleetError("agent_already_running", f"{key} is already running", subject=key,
                         remedies=[remedy("relaunch it", ["fleet_agents.py", "agent", "relaunch", key])])
    process.seat_start(config, process.environ, key, overrides)
    if herdr.at_prompt(pane) is not True:
        raise FleetError("pane_not_at_prompt", f"pane {pane} is not at a shell prompt", subject=pane)
    home = _home(config, key)
    args = tuis.arguments(definition, entry)
    naming = _naming(definition, key)
    known = trusted(definition, home, process.environ)
    commands = [["herdr", "agent", "start", key, "--kind", entry["tui"], "--pane", pane, "--timeout",
                 str(START_TIMEOUT_MS), *(["--", *args] if args else [])]]
    named = [["herdr_send.py", "prompt", key, "--text", naming]] if naming else []
    plan = {"agent": key, "pane": pane, "tui": entry["tui"], "home": str(home), "trusted": known,
            "commands": [{"argv": argv} for argv in commands + named]}
    if dry_run:
        return {"result": {**plan, "outcome": "unchanged"}}
    _event(config, process, key, "checked", "pending", pane)
    if not herdr.start(key, entry["tui"], pane, args, START_TIMEOUT_MS):
        _event(config, process, key, "start", "failed", pane)
        if known:
            raise FleetError("ready_timeout", f"{key} was started in pane {pane}, but did not show ready in time",
                             subject=pane, remedies=[remedy("look at the pane")])
        raise FleetError("needs_trust", f"{key} was started in pane {pane}, but its trust dialog is open", subject=pane,
                         remaining=_remaining(named),
                         remedies=[remedy("accept the dialog yourself, then run the remaining command", *named[:1])])
    if naming and herdr.send(key, naming, not process.in_pane()) != "sent":
        _event(config, process, key, "start", "failed", pane)
        raise FleetError("naming_failed", f"{key} started, but the naming send did not land", subject=pane,
                         remaining=_remaining(named), remedies=[remedy("send the naming line", *named[:1])])
    _event(config, process, key, "start", "ok", pane)
    return {"result": {**plan, "outcome": "started"}}
