"""The command line of `fleet_notify.py`: `note` writes an agent note's card, then shows the note, then reports.

Satisfies R-FLEET-162 (the card is written first and a failed or skipped notification never removes it), R-FLEET-163
(flags, a document, or piped input; piped plain text is the body), R-FLEET-164 (only a captain, the quartermaster, or
the admiral sends; a coder seat sends only while its captain is reported missing or hung; every other caller is
refused and nothing is written), R-FLEET-165 and R-FLEET-166 (levels, rate limits, quiet hours, the held line, through
`notify_notes.submit`), R-FLEET-167 and R-FLEET-168 (content limits and policy keys), R-FLEET-169 (the result says
whether the note was shown: exit 0 when it was, `general_error` (1) when it was not, a usage error (2) for a refused
sender or content), and R-FLEET-171 (a `notify` event with the result and cause, and the stored counters).

Everything outside the tool comes in through `Seams`: the notifier host, the card writer, herdr's workspace lookup,
the captain's open cards, and the event writer.
"""

from __future__ import annotations

import platform
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TextIO

from agent_fleet_lib import fleet_config, records, tolerant_cli, yaml_subset
from agent_fleet_lib.errors import FleetError, UsageError
from agent_fleet_lib.input_repair import CommandSpec, Field
from agent_fleet_lib.tolerant_cli import Cli, Command

from . import (budget_policy, cli_run, event_audit, notifier, notifier_health, notify_cards, notify_notes,
               state_paths)
from .notify_cards import Card, DecisionLog
from .notify_notes import Config, Facts
from .state_access import StateAccess

FIELDS = ("fleet", "level", "title", "body", "link")
CLI = Cli((Command(
    CommandSpec("note", tuple(Field(name, allowed=notify_cards.LEVELS if name == "level" else None,
                                    required=name in ("level", "title", "body")) for name in FIELDS), {}, changes=True),
    summary="Write a note's card, then show the note to the operator"),))
Audit = Callable[..., None]


def log_run(argv: list[str]) -> tuple[int, str]:
    """Run the decision log tool and return its status and its output."""
    done = subprocess.run(argv, check=False, capture_output=True, text=True, timeout=30)
    return done.returncode, done.stdout + done.stderr


def real_host(environ: Mapping[str, str]) -> notifier.Host:
    """Return the host this process runs on, read from the machine."""
    try:
        osrelease = Path("/proc/sys/kernel/osrelease").read_text(encoding="utf-8")
    except OSError:
        osrelease = ""
    return notifier.Host(platform.system(), environ, osrelease, shutil.which, lambda path: Path(path).exists())


@dataclass
class Seams:
    """What a note reads from outside: the notifier host, the card writer, herdr's workspaces, and open cards."""

    host: notifier.Host | None = None
    cards: Callable[[Card], None] | None = None
    workspace_of: Callable[[str], str | None] = lambda pane: None
    open_keys: Callable[[str], set[str]] = lambda fleet: set()
    audit: Audit | None = None
    exists: Callable[[str], bool] = lambda text: Path(text).exists()


@dataclass
class Process(cli_run.Process):
    """The shared process of a tool run, and the outside seams of a note."""

    seams: Seams = field(default_factory=Seams)


@dataclass(frozen=True)
class Policy:
    """The parts of a fleet's policy a note reads."""

    captains: tuple[dict, ...]
    quartermaster: str | None
    admiral: str | None
    notify: dict


def load_policy(fleet: str, environ: Mapping[str, str]) -> Policy:
    """Read the fleet's policy file; a missing or unreadable one is `policy_invalid`."""
    path = budget_policy.policy_path(fleet_config.config_folder(environ), fleet)
    try:
        body = yaml_subset.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml_subset.YamlError) as error:
        raise FleetError("policy_invalid", f"the policy {path} cannot be read: {error}", subject=str(path)) from error
    if not isinstance(body, dict):
        raise FleetError("policy_invalid", f"the policy {path} is not a mapping", subject=str(path))
    names = {role: (body.get(role) or {}).get("name") for role in ("quartermaster", "admiral")}
    return Policy(tuple(item for item in body.get("captains") or [] if isinstance(item, dict)),
                  names["quartermaster"], names["admiral"], body.get("notify") or {})


