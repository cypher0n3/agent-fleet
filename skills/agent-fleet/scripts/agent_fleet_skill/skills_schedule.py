"""Installing and removing the daily skills pull as a launchd agent on macOS or a systemd user timer on Linux.

Satisfies the `install` and `uninstall` rules of docs/specs/moved-specifications.md#skills-sync (the scheduler files
are rendered from `references/skills-sync/`, named by the first 12 hex digits of the SHA-1 of the checkout's path,
run `skills_sync.py pull --install` with the installing shell's Python and `PATH`, and are started only when the
operator runs `install`), R-ROLE-026 (the default time is 30 minutes after the daily private fork sync, else 05:00),
and the host-captain default of docs/specs/moved-specifications.md#host-captain-skills-sync-default.
"""

from __future__ import annotations

import hashlib
import os
import plistlib
import re
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

from agent_fleet_lib.errors import FleetError, UsageError, remedy
from agent_fleet_lib.fileio import read_text, write_text_atomic

from .tuis import REFERENCES

TEMPLATES = REFERENCES / "skills-sync"
SCRIPT = Path(__file__).resolve().parents[1] / "skills_sync.py"
LABEL = "com.example.skills-sync"
UNIT = "host-skills-sync"
FALLBACK_TIME = "05:00"
AFTER_FORK_SYNC = timedelta(minutes=30)
WORKFLOW = ".github/workflows/private-fork-sync.yml"
RUNNER_NAME = "private-fork-sync"
_TIME = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")
_CRON = re.compile(r"cron:\s*[\"']?\s*(\d{1,2})\s+(\d{1,2})\s")
_CALENDAR = re.compile(r"OnCalendar=.*?\b(\d{1,2}):(\d{2})")
Runner = Callable[[list[str]], subprocess.CompletedProcess]


def run_command(argv: list[str]) -> subprocess.CompletedProcess:
    """Run a scheduler command and return the finished process."""
    return subprocess.run(argv, capture_output=True, text=True, check=False)


@dataclass(frozen=True)
class Host:
    """The host the job is installed on: the checkout, the system name, the user id, the Python, and the runner."""

    checkout: Path
    system: str = sys.platform
    uid: int = os.getuid()
    python: str = sys.executable
    run: Runner = run_command

    @property
    def ident(self) -> str:
        """The first 12 hex digits of the SHA-1 of the checkout's absolute path."""
        return hashlib.sha1(str(self.checkout.absolute()).encode("utf-8")).hexdigest()[:12]


def parse_time(text: str) -> str:
    """Return `HH:MM` when text is a 24-hour time, else refuse before anything is written."""
    if not _TIME.fullmatch(text):
        raise UsageError(f"--at {text!r} is not a 24-hour time of the form HH:MM", subject="at",
                         remedies=[remedy("a corrected example", ["skills_sync.py", "install", "--at", "05:30"])])
    return text


def _clock(hour: int, minute: int) -> str:
    return f"{hour:02d}:{minute:02d}"


def _after(hour: int, minute: int) -> str:
    moment = datetime.combine(datetime(2000, 1, 1), time(hour % 24, minute % 60)) + AFTER_FORK_SYNC
    return _clock(moment.hour, moment.minute)


def _workflow_time(checkout: Path, now: datetime) -> str | None:
    """Return the local `HH:MM` of the private fork sync's cron, read as UTC, or None."""
    path = checkout / WORKFLOW
    found = _CRON.search(read_text(path)) if path.is_file() else None
    if found is None:
        return None
    utc = datetime.combine(now.date(), time(int(found.group(2)) % 24, int(found.group(1)) % 60), tzinfo=UTC)
    return _clock(*utc.astimezone(now.tzinfo).timetuple()[3:5])


def _calendar_time(path: Path) -> tuple[int, int] | None:
    """Return the hour and minute a runner's plist or timer file names, or None."""
    if path.suffix == ".plist":
        try:
            interval = plistlib.loads(path.read_bytes()).get("StartCalendarInterval")
        except (OSError, plistlib.InvalidFileException, ValueError):
            return None
        interval = interval[0] if isinstance(interval, list) and interval else interval
        hour, minute = (interval.get("Hour"), interval.get("Minute")) if isinstance(interval, dict) else (None, None)
        return (hour, minute) if isinstance(hour, int) and isinstance(minute, int) else None
    found = _CALENDAR.search(path.read_text(encoding="utf-8", errors="replace"))
    return (int(found.group(1)), int(found.group(2))) if found else None


def _runner_time(home: Path, config: Path) -> str | None:
    """Return the local `HH:MM` of an installed local runner's launchd plist or systemd timer, or None."""
    for folder, pattern in ((home / "Library" / "LaunchAgents", f"*{RUNNER_NAME}*.plist"),
                            (config / "systemd" / "user", f"*{RUNNER_NAME}*.timer")):
        for path in sorted(folder.glob(pattern)) if folder.is_dir() else []:
            found = _calendar_time(path)
            if found:
                return _clock(*found)
    return None


