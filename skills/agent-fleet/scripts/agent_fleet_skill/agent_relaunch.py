"""`agent relaunch` and `agent stop`: exit a running agent through its TUI's `quit` line, and start it again.

Satisfies R-FLEET-124, R-FLEET-133 to R-FLEET-135 and the relaunch order of
docs/specs/fleet-config.md#agent-tool: read the pane and the session from herdr, run the checks (idle or done, an empty
input box and no dialog through `herdr_send.py check`, the trust record, a session for a resume), record the session
and log the event, send the exit line and wait until the pane is at a shell prompt and herdr has released the name,
then start as `agent launch` does. Nothing is closed when a check fails.

Not built: reading the session from the TUI's own quit line (the `quit_line` pattern is not a TUI key yet, so a
session comes from `--session`, herdr's own `agent_session`, or the seat's record), `--wait`, and the exit prompt
(`exit_prompt`) of claude, which no verified TUI definition carries.
"""

from __future__ import annotations

from agent_fleet_lib import records
from agent_fleet_lib.errors import FleetError, UsageError, remedy
from agent_fleet_lib.fleet_config import FleetConfig

from . import agent_auth, agent_launch, agent_options, seat_session, trust_grant, trust_records


def _quit(definition: dict, key: str) -> str:
    line = definition.get("quit")
    if not line:
        raise FleetError("quit_unknown", f"the TUI of {key} has no `quit` line to exit with", subject=key,
                         remedies=[remedy("set `quit` in the TUI's definition, or exit the agent by hand")])
    return str(line)


def _exit_command(key: str, line: str) -> dict:
    return {"argv": ["herdr_send.py", "prompt", key, "--text", line, "--no-handoff", "--wait", "0",
                     "--disable-working"]}


def _check_ready(herdr: object, key: str) -> None:
    found = herdr.ready_to_exit(key)
    if found != "ready":
        raise FleetError("not_ready", f"{key} is not ready to exit ({found}); nothing was closed", subject=key,
                         result=found, remedies=[remedy("wait until the agent is idle with an empty input box")])


def _exit(config: FleetConfig, process: object, action: str, plan: dict, line: str) -> None:
    """Send the exit line, wait for the pane to be a shell with the name released, resend once, else stop."""
    herdr, external = process.herdr(), not process.in_pane()
    key, pane = plan["agent"], plan["pane"]
    if herdr.send(key, line, external, exit_line=True, again=False) != "sent":
        agent_launch.event(config, process, action, key, "checked", "failed", pane)
        raise FleetError("exit_failed", f"the exit line to {key} was not sent; nothing was closed", subject=pane,
                         remedies=[remedy("check the pane, then run the command again")])
    agent_launch.event(config, process, action, key, "exit_sent", "pending", pane)
    if not herdr.offline(key, pane):
        herdr.send(key, line, external, exit_line=True, again=True)
        if not herdr.offline(key, pane):
            agent_launch.event(config, process, action, key, "exit_sent", "failed", pane)
            raise FleetError("ready_timeout", f"{key} did not leave pane {pane} after the exit line", subject=pane,
                             remaining=plan["commands"][1:], session=plan["_session"],
                             remedies=[remedy("look at the pane; the tool never kills a process or closes a tab, "
                                              "so run the remaining commands once the agent is gone")])
    agent_launch.event(config, process, action, key, "stop", "ok", pane)


def _row(config: FleetConfig, process: object, name: str, action: str) -> tuple[str, dict, dict, dict | None]:
    key, entry, definition = agent_launch.find(config, name)
    agent_auth.authorize(config, process.environ, process.herdr(), action, key)
    return key, entry, definition, agent_launch.running(process.herdr(), key)


def stop(config: FleetConfig, process: object, name: str, options: agent_options.Options) -> dict:
    """Exit a running agent and leave its pane open; with `dry_run`, print the command and change nothing."""
    key, _entry, definition, row = _row(config, process, name, "stop")
    if row is None:
        raise FleetError("target_missing", f"{key} is not running", subject=key)
    pane, line = str(row["pane_id"]), _quit(definition, key)
    _check_ready(process.herdr(), key)
    plan = {"agent": key, "pane": pane, "commands": [_exit_command(key, line)]}
    if options.dry_run:
        return {"result": {**plan, "outcome": "unchanged"}}
    agent_launch.event(config, process, "stop", key, "checked", "pending", pane)
    _exit(config, process, "stop", {**plan, "_session": None}, line)
    session = (row.get("agent_session") or {}).get("value")
    if session:
        seat_session.record(config, process, key, "known", str(session))
    return {"result": {**plan, "outcome": "stopped", "session": session}}


