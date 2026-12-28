"""The daemon's smaller parts: the wake log, the health helpers, and the policy reader."""

import threading
from pathlib import Path

from agent_fleet_lib import yaml_subset
from agent_fleet_lib.errors import FleetError

from .daemon_support import (DaemonCase, daemon_health, daemon_loop, daemon_policy, daemon_ports, fleet_monitor_cli,
                             wake_log)

ENTRY = {"at": "2026-12-27T10:00:00-05:00", "captain": "captain", "decision": "skip", "result": "skipped",
         "reason": {"code": "no_reason", "subject": "captain"}}


class WakeLogTests(DaemonCase):
    """The wake log file."""

    def test_entries_are_appended_in_order_under_the_header(self):
        wake_log.append(self.folder, ENTRY)
        wake_log.append(self.folder, {**ENTRY, "at": "2026-12-27T10:01:00-05:00"})
        text = wake_log.log_file(self.folder).read_text(encoding="utf-8")
        self.assertIn("kind: agent-fleet-wake-log", text)
        self.assertEqual([item["at"][11:16] for item in self.entries()], ["10:00", "10:01"])

    def test_an_entry_outside_the_closed_lists_is_refused_and_changes_nothing(self):
        wake_log.append(self.folder, ENTRY)
        for bad in ({**ENTRY, "reason": {"code": "made_up"}}, {**ENTRY, "result": "made_up"},
                    {**ENTRY, "warnings": [{"code": "made_up"}]}, {**ENTRY, "reasons": [{"code": "x", "subject": "s"}]},
                    {**ENTRY, "remedy": {"code": "made_up", "command": []}}):
            with self.subTest(bad=bad), self.assertRaises(FleetError):
                wake_log.append(self.folder, bad)
        self.assertEqual(len(self.entries()), 1)

    def test_a_full_log_moves_to_the_first_rotation_replacing_the_one_before(self):
        for number in range(5):
            wake_log.append(self.folder, {**ENTRY, "at": f"2026-12-27T10:0{number}:00-05:00"}, max_entries=2)
        rotated = yaml_subset.loads((self.folder / wake_log.ROTATED).read_text(encoding="utf-8"))["entries"]
        self.assertEqual(([item["at"][14:16] for item in rotated], [item["at"][14:16] for item in self.entries()]),
                         (["02", "03"], ["04"]))

    def test_a_log_that_does_not_parse_is_renamed_aside_and_a_new_one_begun(self):
        path = wake_log.log_file(self.folder)
        path.parent.mkdir(parents=True)
        header = "schema: 1\nkind: agent-fleet-wake-log\n"
        for broken in ("entries: [unclosed\n", "entries: nope\n"):
            path.write_text(header + broken, encoding="utf-8")
            notes = []
            wake_log.append(self.folder, ENTRY, notes=notes)
            self.assertEqual(notes[0]["code"], "repaired")
        bad = sorted(item.name for item in self.folder.glob("wake_log.bad-*.yaml"))
        self.assertEqual(len(bad), 2)
        self.assertTrue(bad[0].startswith("wake_log.bad-20261227T100000-0500"))
        self.assertEqual(len(self.entries()), 1)

    def test_an_error_that_is_not_a_bad_file_is_not_hidden(self):
        wake_log.append(self.folder, ENTRY)
        wake_log.log_file(self.folder).chmod(0)
        self.addCleanup(wake_log.log_file(self.folder).chmod, 0o644)
        with self.assertRaises(FleetError) as caught:
            wake_log.append(self.folder, ENTRY)
        self.assertEqual(caught.exception.code, "file_unreadable")


class HealthTests(DaemonCase):
    """The daemon's state helpers."""

    def test_a_condition_is_set_once_and_cleared_once(self):
        body = {"degraded": {}}
        self.assertTrue(daemon_health.set_condition(body, "herdr_unreachable", "t", "why"))
        self.assertFalse(daemon_health.set_condition(body, "herdr_unreachable", "t"))
        self.assertEqual(daemon_health.active(body)[0]["detail"], "why")
        self.assertTrue(daemon_health.clear_condition(body, "herdr_unreachable"))
        self.assertFalse(daemon_health.clear_condition(body, "herdr_unreachable"))
        self.assertEqual(daemon_health.active(body), [])

    def test_the_backoff_starts_at_the_tick_doubles_and_stops_at_an_hour(self):
        steps = [0]
        for _ in range(8):
            steps.append(daemon_health.next_backoff(steps[-1], 45))
        self.assertEqual(steps[1:], [45, 90, 180, 360, 720, 1440, 2880, 3600])

    def test_the_sleep_is_clamped_to_a_minute_and_an_hour(self):
        self.assertEqual([daemon_health.sleep_seconds(5, 0), daemon_health.sleep_seconds(300, 0),
                          daemon_health.sleep_seconds(300, 9000)], [60, 300, 3600])

    def test_no_heartbeat_is_never_stale_and_a_fresh_one_is_not(self):
        body = {}
        self.assertIsNone(daemon_health.stale_age(body, self.now, 60))
        daemon_health.beat(body, self.now, 60)
        self.assertIsNone(daemon_health.stale_age(body, self.now, 60))

    def test_the_daemon_moves_only_along_its_machine(self):
        body = {}
        daemon_health.move(body, "starting", "t")
        daemon_health.move(body, "backing_off", "t", 60)
        self.assertEqual(body["daemon"]["state"], "backing_off")
        daemon_health.move(body, "starting", "t2")
        self.assertEqual((body["daemon"]["state"], body["daemon"]["since"]), ("starting", "t2"))
        with self.assertRaises(FleetError):
            daemon_health.move({"daemon": {"state": "stopped", "backoff_seconds": 0, "since": "t"}}, "running", "t")


