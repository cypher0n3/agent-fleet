"""Tests that render the systemd and launchd templates of the daemon, the watchdog, and the budget timers.

Cites docs/specs/fleet-budget.md#timers-and-setup, docs/specs/agent-fleet.md#outside-watchdog, and
docs/specs/fleet-notifications.md#policy-and-environment.
"""

import configparser
import plistlib
import unittest

from agent_fleet_lib.errors import UsageError

from .support import load

unit_templates = load("unit_templates")


def read_unit(name):
    """Return a systemd unit file as sections of keys; a key that repeats keeps its last value."""
    parser = configparser.ConfigParser(interpolation=None, strict=False, comment_prefixes=("#",))
    parser.optionxform = str
    parser.read_string((unit_templates.UNITS / name).read_text(encoding="utf-8"))
    return {section: dict(parser[section]) for section in parser.sections()}


class SystemdTests(unittest.TestCase):
    """The units take the fleet as the instance name."""

    def test_the_watch_runs_a_oneshot_every_five_minutes(self):
        service, timer = (read_unit(name) for name in unit_templates.systemd_files("watch"))
        self.assertEqual(service["Service"]["Type"], "oneshot")
        self.assertTrue(service["Service"]["ExecStart"].endswith("fleet_budget.py watch --fleet %i"))
        self.assertTrue(service["Service"]["ExecStart"].startswith("/usr/bin/env python3 "))
        self.assertEqual(service["Service"]["SuccessExitStatus"], "1")
        self.assertEqual((timer["Timer"]["OnBootSec"], timer["Timer"]["OnUnitActiveSec"]), ("1min", "5min"))
        self.assertEqual(timer["Install"]["WantedBy"], "timers.target")

    def test_the_check_in_runs_hourly(self):
        service, timer = (read_unit(name) for name in unit_templates.systemd_files("check-in"))
        self.assertTrue(service["Service"]["ExecStart"].endswith("fleet_budget.py check-in --fleet %i"))
        self.assertEqual((timer["Timer"]["OnCalendar"], timer["Timer"]["Persistent"]), ("hourly", "true"))

    def test_the_hygiene_count_runs_hourly_and_writes_its_result_file_and_exit_1_is_not_a_failure(self):
        service, timer = (read_unit(name) for name in unit_templates.systemd_files("hygiene"))
        self.assertTrue(service["Service"]["ExecStart"].endswith(
            "repo_hygiene.py --fleet %i --result %S/quartermaster/hygiene.yaml"))
        self.assertEqual(service["Service"]["SuccessExitStatus"], "1")
        self.assertEqual((timer["Timer"]["OnCalendar"], timer["Timer"]["Persistent"]), ("hourly", "true"))

    def test_the_seat_watch_runs_at_minutes_zero_and_thirty_and_a_held_lease_is_not_a_failure(self):
        service, timer = (read_unit(name) for name in unit_templates.systemd_files("seat-watch"))
        self.assertTrue(service["Service"]["ExecStart"].endswith("seat_watch.py --fleet %i"))
        self.assertEqual(service["Service"]["SuccessExitStatus"], "12")
        self.assertEqual(timer["Timer"]["OnCalendar"], "*:00,30")

    def test_the_daemon_unit_starts_after_herdr_restarts_on_failure_and_not_on_exit_11_or_16(self):
        (service,) = (read_unit(name) for name in unit_templates.systemd_files("daemon"))
        self.assertEqual(service["Unit"]["After"], "herdr.service")
        self.assertTrue(service["Service"]["ExecStart"].endswith("fleet_monitor.py run --fleet %i"))
        self.assertEqual((service["Service"]["Restart"], service["Service"]["RestartPreventExitStatus"]),
                         ("on-failure", "11 16"))
        self.assertNotIn("Before", service["Unit"])
        self.assertEqual(service["Install"]["WantedBy"], "default.target")

    def test_the_watchdog_runs_a_oneshot_every_five_minutes_and_exit_1_is_not_a_failure(self):
        service, timer = (read_unit(name) for name in unit_templates.systemd_files("watchdog"))
        self.assertEqual(service["Service"]["Type"], "oneshot")
        self.assertTrue(service["Service"]["ExecStart"].endswith("fleet_monitor_watchdog.py --fleet %i"))
        self.assertEqual(service["Service"]["SuccessExitStatus"], "1")
        self.assertEqual((timer["Timer"]["OnBootSec"], timer["Timer"]["OnUnitActiveSec"]), ("1min", "5min"))

    def test_the_daemon_and_watchdog_units_set_the_session_bus_and_no_unit_names_a_folder_of_the_fleet(self):
        bus = "Environment=DBUS_SESSION_BUS_ADDRESS=unix:path=%t/bus"
        for tool in unit_templates.TOOLS:
            for name in unit_templates.systemd_files(tool):
                text = (unit_templates.UNITS / name).read_text(encoding="utf-8")
                self.assertEqual(bus in text, tool in ("daemon", "watchdog") and name.endswith(".service"), name)
                self.assertEqual(sum(line.startswith("Environment") for line in text.splitlines()),
                                 int(bus in text), name)
                self.assertNotIn("config/agent-fleet", text)


