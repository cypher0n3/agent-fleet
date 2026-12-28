"""The command line of `skills_sync.py`: pull, behind, install, and uninstall for the host skills checkout.

Satisfies R-SETUP-008 and R-SETUP-009 and the "Skills Sync" section of docs/specs/moved-specifications.md: `pull`
fast-forwards the checkout to its target, `pull --install` is the scheduled run (it refuses a checkout with local
changes, pulls, runs the checkout's own `scripts/install.sh`, and tells the leads when `HEAD` moved or the run
failed), `behind` counts without fetching, and `install` and `uninstall` manage the daily job. `sync` is the one
code that a captain's kickoff runs under the `kickoff` answer.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TextIO

from agent_fleet_lib import tolerant_cli
from agent_fleet_lib.errors import FleetError, remedy
from agent_fleet_lib.input_repair import CommandSpec, Field
from agent_fleet_lib.tolerant_cli import Command

from . import cli_run, skills_git, skills_notify, skills_schedule
from .cli_run import Handled, Process

INSTALL_SECONDS = 600
LIST_CAP = 20
UPDATED = "Skills checkout updated"
FAILED = "Skills checkout sync failed"
TABLE = {
    "pull": ("Fast-forward the skills checkout to its target; --install is the scheduled run", "", "install"),
    "behind": ("Count the commits the checkout is behind its target, without fetching", "", ""),
    "install": ("Install the daily pull as a launchd agent or a systemd user timer", "at", "dry_run"),
    "uninstall": ("Stop the daily pull and remove the files install wrote", "", "dry_run"),
}


def _command(name: str) -> Command:
    summary, strings, flags = TABLE[name]
    flag_names, string_names = flags.split(), strings.split()
    spec = CommandSpec(name, tuple(Field(item) for item in (*string_names, *flag_names)), {}, changes=True)
    return Command(spec, frozenset(flag_names), frozenset(), (), summary=summary)


CLI = tolerant_cli.Cli(tuple(_command(name) for name in TABLE))


def default_checkout() -> Path:
    """Return the skills checkout: the folder four levels above this module's folder, from its resolved path."""
    return Path(__file__).resolve().parents[4]


@dataclass
class Sync:
    """What a sync run uses: the host, the environment, the clock, the two streams, and the install time bound."""

    host: skills_schedule.Host
    environ: dict
    clock: Callable[[], datetime]
    stdout: TextIO
    stderr: TextIO
    install_seconds: float = INSTALL_SECONDS
    notices: list[str] = field(default_factory=list)

    @property
    def checkout(self) -> Path:
        """The skills checkout."""
        return self.host.checkout

    def say(self, line: str) -> None:
        """Write one `Note:`, `Warning:`, or `Error:` line to standard error."""
        self.stderr.write(line + "\n")


def _require_clone(sync: Sync) -> None:
    if skills_git.git(sync.checkout, "rev-parse", "--git-dir").returncode:
        raise skills_git.refused(f"the skills checkout {sync.checkout} is not a git clone",
                                 "there is nothing to pull; install the skills from a clone")


def _target(sync: Sync) -> skills_git.Target:
    _require_clone(sync)
    wanted = skills_git.target(sync.checkout)
    for line in wanted.lines():
        sync.say(line)
    return wanted


def _result(outcome: str, sync: Sync, wanted: skills_git.Target, **details: object) -> dict:
    return {"result": {"outcome": outcome, "kind": "skills_checkout", "path": str(sync.checkout),
                       "target": wanted.ref, **details}}


def pull(sync: Sync) -> dict:
    """Fetch the target and fast-forward the checkout to it."""
    wanted = _target(sync)
    pulled = skills_git.pull(sync.checkout, wanted)
    return _result("updated" if pulled.moved else "unchanged", sync, wanted, old=pulled.old, new=pulled.new)


def behind(sync: Sync) -> dict:
    """Return how many commits the checkout is behind the last fetched target."""
    wanted = _target(sync)
    count = skills_git.behind(sync.checkout, wanted)
    if count is None:
        raise skills_git.refused(f"{wanted.ref} has not been fetched, so the checkout cannot be compared with it",
                                 "run skills_sync.py pull to fetch it")
    return {"behind": {"target": wanted.ref, "count": count}}


def _install(sync: Sync, to_stderr: bool) -> None:
    """Run the checkout's own `scripts/install.sh` with bash; its output goes to the job's log."""
    script = "scripts/install.sh"
    try:
        done = subprocess.run(["bash", str(sync.checkout / script)], cwd=sync.checkout, capture_output=True,
                              text=True, check=False, timeout=sync.install_seconds)
    except subprocess.TimeoutExpired as error:
        raise FleetError("tool_failed", f"{script} did not finish within {sync.install_seconds / 60:g} minutes",
                         subject=script) from error
    (sync.stderr if to_stderr else sync.stdout).write(done.stdout)
    sync.stderr.write(done.stderr)
    if done.returncode:
        raise FleetError("tool_failed", f"{script} exited {done.returncode}", subject=script,
                         remedies=[remedy(f"fix the failure above, then run bash {sync.checkout / script}")])