def default_time(checkout: Path, environ: Mapping[str, str], now: datetime) -> str:
    """Return the default `HH:MM` of the pull: 30 minutes after the daily private fork sync, else `05:00`.

    The sync is the `cron` of the checkout's `private-fork-sync.yml`, read as UTC, else an installed local runner's
    launchd plist or systemd timer; `now` gives the local offset.
    """
    home, config = _home(environ), _config(environ)
    found = _workflow_time(checkout, now) or _runner_time(home, config)
    return FALLBACK_TIME if found is None else _after(int(found[:2]), int(found[3:]))


def _home(environ: Mapping[str, str]) -> Path:
    return Path(environ.get("HOME", "").strip() or Path.home())


def _config(environ: Mapping[str, str]) -> Path:
    base = environ.get("XDG_CONFIG_HOME", "").strip()
    return Path(base) if base else _home(environ) / ".config"


def _render(name: str, values: dict[str, str]) -> str:
    text = read_text(TEMPLATES / name)
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    return text


def _quote(value: str) -> str:
    """Return value as one systemd word: quoted, with `%` and `$` doubled."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$") + '"'


def _launchd(host: Host, environ: Mapping[str, str], at: str) -> tuple[dict[Path, str], dict]:
    home, label = _home(environ), f"{LABEL}.{host.ident}"
    plist = home / "Library" / "LaunchAgents" / f"{label}.plist"
    values = {"label": label, "python": host.python, "script": str(SCRIPT), "path": environ.get("PATH", ""),
              "hour": str(int(at[:2])), "minute": str(int(at[3:])),
              "log": str(home / "Library" / "Logs" / f"{UNIT}.{host.ident}.log")}
    text = _render("plist.tmpl", {key: escape(value) for key, value in values.items()})
    domain = f"gui/{host.uid}"
    return {plist: text}, {"stop": [["launchctl", "bootout", f"{domain}/{label}"]],
                           "start": [["launchctl", "bootstrap", domain, str(plist)]], "after_stop": []}


def _systemd(host: Host, environ: Mapping[str, str], at: str) -> tuple[dict[Path, str], dict]:
    folder, name = _config(environ) / "systemd" / "user", f"{UNIT}-{host.ident}"
    values = {"checkout": str(host.checkout).replace("%", "%%"), "python": _quote(host.python),
              "script": _quote(str(SCRIPT)), "path": _quote(f"PATH={environ.get('PATH', '')}"), "time": at}
    files = {folder / f"{name}.service": _render("service.tmpl", values),
             folder / f"{name}.timer": _render("timer.tmpl", values)}
    reload = ["systemctl", "--user", "daemon-reload"]
    return files, {"stop": [["systemctl", "--user", "disable", "--now", f"{name}.timer"]], "after_stop": [reload],
                   "start": [reload, ["systemctl", "--user", "enable", "--now", f"{name}.timer"]]}


def plan(host: Host, environ: Mapping[str, str], at: str) -> tuple[dict[Path, str], dict]:
    """Return the files to write, with their text, and the commands that stop, reload, and start the job."""
    if host.system == "darwin":
        return _launchd(host, environ, at)
    if host.system.startswith("linux"):
        return _systemd(host, environ, at)
    raise FleetError("sync_refused", "this system has no supported scheduler; schedule `skills_sync.py pull` by hand",
                     remedies=[remedy("schedule `skills_sync.py pull` by hand")])


def _result(outcome: str, files: list[Path], commands: list[list[str]]) -> dict:
    return {"result": {"outcome": outcome, "kind": "skills_sync_job", "files": [str(path) for path in files],
                       "commands": [{"command": command} for command in commands]}}


def _check(host: Host, command: list[str]) -> None:
    done = host.run(command)
    if done.returncode:
        reason = next((line for line in (done.stderr or "").splitlines() if line.strip()), "no reason given")
        raise FleetError("tool_failed", f"{' '.join(command)} exited {done.returncode}: {reason.strip()}",
                         subject=command[0])


def install(host: Host, environ: Mapping[str, str], at: str, dry_run: bool) -> dict:
    """Write the scheduler files and start the job; a dry run prints what it would do and changes nothing."""
    files, commands = plan(host, environ, parse_time(at))
    existing = any(path.exists() for path in files)
    steps = [*commands["stop"], *commands["start"]]
    if dry_run:
        return _result("would_update" if existing else "would_create", list(files), steps)
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(path, text)
    if host.system == "darwin":
        (_home(environ) / "Library" / "Logs").mkdir(parents=True, exist_ok=True)
    for command in commands["stop"]:
        host.run(command)
    for command in commands["start"]:
        _check(host, command)
    return _result("updated" if existing else "created", list(files), steps)


def uninstall(host: Host, environ: Mapping[str, str], dry_run: bool) -> dict:
    """Stop the job and remove only the files `install` writes; a dry run changes nothing."""
    files, commands = plan(host, environ, FALLBACK_TIME)
    present = [path for path in files if path.exists()]
    if not present:
        return _result("unchanged", [], [])
    steps = [*commands["stop"], *commands["after_stop"]]
    if dry_run:
        return _result("would_remove", present, steps)
    for command in commands["stop"]:
        host.run(command)
    for path in present:
        path.unlink()
    for command in commands["after_stop"]:
        host.run(command)
    return _result("removed", present, steps)