class LaunchdTests(unittest.TestCase):
    """The plists are filled from HOME, the fleet, and the XDG state folder."""

    def render(self, tool):
        """Return the parsed plist of a tool."""
        text = unit_templates.render_plist(tool, "demo", "/h", "/h/state")
        for placeholder in unit_templates.PLACEHOLDERS:
            self.assertNotIn(placeholder, text)
        return plistlib.loads(text.encode("utf-8"))

    def test_the_watch_runs_at_load_and_every_300_seconds(self):
        found = self.render("watch")
        self.assertEqual(found["Label"], "quartermaster-budget-watch.demo")
        self.assertEqual(found["ProgramArguments"][:2], ["/usr/bin/env", "python3"])
        self.assertEqual(found["ProgramArguments"][3:], ["watch", "--fleet", "demo"])
        self.assertEqual((found["StartInterval"], found["RunAtLoad"]), (300, True))

    def test_the_check_in_runs_at_load_and_at_minute_zero(self):
        found = self.render("check-in")
        self.assertEqual(found["StartCalendarInterval"], {"Minute": 0})
        self.assertEqual(found["ProgramArguments"][3:], ["check-in", "--fleet", "demo"])
        self.assertTrue(found["RunAtLoad"])

    def test_the_hygiene_count_runs_at_load_and_at_minute_zero_and_writes_its_result_file(self):
        found = self.render("hygiene")
        self.assertEqual(found["StartCalendarInterval"], {"Minute": 0})
        self.assertEqual(found["ProgramArguments"][3:],
                         ["--fleet", "demo", "--result", "/h/state/quartermaster/hygiene.yaml"])
        self.assertTrue(found["RunAtLoad"])

    def test_the_seat_watch_runs_at_load_and_at_minutes_zero_and_thirty(self):
        found = self.render("seat-watch")
        self.assertEqual(found["StartCalendarInterval"], [{"Minute": 0}, {"Minute": 30}])
        self.assertEqual(found["ProgramArguments"][3:], ["--fleet", "demo"])
        self.assertTrue(found["RunAtLoad"])

    def test_the_daemon_runs_in_launchd_mode_and_is_kept_alive_only_after_a_failure(self):
        found = self.render("daemon")
        self.assertEqual(found["Label"], "fleet-monitor.demo")
        self.assertEqual(found["ProgramArguments"][3:], ["run", "--fleet", "demo", "--launchd"])
        self.assertEqual((found["KeepAlive"], found["ThrottleInterval"], found["RunAtLoad"]),
                         ({"SuccessfulExit": False}, 30, True))
        self.assertEqual(found["StandardOutPath"], "/h/state/fleet-monitor/demo/daemon.log")

    def test_the_watchdog_runs_at_load_and_every_300_seconds(self):
        found = self.render("watchdog")
        self.assertEqual(found["Label"], "fleet-monitor-watchdog.demo")
        self.assertEqual(found["ProgramArguments"][3:], ["--fleet", "demo"])
        self.assertEqual((found["StartInterval"], found["RunAtLoad"]), (300, True))

    def test_every_job_declares_the_homebrew_paths_logs_under_the_state_folder_and_only_the_daemon_keeps_alive(self):
        for tool in unit_templates.TOOLS:
            found = self.render(tool)
            self.assertIn("/opt/homebrew/bin", found["EnvironmentVariables"]["PATH"])
            self.assertIn("/usr/local/bin", found["EnvironmentVariables"]["PATH"])
            self.assertEqual(found["EnvironmentVariables"]["HOME"], "/h")
            self.assertTrue(found["StandardOutPath"].startswith("/h/state/fleet-monitor/demo/"))
            self.assertEqual(found["StandardErrorPath"], found["StandardOutPath"])
            self.assertEqual("KeepAlive" in found, tool == "daemon")

    def test_an_unknown_tool_or_a_bad_fleet_name_is_refused(self):
        with self.assertRaises(UsageError):
            unit_templates.render_plist("nothing", "demo", "/h", "/s")
        with self.assertRaises(UsageError):
            unit_templates.systemd_files("nothing")
        with self.assertRaises(UsageError):
            unit_templates.render_plist("watch", "../x", "/h", "/s")