class PolicyTests(DaemonCase):
    """Reading the policy values."""

    def write(self, text):
        """Write the fleet's policy file."""
        path = self.dir / "xdg" / "agent-fleet" / "fleets" / "demo" / "policy.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_the_values_are_read_and_the_rest_default(self):
        self.write("tick_seconds: 90\nprompting:\n  cooldown_seconds: 10\n  check_in_delay_bound_seconds: 7\n"
                   "log:\n  max_entries: 5\ncaptains:\n  - name: captain\n  - name: second\n")
        policy = daemon_policy.read(self.env, "demo")
        self.assertEqual((policy.tick_seconds, policy.pacing.cooldown_seconds, policy.duties.delay_bound_seconds,
                          policy.keep.max_log_entries, policy.captains), (90, 10, 7, 5, ("captain", "second")))
        self.assertEqual((policy.pacing.max_prompts_per_hour, policy.duties.seconds), (6, 14400))
        self.assertEqual(daemon_policy.reader(self.env, "demo")().tick_seconds, 90)

    def test_the_pool_minimum_is_read_and_defaults_to_three(self):
        self.write("captains:\n  - name: captain\n")
        self.assertEqual(daemon_policy.read(self.env, "demo").keep.evergreen_min_units, 3)
        self.write("evergreen:\n  min_units: 5\ncaptains:\n  - name: captain\n")
        self.assertEqual(daemon_policy.read(self.env, "demo").keep.evergreen_min_units, 5)

    def test_the_wake_file_values_are_read_and_default(self):
        self.write("captains:\n  - name: captain\n")
        policy = daemon_policy.read(self.env, "demo")
        self.assertEqual((policy.pacing.wake_file_ttl_seconds, policy.pacing.wake_file_retention_days), (86400, 7))
        self.write("prompting:\n  wake_file_ttl_seconds: 600\n  wake_file_retention_days: 2\n"
                   "captains:\n  - name: captain\n")
        policy = daemon_policy.read(self.env, "demo")
        self.assertEqual((policy.pacing.wake_file_ttl_seconds, policy.pacing.wake_file_retention_days), (600, 2))

    def test_the_no_idle_and_pacing_values_and_the_admirals_are_read(self):
        self.write("prompting:\n  stuck_input_ticks: 2\nno_idle:\n  outcome_window_minutes: 3\n"
                   "  missing_captain_refire_hours: 1\ncaptains:\n  - name: captain\n    admiral: adm\n"
                   "    admiral_inbox: /i\n  - name: other\n    admiral: adm\n  - name: third\n    admiral_inbox: /i\n")
        policy = daemon_policy.read(self.env, "demo")
        self.assertEqual((policy.pacing.stuck_input_ticks, policy.no_idle.window_minutes, policy.no_idle.refire_hours,
                          policy.no_idle.admirals), (2, 3, 1, {"captain": "adm"}))

    def test_the_hang_watch_values_are_read_and_default(self):
        self.write("captains:\n  - name: captain\n")
        self.assertEqual(daemon_policy.read(self.env, "demo").hang, daemon_policy.hang_watch.Settings())
        self.write("stall:\n  seconds: 600\nhang_watch:\n  miss_ticks: 2\n  min_minutes_between_wakes: 5\n"
                   "captains:\n  - name: captain\n")
        self.assertEqual(daemon_policy.read(self.env, "demo").hang, daemon_policy.hang_watch.Settings(600, 2, 5))

    def test_the_prompt_texts_are_read_and_an_empty_one_is_the_built_in(self):
        self.write("captains:\n  - name: captain\n")
        self.assertEqual(daemon_policy.read(self.env, "demo").pacing.prompts, {})
        self.write("prompt:\n  header: Hi\n  verify_pointer: ''\ncaptains:\n  - name: captain\n")
        self.assertEqual(daemon_policy.read(self.env, "demo").pacing.prompts, {"header": "Hi"})
        for text in ("prompt: nope\n", "prompt:\n  header: 3\n"):
            with self.subTest(text=text):
                self.write(text + "captains:\n  - name: captain\n")
                with self.assertRaises(daemon_loop.PolicyInvalid):
                    daemon_policy.read(self.env, "demo")

    def test_a_missing_unreadable_or_invalid_policy_is_refused(self):
        with self.assertRaises(daemon_loop.PolicyInvalid):
            daemon_policy.read(self.env, "demo")
        for text in ("tick_seconds: 0\ncaptains: []\n", "tick_seconds: true\ncaptains: []\n",
                     "tick_seconds: [\n", "captains: nope\n", "captains:\n  - nope\n", "- a\n"):
            with self.subTest(text=text):
                self.write(text)
                with self.assertRaises(daemon_loop.PolicyInvalid):
                    daemon_policy.read(self.env, "demo")