@dataclass(frozen=True)
class Sender:
    """Who sends: the name, the role the note records, and the captain of a coder seat."""

    name: str
    role: str
    captain: str | None = None
    state: str | None = None


def _same(left: object, right: object) -> bool:
    return str(left or "").lower() == str(right or "").lower() and bool(left)


def identify(policy: Policy, name: str, workspace: str | None, open_keys: set[str]) -> Sender:
    """Return the sender, or raise a usage error: a coder sends only while its captain is missing or hung."""
    for entry in policy.captains:
        if _same(entry.get("name"), name):
            return Sender(name, "captain")
    for role, held in (("quartermaster", policy.quartermaster), ("admiral", policy.admiral)):
        if _same(held, name):
            return Sender(name, role)
    owner = next((item for item in policy.captains if workspace and item.get("worker_workspace_id") == workspace), None)
    if owner is None and len(policy.captains) == 1:
        owner = policy.captains[0]
    captain = str(owner.get("name")) if owner else None
    for prefix, state in (("captain-missing:", "missing"), ("no-idle:", "hung")):
        if captain and any(key == f"{prefix}{captain}" or key.startswith(f"{prefix}{captain}:") for key in open_keys):
            return Sender(name, "coder", captain, state)
    raise UsageError("only the fleet's captain, quartermaster, or admiral may send a note, and a coder seat only "
                     "while its captain is reported missing or hung", subject="sender")


def _given(argv: list[str], key: str) -> bool:
    return any(token == f"--{key}" or token.startswith(f"--{key}=") for token in argv)


def piped_body(process: Process, argv: list[str]) -> list[str]:
    """Return the arguments with piped input read once (R-FLEET-163).

    A mapping on standard input gives each key that has no flag as a flag, so a flag overrides a document key and an
    unknown key reaches the shared reader's refusal; a list or other text is refused as a mapping; plain text becomes
    `--body` unless a `--body` flag is given. `--input` names a document instead, and standard input is not read.
    """
    if any(token == tolerant_cli.INPUT_SWITCH or token.startswith(f"{tolerant_cli.INPUT_SWITCH}=") for token in argv):
        return argv
    seconds, _ = tolerant_cli.stdin_wait_seconds(process.environ, fleet_config.config_folder(process.environ))
    text = tolerant_cli.read_stdin(process.stdin, seconds)
    if text is None:
        return argv
    try:
        document = yaml_subset.loads(text)
    except yaml_subset.YamlError:
        document = None
    if not isinstance(document, (dict, list)):
        return argv if _given(argv, "body") else [*argv, "--body", text.strip()]
    if not isinstance(document, dict):
        raise UsageError("the input must be a mapping with fleet, level, title, body, and link", subject="input")
    extra: list[str] = []
    for key, value in document.items():
        if isinstance(value, (dict, list)):
            raise UsageError(f"{key} must be text", subject=str(key))
        if not _given(argv, str(key)):
            extra.extend([f"--{key}", str(value)])
    return [*argv, *extra]


def _fleet(arguments: dict, environ: Mapping[str, str]) -> str:
    fleet = arguments.get("fleet") or environ.get(fleet_config.FLEET_VARIABLE)
    if not fleet:
        raise UsageError(f"name the fleet: --fleet NAME or {fleet_config.FLEET_VARIABLE}", subject="fleet")
    return str(fleet)


def _quiet(window: dict | None, now: datetime) -> bool:
    clock = (window["start"], window["end"]) if window and "start" in window and "end" in window else None
    return budget_policy.in_quiet_hours(clock, now.astimezone().strftime("%H:%M"))


def _config(policy: Policy) -> Config:
    return notify_notes.parse_config(policy.notify.get("notes"))


def _captain_line(sender: Sender) -> str | None:
    return None if sender.captain is None else f"Captain: {sender.captain} is {sender.state}"


def _event_result(action: str, outcome: notifier.Outcome | None) -> tuple[str, str | None]:
    if action != "show":
        return "skipped", None
    return (outcome.result, outcome.cause) if outcome else ("failed", None)


def _sender(process: Process, policy: Policy, fleet: str) -> Sender:
    """Return the sender: the live herdr seat whose pane is `HERDR_PANE_ID`, or a usage error."""
    pane = str(process.environ.get("HERDR_PANE_ID", "")).strip()
    name = process.pane_name(pane) if pane else None
    if name is None:
        raise UsageError("the caller is not a live herdr seat, so it cannot send a note", subject="sender")
    return identify(policy, name, process.seams.workspace_of(pane), process.seams.open_keys(fleet))


