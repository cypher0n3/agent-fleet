"""`agent relaunch` and `agent stop`: exit a running agent through its TUI's `quit` line, and start it again.

Satisfies R-FLEET-124, R-FLEET-133 to R-FLEET-135 and the relaunch order of
docs/specs/fleet-config.md#agent-tool: read the pane and the session from herdr, run the checks (idle or done, an empty
input box and no dialog through `herdr_send.py check`, the trust record, a session for a resume), record the session
and log the event, send the exit line and wait until the pane is at a shell prompt and herdr has released the name,
then start as `agent launch` does. Nothing is closed when a check fails.

A TUI whose `quit_line.session` pattern matches a line the exit prints gives its session from that line, read from the
lines the exit added to the pane, when `--session`, herdr, and the seat's record give none. `--wait SECONDS` gives a
working agent that long to end its turn. A line added after the exit that matches `exit_prompt`, or a seat herdr reports
as blocked, stops the relaunch as `blocked` and types nothing more.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable

from agent_fleet_lib import records
from agent_fleet_lib.errors import FleetError, UsageError, remedy
from agent_fleet_lib.fleet_config import FleetConfig

from . import agent_auth, agent_launch, agent_options, seat_session, trust_grant, trust_records, tuis


def _quit(definition: dict, key: str) -> str:
    line = definition.get("quit")
    if not line:
        raise FleetError("quit_unknown", f"the TUI of {key} has no `quit` line to exit with", subject=key,
                         remedies=[remedy("set `quit` in the TUI's definition, or exit the agent by hand")])
    return str(line)


def _exit_command(key: str, line: str) -> dict:
    return {"argv": ["herdr_send.py", "prompt", key, "--text", line, "--no-handoff", "--wait", "0",
                     "--disable-working"]}


def _check_ready(herdr: object, key: str, wait: int) -> None:
    found = herdr.ready_to_exit(key, wait)
    if found != "ready":
        raise FleetError("not_ready", f"{key} is not ready to exit ({found}); nothing was closed", subject=key,
                         result=found, remedies=[remedy("wait until the agent is idle with an empty input box")])


def _prompt_watch(config: FleetConfig, process: object, action: str, plan: dict,
                  definition: dict) -> Callable[[], None]:
    """Return what raises `blocked` when the exit opened a prompt: a screen line added since now that matches the
    TUI's `exit_prompt`, or a seat that herdr reports as blocked. A TUI with no `exit_prompt` has none."""
    pattern = definition.get("exit_prompt")
    if not pattern:
        return lambda: None
    herdr, key, pane = process.herdr(), plan["agent"], plan["pane"]
    regex, before = re.compile(pattern), Counter(herdr.screen(pane, "visible"))

    def watch() -> None:
        added = Counter(herdr.screen(pane, "visible")) - before
        hit = next((line for line in added if regex.search(line)), None)
        row = agent_launch.running(herdr, key)
        if hit is None and not (row and row.get("agent_status") == "blocked"):
            return
        agent_launch.event(config, process, action, key, "exit_sent", "failed", pane)
        raise FleetError("blocked", f"{key} opened a prompt in pane {pane} after the exit line: "
                         f"{hit or 'herdr reports the seat as blocked'}", subject=pane,
                         remaining=plan["commands"][1:], session=plan["_session"],
                         remedies=[remedy("keep the session open in that pane, let the background work finish or "
                                          "stop it, then run the command again")])

    return watch


def _quit_session(definition: dict, before: list[str], after: list[str]) -> str | None:
    """Return the session id of the last `quit_line.session` match among the lines the exit added, or None."""
    pattern = (definition.get("quit_line") or {}).get("session")
    added = Counter(after) - Counter(before)
    found = [match for line in after if line in added and (match := re.search(pattern, line))]
    return found[-1].group("id") if found else None


def _exit(config: FleetConfig, process: object, action: str, plan: dict, definition: dict, line: str) -> None:
    """Send the exit line, wait for the pane to be a shell with the name released, resend once, else stop."""
    herdr, external = process.herdr(), not process.in_pane()
    key, pane = plan["agent"], plan["pane"]
    watch = _prompt_watch(config, process, action, plan, definition)
    if herdr.send(key, line, external, exit_line=True, again=False) != "sent":
        agent_launch.event(config, process, action, key, "checked", "failed", pane)
        raise FleetError("exit_failed", f"the exit line to {key} was not sent; nothing was closed", subject=pane,
                         remedies=[remedy("check the pane, then run the command again")])
    agent_launch.event(config, process, action, key, "exit_sent", "pending", pane)
    if not herdr.offline(key, pane, watch):
        watch()
        herdr.send(key, line, external, exit_line=True, again=True)
        if not herdr.offline(key, pane, watch):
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


def _live(definition: dict, row: dict | None) -> str | None:
    """Return herdr's session of the running agent, unless the TUI's `quit_line` sets `herdr: false`."""
    if (definition.get("quit_line") or {}).get("herdr") is False:
        return None
    value = ((row or {}).get("agent_session") or {}).get("value")
    return str(value) if value else None


def _has_quit_line(definition: dict) -> bool:
    return bool((definition.get("quit_line") or {}).get("session"))


