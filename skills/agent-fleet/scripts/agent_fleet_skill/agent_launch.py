"""`agent launch`: start a listed agent that is not running, in its home, and name its session.

Satisfies R-FLEET-124 and the order of docs/specs/fleet-config.md#agent-tool: (1) refuse an unverified TUI
(`template_unconfirmed`), an agent that is running, and a start the budget or allocation checks refuse; (2) use the
given pane, which must be at a shell prompt; (3) read the TUI's trust step before starting, and under `--trust` grant
it when the proof holds, and stop at `needs_trust` when its dialog shows; (4) start the agent and wait until herdr
reports it ready; (5) name the session with the TUI's `naming` command, where only a send reported `sent` counts, or
with `herdr agent rename` alone when the TUI has no `naming`. `--dry-run` prints the generated commands and the checks'
results and changes nothing (R-FLEET-133). The tool never answers a dialog, kills a process, or closes a tab.

`start` is the part a relaunch shares: it finishes as launch does, from the trust check onward.

Not built: a missing PANE (a new tab; the shape of `herdr tab create`'s output is not verified), and the
`agent_not_ready` wait for a registered name.
"""

from __future__ import annotations

from pathlib import Path

from agent_fleet_lib import identity
from agent_fleet_lib.errors import FleetError, UsageError, remedy
from agent_fleet_lib.fleet_config import FleetConfig

from . import agent_auth, agent_options, event_writer, seat_session, trust_grant, trust_records, tuis

START_TIMEOUT_MS = 60000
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


def plan_start(config: FleetConfig, process: object, key: str, pane: str, session: str | None,
               options: agent_options.Options) -> dict:
    """Return what the start would do: the commands, the trust result, and the home; refuse an unproven `--trust`."""
    entry = config.agents[key]
    definition = tuis.merged(config)[entry["tui"]]
    home = home_of(config, key)
    args = tuis.arguments(definition, entry, session)
    naming = _naming(definition, key)
    grant = trust_grant.decide(definition, home, process.environ) if options.trust else None
    commands = [["herdr", "agent", "start", key, "--kind", entry["tui"], "--pane", pane, "--timeout",
                 str(START_TIMEOUT_MS), *(["--", *args] if args else [])],
                naming or ["herdr", "agent", "rename", key, key]]
    plan = {"agent": key, "pane": pane, "tui": entry["tui"], "home": str(home),
            "trusted": trusted(definition, home, process.environ), "commands": [{"argv": argv} for argv in commands]}
    return {**plan, **({"trust_grant": grant} if grant else {}), "_args": args, "_session": session, "_naming": naming,
            "_definition": definition}


def start(config: FleetConfig, process: object, action: str, plan: dict) -> dict:
    """Run the start of a plan: grant trust, start, wait for ready, and name the session; return the result."""
    key, pane, herdr = plan["agent"], plan["pane"], process.herdr()
    definition, naming, commands = plan["_definition"], plan["_naming"], plan["commands"]
    known, remaining = plan["trusted"], commands[1:]
    grant = plan.get("trust_grant")
    if grant and grant["action"] == "write":
        trust_grant.apply(definition, grant, process.environ)
        known = True
        event_writer.record(process.environ, config.fleet, process.clock(),
                            ("agent_trust", identity.format_address(key.lower(), config.fleet), None),
                            {"agent": key.lower(), "home": grant["home"], "record": grant["record"]})
    event(config, process, action, key, "checked", "pending", pane)
    if plan["_session"] is None:
        seat_session.record(config, process, key, "unknown", None)
    if not herdr.start(key, plan["tui"], pane, plan["_args"], START_TIMEOUT_MS):
        event(config, process, action, key, "start", "failed", pane)
        if known:
            raise FleetError("ready_timeout", f"{key} was started in pane {pane}, but did not show ready in time",
                             subject=pane, remedies=[remedy("look at the pane")])
        raise FleetError("needs_trust", f"{key} was started in pane {pane}, but its trust dialog is open", subject=pane,
                         remaining=remaining, remedies=[remedy(
                             "accept the dialog yourself, then run the remaining command", remaining[0]["argv"])])
    sent = herdr.send(key, naming[4], not process.in_pane()) if naming else herdr.rename(key)
    if sent != ("sent" if naming else "renamed"):
        event(config, process, action, key, "start", "failed", pane)
        raise FleetError("naming_failed", f"{key} started, but the naming step did not land", subject=pane,
                         remaining=remaining, remedies=[remedy("name the session", remaining[0]["argv"])])
    event(config, process, action, key, "start", "ok", pane)
    if plan["_session"] is not None:
        seat_session.record(config, process, key, "known", plan["_session"])
    return {k: v for k, v in plan.items() if not k.startswith("_")}


def launch(config: FleetConfig, process: object, name: str, options: agent_options.Options) -> dict:
    """Run the launch, or with `dry_run` the same checks and the commands it would run; return the document."""
    key, _entry, _definition = find(config, name)
    agent_auth.authorize(config, process.environ, process.cwd, "launch", key)
    if options.pane is None:
        raise UsageError(f"agent launch {key} needs the PANE of a shell prompt; starting in a new tab is not built",
                         subject="pane")
    herdr = process.herdr()
    if running(herdr, key) is not None:
        raise FleetError("agent_already_running", f"{key} is already running", subject=key,
                         remedies=[remedy("relaunch it", ["fleet_agents.py", "agent", "relaunch", key])])
    process.tools.seat_start(config, process.environ, key, options.overrides())
    if herdr.at_prompt(options.pane) is not True:
        raise FleetError("pane_not_at_prompt", f"pane {options.pane} is not at a shell prompt", subject=options.pane)
    plan = plan_start(config, process, key, options.pane, None, options)
    if options.dry_run:
        return {"result": {**{k: v for k, v in plan.items() if not k.startswith("_")}, "outcome": "unchanged"}}
    return {"result": {**start(config, process, "launch", plan), "outcome": "started"}}