class PortsTests(DaemonCase):
    """The real clock and the refusal to start without ports."""

    def test_the_waiting_clock_ends_its_sleep_when_a_stop_is_set(self):
        stop = threading.Event()
        clock = fleet_monitor_cli.WaitingClock(stop, lambda: self.now)
        self.assertEqual(clock.now(), self.now)
        stop.set()
        clock.sleep(30)

    def test_the_policy_defaults_are_those_of_the_specification(self):
        policy = daemon_ports.Policy()
        self.assertEqual((policy.tick_seconds, policy.duties.seconds), (60, 14400))


class DutyPolicyTests(DaemonCase):
    """Reading the duty schedule, the quiet hours and the role holders."""

    write = PolicyTests.write

    def read(self, text):
        """Read a policy that lists no captains beside the given keys."""
        self.write("captains: []\n" + text)
        return daemon_policy.read(self.env, "demo")

    def test_the_schedule_the_quiet_hours_and_the_holders_are_read(self):
        policy = self.read(
            "operator_inbox: /op\nschedule:\n  quiet_hours: {start: '22:00', end: '07:00'}\n  duties:\n"
            "    - {name: pace, every_minutes: 60, result_file: pace.yaml, max_age_minutes: 90}\n"
            "    - {name: status-note, at: ['09:00', '17:00'], result_file: /abs/n.yaml, max_age_minutes: 30}\n"
            "quartermaster: {name: qm, urgent_push: [push, -x]}\nadmiral: {name: adm, operator_inbox: /own}\n")
        duties = policy.duties
        self.assertEqual([(item.name, item.every_minutes, item.at, item.max_age_minutes) for item in duties.schedule],
                         [("pace", 60, (), 90), ("status-note", None, ("09:00", "17:00"), 30)])
        self.assertEqual(duties.schedule[0].result_file, self.dir / "state" / "quartermaster" / "pace.yaml")
        self.assertEqual(str(duties.schedule[1].result_file), "/abs/n.yaml")
        self.assertEqual(duties.quiet_hours, ("22:00", "07:00"))
        self.assertEqual(duties.holders, {"quartermaster": daemon_ports.Holder("qm", "/op", ("push", "-x")),
                                          "admiral": daemon_ports.Holder("adm", "/own")})

    def test_a_policy_with_none_of_it_has_no_duties_and_the_state_home_defaults(self):
        policy = self.read("")
        self.assertEqual((policy.duties.schedule, policy.duties.quiet_hours, dict(policy.duties.holders)),
                         ((), None, {}))
        self.assertEqual(daemon_policy.result_path({}, "x.yaml"),
                         Path.home() / ".local" / "state" / "quartermaster" / "x.yaml")
        self.read("schedule: {}\nquartermaster: null\n")

    def test_a_malformed_schedule_or_holder_is_invalid(self):
        duty = "name: d, result_file: r, max_age_minutes: 5"
        for text in ("schedule: {duties: 3}\n", "schedule: {duties: [3]}\n",
                     f"schedule: {{duties: [{{{duty}}}]}}\n",
                     f"schedule: {{duties: [{{{duty}, every_minutes: 5, at: ['09:00']}}]}}\n",
                     f"schedule: {{duties: [{{{duty}, at: []}}]}}\n",
                     f"schedule: {{duties: [{{{duty}, at: ['9:00']}}]}}\n",
                     "schedule: {duties: [{name: d, every_minutes: 5, max_age_minutes: 5}]}\n",
                     "schedule: {duties: [{name: d, every_minutes: 5, result_file: r}]}\n",
                     "schedule: {duties: [{result_file: r, every_minutes: 5, max_age_minutes: 5}]}\n",
                     "schedule: {quiet_hours: 3}\n", "schedule: {quiet_hours: {start: '22:00'}}\n",
                     "quartermaster: 3\n", "quartermaster: {urgent_push: [a]}\n",
                     "admiral: {name: a, urgent_push: x}\n", "admiral: {name: a, urgent_push: [1]}\n",
                     "admiral: {name: a, operator_inbox: 3}\n"):
            with self.subTest(text=text), self.assertRaises(daemon_loop.PolicyInvalid):
                self.read(text)