def _session(config: FleetConfig, process: object, key: str, row: dict | None, options: agent_options.Options,
             notes: list[dict]) -> str | None:
    """Return the session to resume, or None for a clean start; refuse a `pending` record before anything closes."""
    if options.clean:
        return None
    if options.session:
        return options.session
    stored = seat_session.read(config, process.environ, key) or {"state": "unknown", "id": None}
    if stored["state"] == "pending":
        raise FleetError("session_pending", f"the last start of {key} is still in flight; nothing was closed",
                         subject=key, remedies=[remedy("run the command again shortly")])
    live = ((row or {}).get("agent_session") or {}).get("value")
    found = live or (stored["id"] if stored["state"] == "known" else None)
    if found is None:
        notes.append({**records.note("clean_fallback", switch="session"), "agent": key,
                      "detail": "no session was resumed; the agent starts clean"})
    return found


def _trust(config: FleetConfig, process: object, key: str, definition: dict, row: dict) -> str:
    """Return the trust result before an exit (`trusted`, `running in the home`, `not checked`), or refuse."""
    home = agent_launch.home_of(config, key)
    environ = process.environ
    if definition.get("trust", {"step": "none"})["step"] != "prompt_per_folder":
        return "trusted"
    if trust_records.trusted(definition, home, environ):
        return "trusted"
    path = trust_records.record_path(definition, environ)
    if path is None or not path.is_file() or definition["trust"].get("form") != trust_grant.WRITABLE:
        return "not checked"
    if any(other is not row and other.get("agent") == config.agents[key]["tui"]
           and str(other.get("cwd")) == str(home) for other in process.herdr().agents()):
        return "running in the home"
    raise FleetError("trust_refused", f"the record {path} does not trust {home}; nothing was closed", subject=str(home),
                     remedies=[remedy("in another pane start the TUI in the home, accept the dialog, exit it, "
                                      "and run the relaunch again"), remedy("use --trust when the main checkout "
                                                                            "is trusted")])


def relaunch(config: FleetConfig, process: object, name: str, options: agent_options.Options,
             notes: list[dict]) -> dict:
    """Exit a running agent and start it again in its pane, or start a down one in the given PANE."""
    key, _entry, definition, row = _row(config, process, name, "relaunch")
    herdr = process.herdr()
    pane = str(row["pane_id"]) if row else options.pane
    if pane is None:
        raise UsageError(f"{key} is not running; agent relaunch {key} needs the PANE of a shell prompt", subject="pane")
    session = _session(config, process, key, row, options, notes)
    line = _quit(definition, key) if row else None
    trust = None
    if row:
        _check_ready(herdr, key)
        trust = None if options.trust else _trust(config, process, key, definition, row)
    process.tools.seat_start(config, process.environ, key, options.overrides())
    if row is None and herdr.at_prompt(pane) is not True:
        raise FleetError("pane_not_at_prompt", f"pane {pane} is not at a shell prompt", subject=pane)
    plan = agent_launch.plan_start(config, process, key, pane, session, options)
    plan["commands"] = ([_exit_command(key, line)] if row else []) + plan["commands"]
    if trust:
        plan["trust"] = trust
    visible = {k: v for k, v in plan.items() if not k.startswith("_")}
    kind = {"session_kind": "resumed" if session else "clean"}
    if options.dry_run:
        return {"result": {**visible, "session": session, "outcome": "unchanged"}}
    if row:
        agent_launch.begin(config, process, "relaunch", plan)
        live = (row.get("agent_session") or {}).get("value")
        if live and not options.clean and not options.session:
            seat_session.record(config, process, key, "known", str(live))
        _exit(config, process, "relaunch", plan, str(line))
    else:
        if not herdr.offline(key, pane):
            raise FleetError("not_offline", f"{key} is not offline in {pane}", subject=pane,
                             remedies=[remedy("stop it first", ["fleet_agents.py", "agent", "stop", key])])
        agent_launch.begin(config, process, "relaunch", plan)
    done = agent_launch.start(config, process, "relaunch", plan)
    return {"result": {**done, "session": session, **kind, "outcome": "relaunched"}}
