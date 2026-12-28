"""Tests that render the systemd and launchd templates of the budget watch and check-in timers.

Cites docs/specs/fleet-budget.md#timers-and-setup and docs/specs/agent-fleet.md#outside-watchdog.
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

    def test_no_unit_names_a_folder_of_the_fleet_or_the_environment(self):
        for tool in unit_templates.TOOLS:
            for name in unit_templates.systemd_files(tool):
                text = (unit_templates.UNITS / name).read_text(encoding="utf-8")
                self.assertNotIn("Environment", text)
                self.assertNotIn("config/agent-fleet", text)


class LaunchdTests(unittest.TestCase):
    """The plists are filled from HOME, the fleet, and the XDG state folder."""

    def render(self, tool):
        """Return the parsed plist of a tool."""
        text = unit_templates.render_plist(tool, "demo", "/Users/op", "/Users/op/.local/state")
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

    def test_both_declare_the_homebrew_paths_log_under_the_state_folder_and_never_keep_alive(self):
        for tool in unit_templates.TOOLS:
            found = self.render(tool)
            self.assertIn("/opt/homebrew/bin", found["EnvironmentVariables"]["PATH"])
            self.assertIn("/usr/local/bin", found["EnvironmentVariables"]["PATH"])
            self.assertEqual(found["EnvironmentVariables"]["HOME"], "/Users/op")
            self.assertTrue(found["StandardOutPath"].startswith("/Users/op/.local/state/fleet-monitor/demo/"))
            self.assertEqual(found["StandardErrorPath"], found["StandardOutPath"])
            self.assertNotIn("KeepAlive", found)

    def test_an_unknown_tool_or_a_bad_fleet_name_is_refused(self):
        with self.assertRaises(UsageError):
            unit_templates.render_plist("daemon", "demo", "/h", "/s")
        with self.assertRaises(UsageError):
            unit_templates.render_plist("watch", "../x", "/h", "/s")
