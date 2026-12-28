"""Tests of the notifier module: platform choice, the commands, the escaping, and the outcomes.

Cites docs/specs/fleet-notifications.md#notifier-module, #policy-and-environment, #failure.
"""

import base64
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from .support import load

notifier = load("notifier")
ENV = {"XDG_RUNTIME_DIR": "/run/user/1000"}


def host(system="Linux", environ=None, osrelease="", commands=("notify-send",), sockets=("/run/user/1000/bus",),
         run=None, calls=None):
    """Return a host with the given commands and sockets, and a runner that records its argv in `calls`."""
    calls = [] if calls is None else calls

    def default(argv, timeout):
        calls.append((argv, timeout))
        return 0

    return notifier.Host(system, ENV if environ is None else environ, osrelease,
                         lambda name: f"/usr/bin/{name}" if name in commands else None,
                         lambda path: path in sockets, run or default)


class TextTests(unittest.TestCase):
    """The text helpers."""

    def test_one_line_and_escape(self):
        self.assertEqual(notifier.one_line("a\tb\n\n c\x00d  "), "a b c d")
        self.assertEqual(notifier.escape_markup("a & <b> c"), "a &amp; &lt;b&gt; c")

    def test_the_bus_socket_comes_from_the_address_or_the_runtime_folder(self):
        self.assertEqual(notifier.bus_socket(host(environ={"DBUS_SESSION_BUS_ADDRESS": "unix:path=/x/bus,guid=1"})),
                         "/x/bus")
        self.assertEqual(notifier.bus_socket(host()), "/run/user/1000/bus")

    def test_wsl_by_name_or_kernel_text(self):
        self.assertTrue(notifier.is_wsl(host(environ={"WSL_DISTRO_NAME": "Ubuntu"})))
        self.assertTrue(notifier.is_wsl(host(osrelease="5.15-Microsoft-standard")))
        self.assertFalse(notifier.is_wsl(host()))


class ResolveTests(unittest.TestCase):
    """What `desktop` resolves to."""

    def test_linux_with_a_bus_and_the_command(self):
        found = notifier.resolve("auto", host())
        self.assertEqual((found.platform, found.send, found.reason), ("linux", True, None))

    def test_off_sends_nothing(self):
        found = notifier.resolve("off", host())
        self.assertEqual((found.send, found.reason), (False, "desktop_off"))

    def test_auto_resolves_to_off_and_on_still_tries(self):
        for desktop, send in (("auto", False), ("on", True)):
            missing = notifier.resolve(desktop, host(commands=()))
            nobus = notifier.resolve(desktop, host(sockets=()))
            self.assertEqual((missing.send, missing.reason), (send, "notifier_missing"))
            self.assertEqual((nobus.send, nobus.reason), (send, "no_session_bus"))

    def test_macos_and_wsl_and_other_systems(self):
        mac = notifier.resolve("auto", host("Darwin", commands=("osascript",), sockets=()))
        self.assertEqual((mac.platform, mac.send), ("macos", True))
        wsl = notifier.resolve("auto", host(environ={"WSL_DISTRO_NAME": "U"}, commands=("powershell.exe",),
                                            sockets=()))
        self.assertEqual((wsl.platform, wsl.send), ("wsl", True))
        nointerop = notifier.resolve("auto", host(environ={"WSL_DISTRO_NAME": "U"}, commands=(), sockets=()))
        self.assertEqual((nointerop.send, nointerop.reason), (False, "notifier_missing"))
        other = notifier.resolve("on", host("Windows"))
        self.assertEqual((other.platform, other.send, other.reason), (None, True, "no_session_bus"))


class ArgvTests(unittest.TestCase):
    """The commands."""

    def test_notify_send_escapes_and_separates_the_text(self):
        self.assertEqual(notifier.argv_for("linux", "a & b", "<x>", "critical"),
                         ["notify-send", "--urgency", "critical", "--", "a &amp; b", "&lt;x&gt;"])
        self.assertEqual(notifier.argv_for("linux", "-t", "b")[:2], ["notify-send", "--"])

    def test_osascript_takes_the_text_as_arguments_and_never_in_the_script(self):
        argv = notifier.argv_for("macos", "t'\"", "b & c")
        self.assertEqual(argv[0], "osascript")
        self.assertEqual(argv[-2:], ["t'\"", "b & c"])
        self.assertNotIn("b & c", " ".join(argv[1:-2]))
        self.assertEqual(argv.count("-e"), 3)

    def test_the_toast_script_is_fixed_and_the_text_is_base64(self):
        argv = notifier.argv_for("wsl", "tïtle", "bödy; rm -rf")
        self.assertEqual(argv[:4], ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command"])
        self.assertEqual(argv[4], notifier.WSL_SCRIPT)
        self.assertEqual([base64.b64decode(item).decode() for item in argv[5:]], ["tïtle", "bödy; rm -rf"])


class SendTests(unittest.TestCase):
    """Running the command."""

    def test_a_sent_note_runs_the_command_with_the_timeout_and_the_caps(self):
        calls = []
        made = host(calls=calls)
        outcome = notifier.send(made, "auto", "t" * 300, "b" * 500, "normal")
        self.assertEqual((outcome.result, outcome.cause, outcome.found.sent_ok), ("sent", None, True))
        argv, timeout = calls[0]
        self.assertEqual((timeout, len(argv[-2]), len(argv[-1])), (5, 200, 400))
        notifier.send(made, "auto", "t", "b" * 500, None, 1600)
        self.assertEqual(len(calls[1][0][-1]), 500)

    def test_a_skip_and_a_failure_to_start(self):
        outcome = notifier.send(host(), "off", "t", "b")
        self.assertEqual((outcome.result, outcome.cause), ("skipped", "desktop_off"))
        outcome = notifier.send(host(commands=()), "on", "t", "b")
        self.assertEqual((outcome.result, outcome.cause, outcome.found.command_exists), ("failed", "notifier_missing",
                                                                                         False))
        self.assertIn("notifier_missing", outcome.detail)

    def test_a_failing_command_marks_the_facts(self):
        def fail(argv, timeout):
            raise TimeoutError("slow")

        for run, text in ((lambda argv, timeout: 3, "exited 3"), (fail, "slow"),
                          (mock.Mock(side_effect=OSError("gone")), "gone")):
            outcome = notifier.send(host(run=run), "auto", "t", "b")
            self.assertEqual((outcome.result, outcome.cause, outcome.found.send_failed), ("failed", "notifier_failing",
                                                                                          True))
            self.assertIn(text, outcome.detail)


class RunCommandTests(unittest.TestCase):
    """The real runner, with the process call replaced."""

    def test_status_and_timeout(self):
        with mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=2)) as called:
            self.assertEqual(notifier.run_command(["x"], 5), 2)
        self.assertEqual(called.call_args.kwargs["timeout"], 5)
        with mock.patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("x", 5)):
            with self.assertRaises(TimeoutError):
                notifier.run_command(["x"], 5)


class RealHostTests(unittest.TestCase):
    """The host read from the machine."""

    def test_the_real_host_reads_the_machine_without_running_anything(self):
        found = notifier.real_host({"HOME": "/h"})
        self.assertIsInstance(found.osrelease, str)
        self.assertIsNone(found.which("agent-fleet-no-such-command"))
        self.assertFalse(found.socket_exists("/nonexistent-agent-fleet-socket"))
        with mock.patch.object(Path, "read_text", side_effect=OSError):
            self.assertEqual(notifier.real_host({}).osrelease, "")


if __name__ == "__main__":
    unittest.main()
