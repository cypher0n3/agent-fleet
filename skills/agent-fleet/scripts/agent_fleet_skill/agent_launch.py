"""`agent launch`: start a listed agent that is not running, in its home, and name its session.

Satisfies R-FLEET-124 and the order of docs/specs/fleet-config.md#agent-tool: (1) refuse an unverified TUI
(`template_unconfirmed`), an agent that is running, and a start the budget or allocation checks refuse; (2) use the
given pane, which must be at a shell prompt, or else a new tab made in the home (`herdr tab create --cwd HOME`);
(3) read the TUI's trust step before starting, and under `--trust` grant it when the proof holds, and stop at
`needs_trust` when its dialog shows; (4) start the agent and wait until herdr
reports it ready; (5) name the session with the TUI's `naming` command, where only a send reported `sent` counts, or
with `herdr agent rename` alone when the TUI has no `naming`. `--dry-run` prints the generated commands and the checks'
results and changes nothing (R-FLEET-133). The tool never answers a dialog, kills a process, or closes a tab: a tab it
made stays open and an error names it. The home must exist, and the pane's folder is made the home
before the start.

`begin` (the trust grant and the pending event) and `start` are the parts a relaunch shares.

Not built: the `agent_not_ready` wait for a registered name.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from pathlib import Path

from agent_fleet_lib import identity
from agent_fleet_lib.errors import FleetError, UsageError, remedy
from agent_fleet_lib.fleet_config import FleetConfig

from . import agent_auth, agent_options, backend_start, event_writer, seat_session, trust_grant, trust_records, tuis

START_TIMEOUT_MS = 60000
NEW_TAB = "<new tab>"
trusted = trust_records.trusted


def home_of(config: FleetConfig, key: str) -> Path:
    """Return the resolved home folder of an agent."""
    return config.resolve_path(config.agents_file, key).parent.resolve()


def _naming(definition: dict, name: str) -> list[str] | None:
    naming = definition.get("naming")
    return ["herdr_send.py", "prompt", name, "--text", naming["command"].replace("{name}", name)] if naming else None


def event(config: FleetConfig, process: object, name: str, key: str, step: str, outcome: str, pane: str,
          **more: object) -> None:
    """Append the `agent_launch`, `agent_relaunch`, or `agent_stop` event of one step."""
    event_writer.record(process.environ, config.fleet, process.clock(),
                        (f"agent_{name}", identity.format_address(key.lower(), config.fleet), None),
                        {"agent": key.lower(), "action": name, "pane": pane, "step": step, "outcome": outcome, **more})


def find(config: FleetConfig, name: str) -> tuple[str, dict, dict]:
    """Return the entry key, the entry, and its verified TUI definition, or refuse as launch does."""
    key = config.entry_key(name)
    if key is None:
        raise FleetError("agent_not_found", f"{name!r} is not in the agents map", subject=name,
                         candidates=sorted(config.agents)[:8])
    entry = config.agents[key]
    definition = tuis.merged(config)[entry["tui"]]
    tuis.require_verified(entry["tui"], definition)
    return key, entry, definition


def running(herdr: object, key: str) -> dict | None:
    """Return herdr's row of the agent named `key`, ignoring case, or None."""
    return next((row for row in herdr.agents() if str(row.get("name") or "").lower() == key.lower()), None)


def start_command(key: str, tui: str, pane: str, args: list[str]) -> list[str]:
    """Return the `herdr agent start` command line that starts the agent in the pane."""
    return ["herdr", "agent", "start", key, "--kind", tui, "--pane", pane, "--timeout", str(START_TIMEOUT_MS),
            *(["--", *args] if args else [])]


def _check_workspaces(definition: dict, home: Path, environ: object, switched: bool) -> None:
    """Refuse a `trusted_workspaces` TUI whose record does not list the home, naming the home, record, and step."""
    trust = definition.get("trust", {"step": "none"})
    if switched or trust["step"] != "trusted_workspaces" or trusted(definition, home, environ):
        return
    record = trust_records.record_path(definition, environ)
    raise FleetError("trust_refused", f"the record {record} does not list {home}, and the TUI's trust step is "
                     f"trusted_workspaces", subject=str(home), record=str(record or ""), trust_step=trust["step"],
                     remedies=[remedy("add the home to the record yourself, then run the command again")])