def note(arguments: dict, process: Process, notes: list[dict]) -> dict:
    """Write the card, show the note, record the result, and return the document."""
    environ, seams, now = process.environ, process.seams, process.clock()
    fleet = _fleet(arguments, environ)
    policy = load_policy(fleet, environ)
    config = _config(policy)
    sender = _sender(process, policy, fleet)
    content = notify_cards.check_content(config, arguments, seams.exists)
    key = notify_cards.note_key(fleet, sender.name, now)
    text = notify_cards.context(content["body"], str(arguments["level"]), content["link"], _captain_line(sender))
    card = Card(fleet, key, content["title"], text, f"{sender.name}@{fleet}")
    audit = seams.audit or event_audit.writer(environ, fleet, process.clock)
    result = {"key": key, "level": arguments["level"], "outcome": "skipped", "shown": False, "card_written": False}
    try:
        (seams.cards or DecisionLog(log_run).write)(card)
    except FleetError as error:
        result.update(outcome="failed", cause="card_failed", detail=error.message)
        return {"result": result, "exit": "general_error", **({"notes": notes} if notes else {})}
    result["card_written"] = True
    facts = Facts(key, str(arguments["level"]), sender.name, now)
    shown = _show(process, (fleet, policy, config, sender), content, facts, audit, result)
    return {"result": result, **({"exit": "general_error"} if not shown else {}), **({"notes": notes} if notes else {})}


def _deliver(process: Process, who: tuple, content: dict, facts: Facts) -> tuple[dict, notifier.Outcome | None]:
    """Gate the note through the stored limits and show it; return the gate's answer and the send's outcome."""
    fleet, policy, config, sender = who
    host = process.seams.host or real_host(process.environ)
    desktop = str(policy.notify.get("desktop", "auto"))
    urgency = str(policy.notify.get("urgency") or ("critical" if facts.level == "urgent" else "normal"))
    sent: list[notifier.Outcome] = []

    def send(line: str | None) -> str:
        body = notify_cards.notice_body(content["body"], _captain_line(sender), line, content["link"])
        sent.append(notifier.send(host, desktop, content["title"], body, urgency, 1600))
        return notifier.SENT if sent[0].result == notifier.SENT else str(sent[0].cause)

    state = StateAccess(state_paths.state_file(process.environ, fleet), process.clock)
    quiet = _quiet(policy.notify.get("quiet_hours"), facts.created)
    return notify_notes.submit(state, config, facts, facts.created, quiet, send), (sent[0] if sent else None)


def _show(process: Process, who: tuple, content: dict, facts: Facts, audit: Audit, result: dict) -> bool:
    """Show the note, write the `notify` event, and fill the result."""
    answer, outcome = _deliver(process, who, content, facts)
    event, cause = _event_result(answer["action"], outcome)
    cause = answer["cause"] if answer["action"] != "show" else cause
    result.update(outcome=event, shown=answer["shown"], cause=cause if cause else None)
    if outcome is not None:
        result["notifier"] = _conditions(outcome)
    audit("notify", {"key": facts.key, "result": event, **({"cause": cause} if cause else {})},
          outcome.detail if outcome else None)
    return bool(answer["shown"])


def _conditions(outcome: notifier.Outcome) -> list[str]:
    return sorted(notifier_health.conditions(outcome.found))


def handle(operation: tolerant_cli.Parsed, process: Process, shared: list[dict]) -> cli_run.Handled:
    """Run one `note` operation."""
    return note(operation.arguments, process, [*shared, *operation.notes]), []


def main(argv: list[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None,
         process: Process | None = None) -> int:
    """Run the command line; the status is the error record's, 1 for a note not shown, or 0."""
    process = process or Process()
    stdout, stderr = stdout or sys.stdout, stderr or sys.stderr
    arguments: list[list[str]] = []
    status = records.run(lambda: arguments.append(piped_body(process, sys.argv[1:] if argv is None else argv)),
                         stdout, stderr)
    return status or cli_run.main(CLI, handle, arguments[0], stdout, stderr, process)