def stop(config: FleetConfig, process: object, name: str, options: agent_options.Options) -> dict:
    """Exit a running agent and leave its pane open; with `dry_run`, print the command and change nothing."""
    key, _entry, definition, row = _row(config, process, name, "stop")
    if row is None:
        raise FleetError("target_missing", f"{key} is not running", subject=key)
    herdr = process.herdr()
    pane, line = str(row["pane_id"]), _quit(definition, key)
    _check_ready(herdr, key, options.wait)
    plan = {"agent": key, "pane": pane, "commands": [_exit_command(key, line)]}
    if options.dry_run:
        return {"result": {**plan, "outcome": "unchanged"}}
    agent_launch.event(config, process, "stop", key, "checked", "pending", pane)
    session = _live(definition, row)
    before = herdr.screen(pane) if session is None and _has_quit_line(definition) else None
    _exit(config, process, "stop", {**plan, "_session": None}, definition, line)
    if before is not None:
        session = _quit_session(definition, before, herdr.screen(pane))
    if session:
        seat_session.record(config, process, key, "known", session)
    return {"result": {**plan, "outcome": "stopped", "session": session}}


def _session(config: FleetConfig, process: object, key: str, row: dict | None,
             options: agent_options.Options) -> tuple[str | None, str]:
    """Return the session to resume and where it comes from (`clean`, `given`, `known`, `exit_line`, or `none`).

    A `pending` record is refused before anything closes. `exit_line` means the quit line, read after the exit, is the
    only source left.
    """
    if options.clean:
        return None, "clean"
    if options.session:
        return options.session, "given"
    stored = seat_session.read(config, process.environ, key) or {"state": "unknown", "id": None}
    if stored["state"] == "pending":
        raise FleetError("session_pending", f"the last start of {key} is still in flight; nothing was closed",
                         subject=key, remedies=[remedy("run the command again shortly")])
    definition = tuis.merged(config)[config.agents[key]["tui"]]
    found = _live(definition, row) or (stored["id"] if stored["state"] == "known" else None)
    if found is None and row and _has_quit_line(definition):
        return None, "exit_line"
    return found, "known" if found else "none"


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


def _fallback(key: str, pane: str, lines: list[str] | None = None) -> dict:
    """Return the `clean_fallback` note: no session was found, so the agent starts clean."""
    detail = (f"{key} was down in pane {pane} with no session; it starts clean. Resume one with "
              f"`agent relaunch {key} --session ID`, or use `agent relaunch {key} --clean`")
    return {**records.note("clean_fallback", switch="session"), "agent": key, "pane": pane, "detail": detail,
            **({"lines": lines[-5:]} if lines else {})}


def relaunch(config: FleetConfig, process: object, name: str, options: agent_options.Options,
             notes: list[dict]) -> dict:
    """Exit a running agent and start it again in its pane, or start a down one in the given PANE."""
    key, _entry, definition, row = _row(config, process, name, "relaunch")
    herdr = process.herdr()
    pane = str(row["pane_id"]) if row else options.pane
    if pane is None:
        raise UsageError(f"{key} is not running; agent relaunch {key} needs the PANE of a shell prompt", subject="pane")
    session, source = _session(config, process, key, row, options)
    line = _quit(definition, key) if row else None
    trust = None
    if row:
        _check_ready(herdr, key, options.wait)
        trust = None if options.trust else _trust(config, process, key, definition, row)
    process.tools.seat_start(config, process.environ, key, options.overrides())
    if row is None and herdr.at_prompt(pane) is not True:
        raise FleetError("pane_not_at_prompt", f"pane {pane} is not at a shell prompt", subject=pane)
    plan = agent_launch.plan_start(config, process, key, pane, session, options)
    plan["commands"] = ([_exit_command(key, line)] if row else []) + plan["commands"]
    if trust:
        plan["trust"] = trust
    if options.dry_run:
        shown = "from the exit line" if source == "exit_line" else session
        visible = {k: v for k, v in plan.items() if not k.startswith("_")}
        return {"result": {**visible, "session": shown, "outcome": "unchanged"}}
    if row:
        session, plan = _exit_up(config, process, plan, (definition, row, options, notes), (session, source))
    else:
        if not herdr.offline(key, pane):
            raise FleetError("not_offline", f"{key} is not offline in {pane}", subject=pane,
                             remedies=[remedy("stop it first", ["fleet_agents.py", "agent", "stop", key])])
        agent_launch.begin(config, process, "relaunch", plan)
    if source == "none":
        notes.append(_fallback(key, pane))
    done = agent_launch.start(config, process, "relaunch", plan)
    kind = {"session_kind": "resumed" if session else "clean"}
    return {"result": {**done, "session": session, **kind, "outcome": "relaunched"}}


def _exit_up(config: FleetConfig, process: object, plan: dict, given: tuple, found: tuple) -> tuple[str | None, dict]:
    """Log, store the live session, exit the running agent, and return the session to start with and the plan.

    A session that only the quit line can give is `pending` in the seat's record until the exit has printed it.
    """
    definition, row, options, notes = given
    session, source = found
    key, pane, herdr = plan["agent"], plan["pane"], process.herdr()
    agent_launch.begin(config, process, "relaunch", plan)
    live = _live(definition, row)
    if live and not options.clean and not options.session:
        seat_session.record(config, process, key, "known", live)
    before = herdr.screen(pane) if source == "exit_line" else []
    if source == "exit_line":
        seat_session.record(config, process, key, "pending", None)
    _exit(config, process, "relaunch", plan, definition, str(_quit(definition, key)))
    if source != "exit_line":
        return session, plan
    after = herdr.screen(pane)
    session = _quit_session(definition, before, after)
    if session is None:
        notes.append(_fallback(key, pane, after))
        return None, plan
    fresh = agent_launch.plan_start(config, process, key, pane, session, options)
    return session, {**fresh, "commands": plan["commands"][:1] + fresh["commands"]}