def plan_start(config: FleetConfig, process: object, key: str, pane: str, session: str | None,
               options: agent_options.Options, backend: str | None = None) -> dict:
    """Return what the start would do: the commands, the trust result, and the home; refuse an unproven `--trust`.

    `backend` is the one the allocation chose; the kind's `backend` template gets it in place of the entry's own.
    """
    entry = config.agents[key]
    definition = tuis.merged(config)[entry["tui"]]
    home = home_of(config, key)
    if not home.is_dir():
        raise FleetError("target_missing", f"the home {home} of {key} does not exist", subject=str(home),
                         remedies=[remedy("create the agent's home, then run the command again")])
    args = tuis.arguments(definition, {**entry, **({"backend": backend} if backend else {})}, session, key)
    naming = _naming(definition, key)
    grant = trust_grant.decide(definition, home, process.environ) if options.trust else None
    _check_workspaces(definition, home, process.environ, bool(grant))
    commands = [start_command(key, entry["tui"], pane, args),
                naming or ["herdr", "agent", "rename", key, key]]
    plan = {"agent": key, "pane": pane, "tui": entry["tui"], "home": str(home),
            "trusted": trusted(definition, home, process.environ), "commands": [{"argv": argv} for argv in commands]}
    return {**plan, **({"trust_grant": grant} if grant else {}), "_args": args, "_session": session, "_naming": naming,
            "_definition": definition, "_backend": backend, "_remaining": [{"argv": commands[1]}],
            "_known": plan["trusted"]}


def begin(config: FleetConfig, process: object, action: str, plan: dict) -> None:
    """Grant the trust the plan holds, then log the pending event with the pane; nothing has started or closed yet."""
    key, pane, grant = plan["agent"], plan["pane"], plan.get("trust_grant")
    if grant and grant["action"] == "write":
        trust_grant.apply(plan["_definition"], grant, process.environ)
        plan["_known"] = True
        event_writer.record(process.environ, config.fleet, process.clock(),
                            ("agent_trust", identity.format_address(key.lower(), config.fleet), None),
                            {"agent": key.lower(), "home": grant["home"], "record": grant["record"]})
    event(config, process, action, key, "checked", "pending", pane)


def _unready(herdr: object, key: str, pane: str, plan: dict) -> FleetError:
    """Return the error of a start that did not show ready: `needs_trust` only when the screen shows a dialog."""
    remaining, session = plan["_remaining"], plan["_session"]
    if not plan["_known"] and herdr.ready_to_exit(key) == "blocked":
        return FleetError("needs_trust", f"{key} was started in pane {pane}, and a dialog is open", subject=pane,
                          remaining=remaining, session=session, remedies=[remedy(
                              "accept the dialog yourself, then run the remaining command", remaining[0]["argv"])])
    return FleetError("ready_timeout", f"{key} was started in pane {pane}, but did not show ready in time",
                      subject=pane, remaining=remaining, session=session,
                      remedies=[remedy("look at the pane, then run the remaining command", remaining[0]["argv"])])


def start(config: FleetConfig, process: object, action: str, plan: dict) -> dict:
    """Run the start of a plan after `begin`: enter the home, start, wait for ready, and name the session."""
    key, pane = plan["agent"], plan["pane"]
    if plan["_session"] is None:
        seat_session.record(config, process, key, "unknown", None)
    try:
        return _start(config, process, action, plan)
    except FleetError as error:
        if "remaining" not in error.details:
            with contextlib.suppress(FleetError):
                event(config, process, action, key, "start", "failed", pane)
            error.details.update(remaining=plan["_remaining"], session=plan["_session"])
        raise


