"""The notifier module: build and run the platform command that shows one desktop notification.

Satisfies docs/specs/fleet-notifications.md#notifier-module (`notify-send` on a freedesktop desktop, `osascript`
with a fixed script and the text as separate arguments on macOS, a fixed PowerShell toast with UTF-8 base64 arguments
under WSL; every command is an argv list run without a shell and ended after 5 seconds; `&`, `<`, and `>` are escaped
for `notify-send` only), #policy-and-environment (`desktop` is `auto`, `on`, or `off`; `auto` resolves to off when
nothing can show a note, and the session bus socket must exist before the desktop counts as reachable), and #failure
(the facts the degraded conditions are computed from).

Everything the module needs from the machine comes in through `Host`, so a test supplies each part and never runs a
real notifier.
"""

from __future__ import annotations

import base64
import re
import shutil
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from platform import system as system_name

from .notifier_health import Found

TIMEOUT_SECONDS = 5
TITLE_CAP = 200
BODY_CAP = 400
SENT = "sent"
FAILED = "failed"
SKIPPED = "skipped"
DESKTOP_MODES = ("auto", "on", "off")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]+")
_ESCAPES = {"&": "&amp;", "<": "&lt;", ">": "&gt;"}
MAC_SCRIPT = ("on run argv", "display notification (item 2 of argv) with title (item 1 of argv)", "end run")
WSL_SCRIPT = (
    "$t=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($args[0]));"
    "$b=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($args[1]));"
    "[void][Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime];"
    "$x=[Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent('ToastText02');"
    "$n=$x.GetElementsByTagName('text');[void]$n.Item(0).AppendChild($x.CreateTextNode($t));"
    "[void]$n.Item(1).AppendChild($x.CreateTextNode($b));"
    "$a=[Windows.UI.Notifications.ToastNotification]::new($x);"
    "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('agent-fleet').Show($a)")


def run_command(argv: list[str], timeout: float) -> int:
    """Run an argv list with no shell and return its exit status; a run past the timeout raises `TimeoutError`."""
    try:
        return subprocess.run(argv, check=False, timeout=timeout, capture_output=True).returncode
    except subprocess.TimeoutExpired as error:
        raise TimeoutError(f"{argv[0]} ran past {timeout} seconds") from error


@dataclass(frozen=True)
class Host:
    """What the notifier asks of the machine: the system, the environment, the kernel text, and the three actions."""

    system: str
    environ: Mapping[str, str]
    osrelease: str
    which: Callable[[str], str | None]
    socket_exists: Callable[[str], bool]
    run: Callable[[list[str], float], int] = run_command


def real_host(environ: Mapping[str, str]) -> Host:
    """Return the host this process runs on, read from the machine."""
    try:
        osrelease = Path("/proc/sys/kernel/osrelease").read_text(encoding="utf-8")
    except OSError:
        osrelease = ""
    return Host(system_name(), environ, osrelease, shutil.which, lambda path: Path(path).exists())


def one_line(text: str) -> str:
    """Return the text as one printable line: each run of control characters or breaks is a space, ends trimmed."""
    return re.sub(r"\s+", " ", _CONTROL.sub(" ", text)).strip()


def escape_markup(text: str) -> str:
    """Return the text with `&`, `<`, and `>` written as entities, for desktops that render body markup."""
    return "".join(_ESCAPES.get(character, character) for character in text)


def is_wsl(host: Host) -> bool:
    """Whether the host is Windows under WSL, by `WSL_DISTRO_NAME` or `microsoft` in the kernel's release text."""
    return bool(host.environ.get("WSL_DISTRO_NAME")) or "microsoft" in host.osrelease.lower()


def bus_socket(host: Host) -> str:
    """Return the session bus socket path: the one `DBUS_SESSION_BUS_ADDRESS` names, else `$XDG_RUNTIME_DIR/bus`."""
    address = host.environ.get("DBUS_SESSION_BUS_ADDRESS", "")
    found = re.search(r"unix:path=([^,;]+)", address)
    if found:
        return found.group(1)
    return str(Path(host.environ.get("XDG_RUNTIME_DIR", "/run/user/0")) / "bus")


