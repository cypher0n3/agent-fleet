"""The hang watch list file and its writer command."""

import sys
from pathlib import Path

from .daemon_support import DaemonCase
from .event_support import load

watch_list = load("watch_list")

FILE = """schema: 1
kind: agent-fleet-hang-watch
captains:
  captain:
    - name: Worker1
    - pane: "w1:p4"
    - name: 7
    - stray
  other:
    - name: x
"""


class ListTests(DaemonCase):
    """Reading and removing."""

    def write(self, text):
        """Write the fleet's list file."""
        path = watch_list.list_file(self.env, "demo")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_names_come_in_lowercase_and_panes_with_their_prefix(self):
        self.write(FILE)
        self.assertEqual(watch_list.read(self.env, "demo", "captain"), ["worker1", "pane:w1:p4"])
        self.assertEqual(watch_list.read(self.env, "demo", "nobody"), [])

    def test_a_missing_or_malformed_file_is_an_empty_list(self):
        self.assertEqual(watch_list.read(self.env, "demo", "captain"), [])
        head = "kind: agent-fleet-hang-watch\n"
        for text in ("x: [unclosed\n", "- a\n", "kind: other\ncaptains: {captain: [{name: a}]}\n",
                     head + "captains: 3\n", head + "captains: {captain: 3}\n"):
            with self.subTest(text=text):
                self.write(text)
                self.assertEqual(watch_list.read(self.env, "demo", "captain"), [])

    def test_a_removal_runs_the_policy_command_and_reports_its_failure(self):
        calls, answers = [], [(0, ""), (3, "locked\n"), (1, "")]

        def run(argv, text, environ):
            calls.append((argv, text, environ))
            return answers.pop(0)

        lists = watch_list.FileLists(self.env, "demo", Path("/x/fleet_monitor_policy.py"), run)
        self.assertEqual([lists.remove("captain", "w1"), lists.remove("captain", "w2"), lists.remove("captain", "w3")],
                         [None, "locked", "fleet_monitor_policy.py exited 1"])
        self.assertEqual(calls[0][0], [sys.executable, "/x/fleet_monitor_policy.py", "watch", "remove", "captain", "w1",
                                       "--fleet", "demo"])
        self.write(FILE)
        self.assertEqual(lists.read("captain"), ["worker1", "pane:w1:p4"])

    def test_an_add_runs_the_policy_command_and_reports_its_failure(self):
        calls, answers = [], [(0, ""), (2, "refused\n")]

        def run(argv, text, environ):
            calls.append((argv, text, environ))
            return answers.pop(0)

        lists = watch_list.FileLists(self.env, "demo", Path("/x/fleet_monitor_policy.py"), run)
        self.assertEqual([lists.add("captain", "w1"), lists.add("captain", "pane:w1:p4")], [None, "refused"])
        self.assertEqual(calls[1][0], [sys.executable, "/x/fleet_monitor_policy.py", "watch", "add", "captain",
                                       "pane:w1:p4", "--fleet", "demo"])