def _start(config: FleetConfig, process: object, action: str, plan: dict) -> dict:
    """Move into the home, start, wait for ready, and name the session; `start` adds what a raw error lacks."""
    key, pane, herdr = plan["agent"], plan["pane"], process.herdr()
    naming, remaining = plan["_naming"], plan["_remaining"]
    if not herdr.enter_home(pane, Path(plan["home"])):
        event(config, process, action, key, "start", "failed", pane)
        raise FleetError("target_not_ready", f"pane {pane} could not be moved into the home {plan['home']}",
                         subject=pane, remaining=plan["commands"][-2:], session=plan["_session"],
                         remedies=[remedy(f"run cd {plan['home']} in the pane, then the remaining commands")])
    ready = herdr.start(key, plan["tui"], pane, plan["_args"], START_TIMEOUT_MS)
    if "_started" in plan:
        plan["_started"]()
    if not ready:
        event(config, process, action, key, "start", "failed", pane)
        raise _unready(herdr, key, pane, plan)
    sent = herdr.send(key, naming[4], not process.in_pane()) if naming else herdr.rename(key)
    if sent != ("sent" if naming else "renamed"):
        event(config, process, action, key, "start", "failed", pane)
        raise FleetError("naming_failed", f"{key} started, but the naming step did not land", subject=pane,
                         remaining=remaining, session=plan["_session"],
                         remedies=[remedy("name the session", remaining[0]["argv"])])
    event(config, process, action, key, "start", "ok", pane)
    if plan["_session"] is not None:
        seat_session.record(config, process, key, "known", plan["_session"])
    return {k: v for k, v in plan.items() if not k.startswith("_")}


def _pane(config: FleetConfig, process: object, key: str, options: agent_options.Options) -> tuple[str, str | None]:
    """Return the pane to start in and the tab made for it: the given PANE, or a new tab that starts in the home.

    A given pane must be at a shell prompt. A dry run makes no tab and shows `NEW_TAB` for the pane.
    """
    herdr = process.herdr()
    if options.pane is not None:
        if herdr.at_prompt(options.pane) is not True:
            raise FleetError("pane_not_at_prompt", f"pane {options.pane} is not at a shell prompt",
                             subject=options.pane)
        return options.pane, None
    if options.dry_run:
        return NEW_TAB, None
    return herdr.tab_create(process.environ["HERDR_WORKSPACE_ID"], home_of(config, key), key)


def warned(found: list[dict] | None) -> dict:
    """Return the document's `warnings` key for the override warnings of a seat start, or nothing."""
    return {"warnings": found} if found else {}


def on_started(config: FleetConfig, process: object, key: str, checked: backend_start.Start) -> Callable[[], None]:
    """Return what `start` runs as soon as herdr has started the agent, ready or not: record the chosen backend."""
    return lambda: backend_start.record(process.environ, config.fleet, key, checked, process.clock())


def launch(config: FleetConfig, process: object, name: str, options: agent_options.Options) -> dict:
    """Run the launch, or with `dry_run` the same checks and the commands it would run; return the document.

    Without a PANE the agent starts in a new tab made in the home; that tab is closed again when the launch fails
    before the agent started.
    """
    key, _entry, _definition = find(config, name)
    herdr = process.herdr()
    agent_auth.authorize(config, process.environ, herdr, "launch", key)
    if options.pane is None and not options.dry_run and not process.environ.get("HERDR_WORKSPACE_ID"):
        raise UsageError(f"agent launch {key} needs the PANE of a shell prompt, or a herdr workspace "
                         f"(HERDR_WORKSPACE_ID) for its new tab", subject="pane")
    if running(herdr, key) is not None:
        raise FleetError("agent_already_running", f"{key} is already running", subject=key,
                         remedies=[remedy("relaunch it", ["fleet_agents.py", "agent", "relaunch", key])])
    checked = process.tools.seat_start(config, process.environ, key, options.overrides())
    extra = warned(list(checked.warnings))
    plan_start(config, process, key, options.pane or NEW_TAB, None, options, checked.backend)
    pane, tab = _pane(config, process, key, options)
    try:
        plan = plan_start(config, process, key, pane, None, options, checked.backend)
        if options.dry_run:
            return {"result": {**{k: v for k, v in plan.items() if not k.startswith("_")}, "outcome": "unchanged"},
                    **extra}
        plan["_started"] = on_started(config, process, key, checked)
        begin(config, process, "launch", plan)
        done = start(config, process, "launch", plan)
    except FleetError as error:
        if tab is not None:
            error.details["tab"] = tab
            error.message += f" (the tab {tab} was left open)"
        raise
    return {"result": {**done, **({"tab": tab} if tab else {}), "outcome": "started"},
            **extra}