@dataclass(frozen=True)
class Resolved:
    """How `desktop` resolves on this host: the platform, whether a note can be shown, why not, and the facts."""

    platform: str | None
    send: bool
    reason: str | None
    found: Found


def _platform(host: Host) -> tuple[str | None, str | None, bool, bool]:
    """Return the platform, its command, whether the command exists, and whether its session is reachable."""
    if host.system == "Darwin":
        return "macos", "osascript", host.which("osascript") is not None, True
    if host.system == "Linux" and host.socket_exists(bus_socket(host)):
        return "linux", "notify-send", host.which("notify-send") is not None, True
    if host.system == "Linux" and is_wsl(host):
        return "wsl", "powershell.exe", host.which("powershell.exe") is not None, True
    if host.system == "Linux":
        return "linux", "notify-send", host.which("notify-send") is not None, False
    return None, None, False, False


def resolve(desktop: str, host: Host) -> Resolved:
    """Resolve `desktop` for this host: `off` sends nothing, `on` always tries, `auto` sends when it can."""
    platform, _, command_exists, reachable = _platform(host)
    found = Found(desktop, command_exists, reachable)
    if desktop == "off":
        return Resolved(platform, False, "desktop_off", found)
    reason = None if command_exists and reachable and platform else (
        "no_session_bus" if not reachable else "notifier_missing")
    return Resolved(platform, desktop == "on" or reason is None, reason, found)


def argv_for(platform: str, title: str, body: str, urgency: str | None = None) -> list[str]:
    """Return the command that shows the note; the text is always its own argument, never part of a script."""
    if platform == "macos":
        script = [item for line in MAC_SCRIPT for item in ("-e", line)]
        return ["osascript", *script, title, body]
    if platform == "wsl":
        return ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", WSL_SCRIPT, _base64(title),
                _base64(body)]
    flags = ["--urgency", urgency] if urgency else []
    return ["notify-send", *flags, "--", escape_markup(title), escape_markup(body)]


@dataclass(frozen=True)
class Outcome:
    """What one send did: `sent`, `failed`, or `skipped`, the cause code, a detail line, and the facts it saw."""

    result: str
    cause: str | None
    detail: str | None
    found: Found


def send(host: Host, desktop: str, title: str, body: str, urgency: str | None = None,
         body_cap: int = BODY_CAP) -> Outcome:
    """Show one note.

    A note is `skipped` when `desktop` is `off`, or `auto` resolves to off, and `failed` when the mode is `on` and the
    notifier or its session is missing, or the command exits non-zero or runs past the timeout. The text is cut to
    the caps, and callers that must not cut pass a cap that fits.
    """
    resolved = resolve(desktop, host)
    if not resolved.send:
        return Outcome(SKIPPED, resolved.reason, None, resolved.found)
    if resolved.reason:
        return Outcome(FAILED, resolved.reason, f"cannot show a note: {resolved.reason}", resolved.found)
    argv = argv_for(str(resolved.platform), title[:TITLE_CAP], body[:body_cap], urgency)
    try:
        status = host.run(argv, TIMEOUT_SECONDS)
    except (OSError, TimeoutError) as error:
        return Outcome(FAILED, "notifier_failing", str(error), _failed(resolved.found))
    if status:
        return Outcome(FAILED, "notifier_failing", f"{argv[0]} exited {status}", _failed(resolved.found))
    return Outcome(SENT, None, None, _sent(resolved.found))


def _base64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def _failed(found: Found) -> Found:
    return Found(found.mode, found.command_exists, found.socket_exists, send_failed=True)


def _sent(found: Found) -> Found:
    return Found(found.mode, found.command_exists, found.socket_exists, sent_ok=True)