def _listing(title: str, items: list[str], rerun: str) -> list[str]:
    if not items:
        return []
    shown = [f"- {item}" for item in items[:LIST_CAP]]
    more = [f"- ... and {len(items) - LIST_CAP} more; see {rerun}"] if len(items) > LIST_CAP else []
    return ["", f"{title} ({len(items)}):", *shown, *more]


def _update_text(sync: Sync, pulled: skills_git.Pulled, name: str) -> str:
    subjects, files = skills_git.changes(sync.checkout, pulled.old, pulled.new)
    skills = sorted({"/".join(path.split("/")[:2]) for path in files if path.startswith("skills/")})
    docs = [path for path in files if path.startswith("docs/")]
    rerun = f"git -C {sync.checkout} log {pulled.old}..{pulled.new}"
    return "\n".join([
        f"The {name} moved the skills checkout {sync.checkout} from {pulled.old[:12]} to {pulled.new[:12]} "
        f"({pulled.old}..{pulled.new}).",
        *_listing("Commits", subjects, rerun), *_listing("Skills touched", skills, rerun),
        *_listing("Docs touched", docs, rerun), "",
        "Review the updates and tell your fleet what matters."])


def _tell(sync: Sync, subject: str, text: str, admiral_only: bool = False) -> list[str]:
    return [str(path) for path in skills_notify.notify(sync.environ, subject, text, sync.say,
                                                       admiral_only=admiral_only, clock=sync.clock)]


def _sync(sync: Sync, kickoff: bool, name: str) -> dict:
    wanted = _target(sync)
    if skills_git.dirty(sync.checkout):
        raise skills_git.refused(f"the checkout {sync.checkout} has local changes",
                                 "commit or discard them, then run again")
    skills_git.require_branch(sync.checkout, wanted)
    pulled = skills_git.pull(sync.checkout, wanted)
    document = _result("updated" if pulled.moved else "unchanged", sync, wanted, old=pulled.old, new=pulled.new)
    if kickoff and not pulled.moved:
        return document
    _install(sync, kickoff)
    document["install"] = {"script": "scripts/install.sh", "status": 0}
    if pulled.moved:
        document["notified"] = _tell(sync, UPDATED, _update_text(sync, pulled, name))
    return document


def run_sync(sync: Sync, kickoff: bool = False) -> dict:
    """Run the scheduled sync, or with `kickoff` the captain's kickoff sync, and return its document.

    The two differ only as the specification says: the kickoff sync installs only when the pull moved `HEAD`, its
    install output goes to standard error, and its messages call it the kickoff sync. A refusal or a failure is
    reported to the admiral only and raised again, so the caller sets the exit status.
    """
    name = "kickoff sync" if kickoff else "scheduled sync"
    try:
        return _sync(sync, kickoff, name)
    except FleetError as error:
        _tell(sync, FAILED, f"The {name} of {sync.checkout} failed.\nError: {error.message}", True)
        raise


def install(sync: Sync, given: dict) -> dict:
    """Install the daily job at `--at`, else at the default time."""
    at = given.get("at") or skills_schedule.default_time(sync.checkout, sync.environ, sync.clock())
    return skills_schedule.install(sync.host, sync.environ, str(at), bool(given.get("dry_run")))


def handler(host: skills_schedule.Host, stdout: TextIO, stderr: TextIO) -> cli_run.Handler:
    """Return the handler of one call, which holds the host and the two streams."""

    def handle(operation: tolerant_cli.Parsed, process: Process, extra: list[dict]) -> Handled:
        sync = Sync(host, dict(process.environ), process.clock, stdout, stderr, INSTALL_SECONDS)
        given = operation.arguments
        if operation.command == "pull":
            document = run_sync(sync) if given.get("install") else pull(sync)
        elif operation.command == "behind":
            document = behind(sync)
        elif operation.command == "install":
            document = install(sync, given)
        else:
            document = skills_schedule.uninstall(host, sync.environ, bool(given.get("dry_run")))
        notes = [*extra, *operation.notes]
        return {**document, **({"notes": notes} if notes else {})}, []

    return handle


def main(argv: list[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None,
         process: Process | None = None, host: skills_schedule.Host | None = None) -> int:
    """Run the command line and return the exit status."""
    out, err = stdout or sys.stdout, stderr or sys.stderr
    use = host or skills_schedule.Host(default_checkout())
    return cli_run.main(CLI, handler(use, out, err), argv, out, err, process)
