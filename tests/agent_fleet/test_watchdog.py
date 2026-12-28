"""The outside watchdog: the platform queries, the verdict, the alert files, and one run of the tool.

Cites R-FLEET-061, R-FLEET-123 and docs/specs/agent-fleet.md#outside-watchdog.
"""

import io
import unittest
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest import mock

from agent_fleet_lib import yaml_subset
from agent_fleet_lib.errors import FleetError

from . import support
from .daemon_support import daemon_health
from .event_support import EventCase, load

scheduler, checks, alerts_module = load("watchdog_scheduler"), load("watchdog_checks"), load("watchdog_alerts")
event_support_monitor_state = load("monitor_state")
policy_module, cli, inbox = load("watchdog_policy"), load("fleet_monitor_watchdog_cli"), load("inbox")
escalation_ports = load("escalation_ports")


class Platform:
    """Answers the platform queries from a table of command words; an answer of None is a command that cannot run."""

    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def __call__(self, argv):
        self.asked.append(argv)
        for words, answer in self.answers.items():
            if all(word in argv for word in words):
                return answer
        return None


def systemd(enabled="enabled", active="active", pid="42", etime="10:00"):
    """Return the answers of a user systemd."""
    return Platform({("is-enabled",): (0 if enabled == "enabled" else 1, enabled + "\n"),
                     ("is-active",): (0 if active == "active" else 3, active + "\n"),
                     ("MainPID",): (0, pid + "\n"), ("ps",): (0, f" {etime}\n")})


LAUNCHD = "fleet-monitor.demo = {\n\tactive count = 1\n\tstate = {state}\n\tpid = 77\n}\n"


class SchedulerTests(unittest.TestCase):
    """What the platform says."""

    def test_an_enabled_running_unit_has_the_age_of_its_main_process(self):
        query = systemd(etime="1-02:03:04")
        unit = scheduler.ask("linux", query, "demo", 1000)
        self.assertEqual((unit.enabled, unit.running, unit.age_seconds, unit.down), (True, True, 93784, False))
        self.assertIn(["systemctl", "--user", "show", "-p", "MainPID", "--value", "fleet-monitor@demo.service"],
                      query.asked)

    def test_enabled_but_not_running_is_down_and_a_disabled_unit_is_not(self):
        self.assertTrue(scheduler.ask("linux", systemd(active="failed"), "demo", 1).down)
        unit = scheduler.ask("linux", systemd(enabled="disabled", active="inactive"), "demo", 1)
        self.assertEqual((unit.enabled, unit.running, unit.down), (False, False, False))

    def test_an_answer_that_is_only_half_known_leaves_the_other_part_unknown(self):
        unit = scheduler.ask("linux", Platform({("is-enabled",): (0, "enabled\n")}), "demo", 1)
        self.assertEqual((unit.enabled, unit.running), (True, None))
        unit = scheduler.ask("linux", Platform({("is-active",): (0, "active\n"), ("MainPID",): (1, "")}), "demo", 1)
        self.assertEqual((unit.enabled, unit.running, unit.age_seconds), (None, True, None))

    def test_no_systemd_answer_is_heartbeat_only_with_a_note(self):
        for query in (Platform({}), Platform({("is-enabled",): (1, "Failed to connect to bus\n")})):
            unit = scheduler.ask("linux", query, "demo", 1)
            self.assertEqual((unit.enabled, unit.running, unit.down), (None, None, False))
            self.assertIn("only the heartbeat", unit.note)

    def test_a_main_pid_that_is_zero_or_a_bad_etime_leaves_the_age_unknown(self):
        self.assertIsNone(scheduler.ask("linux", systemd(pid="0"), "demo", 1).age_seconds)
        self.assertIsNone(scheduler.ask("linux", systemd(etime="soon"), "demo", 1).age_seconds)
        self.assertEqual(scheduler.elapsed_seconds("05:07"), 307)
        self.assertEqual(scheduler.elapsed_seconds("2:05:07"), 7507)

    def test_only_a_running_launchd_state_is_running(self):
        for state, running in (("running", True), ("spawn scheduled", False), ("SIGTERMed", False), ("odd", False)):
            with self.subTest(state=state):
                query = Platform({("launchctl",): (0, LAUNCHD.replace("{state}", state)), ("ps",): (0, "10:00\n")})
                unit = scheduler.ask("darwin", query, "demo", 501)
                self.assertEqual((unit.enabled, unit.running, unit.age_seconds), (True, running, 600 if running
                                                                                  else None))
                self.assertEqual(query.asked[0], ["launchctl", "print", "gui/501/fleet-monitor.demo"])

    def test_a_missing_job_a_failed_query_and_a_malformed_answer_are_never_down(self):
        cases = {"not loaded": (113, "Could not find service \"x\" in domain\n"), "failed": (1, "boom\n"),
                 "malformed": (0, "garbage\n"), "cannot run": None}
        for name, answer in cases.items():
            with self.subTest(name):
                unit = scheduler.ask("darwin", Platform({("launchctl",): answer} if answer else {}), "demo", 1)
                self.assertEqual((unit.enabled, unit.running, unit.down), (None, None, False))
                self.assertIn("only the heartbeat", unit.note)

    def test_windows_and_unknown_platforms_are_heartbeat_only_and_say_so(self):
        unit = scheduler.ask("win32", Platform({}), "demo", 0)
        self.assertEqual((unit.platform, unit.enabled, unit.running), ("win32", None, None))
        self.assertIn("daemon-down check is skipped", unit.note)

    def test_a_command_that_is_missing_or_times_out_gives_none_and_one_that_runs_gives_its_output(self):
        self.assertIsNone(scheduler.system_query(["no-such-command-for-the-watchdog"]))
        self.assertEqual(scheduler.system_query(["true"]), (0, ""))
        with mock.patch("subprocess.run", side_effect=scheduler.subprocess.TimeoutExpired("x", 1)):
            self.assertIsNone(scheduler.system_query(["sleep", "100"]))


def facts(**more):
    """Return the facts of a healthy fleet, with changes."""
    base = {"readable": True, "has_heartbeat": True, "late": None, "unit": scheduler.Unit("linux", True, True, 900),
            "limits": checks.Limits(120, 600), "herdr_seconds": None, "age_seconds": 30}
    return checks.Facts(**{**base, **more})


class VerdictTests(unittest.TestCase):
    """What the facts mean."""

    def test_a_fresh_heartbeat_and_a_running_daemon_is_healthy(self):
        verdict = checks.judge(facts())
        self.assertEqual((verdict.stale, verdict.herdr, verdict.fresh), (None, False, True))

    def test_a_heartbeat_that_is_too_old_is_stale_at_once_even_inside_the_grace(self):
        unit = scheduler.Unit("linux", True, True, 5)
        self.assertEqual(checks.judge(facts(late=400, unit=unit)).stale, "stale_heartbeat")

    def test_an_enabled_daemon_that_is_not_running_is_down_with_or_without_a_heartbeat(self):
        unit = scheduler.Unit("linux", True, False)
        missing = facts(unit=unit, readable=False, has_heartbeat=False)
        for found in (facts(unit=unit), facts(unit=unit, late=900), missing):
            self.assertEqual(checks.judge(found).stale, "daemon_down")

    def test_a_missing_heartbeat_is_stale_unless_the_daemon_is_running_and_young(self):
        young = scheduler.Unit("linux", True, True, 30)
        verdict = checks.judge(facts(readable=False, has_heartbeat=False, unit=young))
        self.assertEqual((verdict.stale, verdict.grace), (None, {"age_seconds": 30, "grace_seconds": 120}))
        for unit in (scheduler.Unit("linux", True, True, 120), scheduler.Unit("linux", True, True, None),
                     scheduler.Unit("linux"), scheduler.Unit("linux", False, False, None)):
            with self.subTest(unit=unit):
                self.assertEqual(checks.judge(facts(has_heartbeat=False, unit=unit)).stale, "stale_heartbeat")

    def test_the_notes_of_the_platform_are_carried(self):
        self.assertEqual(checks.judge(facts(unit=scheduler.Unit("win32", note="n"))).notes, ["n"])

    def test_herdr_unreachable_needs_a_full_window_and_a_daemon_that_is_alive(self):
        self.assertFalse(checks.judge(facts(herdr_seconds=599)).herdr)
        self.assertTrue(checks.judge(facts(herdr_seconds=600)).herdr)
        unit = scheduler.Unit("linux", False, False)
        self.assertFalse(checks.judge(facts(herdr_seconds=900, unit=unit, late=900)).herdr)
        self.assertTrue(checks.judge(facts(herdr_seconds=900, unit=scheduler.Unit("linux"))).herdr)
        self.assertTrue(checks.judge(facts(herdr_seconds=900, unit=scheduler.Unit("linux", True, False),
                                           late=900)).herdr)


class FolderCase(EventCase):
    """A scratch operator inbox."""

    def setUp(self):
        super().setUp()
        self.folder = self.dir / "operator-inbox"

    def files(self):
        """Return the inbox's file names and the names in read/."""
        return ([path.name for path in sorted(self.folder.glob("*.md"))],
                [path.name for path in sorted((self.folder / "read").glob("*.md"))])


class InboxAlertTests(FolderCase):
    """The alert files of the operator inbox."""

    def setUp(self):
        super().setUp()
        self.alerts = alerts_module.InboxAlerts(self.folder, "demo")

    def test_a_new_episode_writes_one_alert_file_and_a_repeat_writes_nothing(self):
        self.assertEqual(self.alerts.open("daemon-stale:demo", "stale_heartbeat", "text\n", self.now), (True, None))
        self.assertEqual(self.alerts.open("daemon-stale:demo", "daemon_down", "other\n", self.now), (False, None))
        names, _ = self.files()
        self.assertEqual(names, ["20261227T100000-0500-fleet-monitor-daemon-stale-demo.md"])
        item = inbox.read_item(self.folder / names[0], True)
        self.assertEqual((item.front["message_kind"], item.front["state"], item.front["key"], item.front["class"],
                          item.front["closed_at"], item.front["to"], item.body),
                         ("alert", "open", "daemon-stale:demo", "stale_heartbeat", None, "operator@demo", "text\n"))

    def test_recovery_appends_the_line_and_closes_the_file_in_place_wherever_it_is(self):
        self.alerts.open("daemon-stale:demo", "stale_heartbeat", "text\n", self.now)
        name = self.files()[0][0]
        (self.folder / "read").mkdir()
        (self.folder / name).rename(self.folder / "read" / name)
        self.tick(minutes=5)
        self.assertTrue(self.alerts.close("daemon-stale:demo", self.now))
        item = inbox.read_item(self.folder / "read" / name, False)
        self.assertEqual((item.front["state"], item.front["closed_at"]), ("closed", self.stamp()))
        self.assertTrue(item.body.endswith(f"\nrecovered {self.stamp()}\n"))
        self.assertFalse(self.alerts.close("daemon-stale:demo", self.now))

    def test_a_closed_alert_does_not_hold_the_next_episode_and_other_keys_are_left_alone(self):
        self.alerts.open("daemon-stale:demo", "stale_heartbeat", "a\n", self.now)
        self.alerts.open("herdr-unreachable:demo", "herdr_unreachable", "b\n", self.now)
        self.alerts.close("daemon-stale:demo", self.now)
        self.assertEqual(self.alerts.open("daemon-stale:demo", "daemon_down", "c\n", self.now), (True, None))
        self.assertEqual(len(self.files()[0]), 3)
        self.assertFalse(self.alerts.close("other:demo", self.now))

    def test_a_file_that_fails_its_schema_is_reported_by_path_and_left_alone(self):
        self.folder.mkdir()
        (self.folder / "bad.md").write_text("not a message\n", encoding="utf-8")
        self.assertEqual(self.alerts.open("daemon-stale:demo", "stale_heartbeat", "a\n", self.now), (True, None))
        self.assertEqual(self.alerts.damaged(), [str(self.folder / "bad.md")])
        self.assertEqual((self.folder / "bad.md").read_text(encoding="utf-8"), "not a message\n")

    def test_a_message_of_another_kind_with_the_key_is_not_an_alert(self):
        self.folder.mkdir()
        front = {"message_kind": "message", "from": "a@demo", "to": "b@demo", "sent": self.stamp(),
                 "key": "daemon-stale:demo", "state": "open"}
        inbox.write_new(inbox.Paths(self.folder, self.folder), self.now, "a", "t", front, "x\n")
        self.assertEqual(self.alerts.open("daemon-stale:demo", "stale_heartbeat", "a\n", self.now), (True, None))


class FakeCards:
    """A decision log that records what it is asked."""

    def __init__(self, error=None):
        self.error, self.calls, self.cards = error, [], set()

    def open_card(self, captain, key, question, reason=""):
        """Record the open; the card is new when no open one has the key."""
        self.calls.append(("open", captain, key, question, reason))
        new = key not in self.cards
        self.cards.add(key)
        return self.error, new

    def close_card(self, captain, key, reason):
        """Record the close; a card is closed when an open one has the key."""
        self.calls.append(("close", captain, key, reason))
        closed = key in self.cards
        self.cards.discard(key)
        return self.error, closed


class CardAlertTests(FolderCase):
    """The fallback to the first captain's decision log."""

    def test_the_card_is_opened_for_the_captain_and_new_only_when_the_log_says_so(self):
        cards = FakeCards()
        alerts = alerts_module.CardAlerts(cards, "captain")
        self.assertEqual(alerts.open("daemon-stale:demo", "stale_heartbeat", "text", self.now), (True, None))
        self.assertEqual(cards.calls[0][:4], ("open", "captain", "daemon-stale:demo", "text"))
        self.assertEqual(alerts.open("k", "c", "t", self.now), (True, None))
        self.assertEqual(alerts.open("k", "c", "t", self.now), (False, None))
        self.assertEqual(alerts.damaged(), [])

    def test_an_error_means_nothing_new_and_a_failed_close_closes_nothing(self):
        cards = FakeCards(error="no work_area")
        alerts = alerts_module.CardAlerts(cards, "captain")
        self.assertEqual(alerts.open("k", "c", "t", self.now), (False, "no work_area"))
        self.assertFalse(alerts.close("k", self.now))
        cards.error = None
        alerts.open("k", "c", "t", self.now)
        self.assertTrue(alerts.close("k", self.now))
        self.assertEqual(cards.calls[-1], ("close", "captain", "k", f"recovered {self.stamp()}"))


class DecisionCardsTests(unittest.TestCase):
    """The decision log tool as the watchdog uses it."""

    def setUp(self):
        self.argv = []

    def cards(self, status, out):
        """Return cards over a runner that answers `status` and `out`."""
        def run(argv, text, environ):
            del text
            self.argv.append((argv, environ))
            return status, out

        return escalation_ports.DecisionCards(Path("/x/decision_log.py"), {"DECISION_LOG_FILE": "no"}, "demo",
                                              {"captain": "/area"}, run)

    def test_opening_says_whether_the_card_is_new(self):
        self.assertEqual(self.cards(0, "created: true\nletter: A\n").open_card("captain", "k", "q"), (None, True))
        self.assertEqual(self.cards(0, "created: false\n").open_card("captain", "k", "q"), (None, False))
        self.assertEqual(self.argv[0][1], {"AGENT_WORK_ROOT": "/area"})

    def test_closing_says_whether_a_card_was_closed(self):
        self.assertEqual(self.cards(0, "closed: [A]\n").close_card("captain", "k", "r"), (None, True))
        self.assertEqual(self.cards(0, "closed: []\n").close_card("captain", "k", "r"), (None, False))

    def test_an_answer_that_is_not_a_mapping_and_a_refusal_are_told_apart(self):
        self.assertEqual(self.cards(0, "- a\n").open_card("captain", "k", "q"), (None, False))
        self.assertEqual(self.cards(0, "{{ no").close_card("captain", "k", "r"), (None, False))
        self.assertEqual(self.cards(1, "error: x\n").open_card("captain", "k", "q"), ("error: x", False))
        self.assertIn("no work_area", self.cards(0, "").close_card("nobody", "k", "r")[0])


POLICY = "tick_seconds: 60\ncaptains:\n  - name: captain\n"
KEY_STALE, KEY_HERDR = "daemon-stale:demo", "herdr-unreachable:demo"


class ToolCase(FolderCase):
    """One run of the tool over a scratch state file and operator inbox."""

    def setUp(self):
        super().setUp()
        self.policy = self.dir / "xdg" / "agent-fleet" / "fleets" / "demo" / "policy.yaml"
        self.policy.parent.mkdir(parents=True)
        self.set_policy(f"operator_inbox: {self.folder}\n{POLICY}")
        self.platform, self.notices = systemd(), []

    def set_policy(self, text):
        """Write the policy."""
        self.policy.write_text(text, encoding="utf-8")

    def beat(self, age=10, sleep=60, **more):
        """Write a monitor state whose last heartbeat is `age` seconds old."""
        at = self.now - timedelta(seconds=age)

        def change(body):
            body["heartbeat"] = {"at": at.isoformat(timespec="seconds"),
                                 "next_tick_due": (at + timedelta(seconds=sleep)).isoformat(timespec="seconds")}
            body["degraded"] = more.get("degraded", {})

        event_support_monitor_state.update(self.state, "fleet_monitor", change, self.stamp())

    def tool(self, *argv, **more):
        """Run the tool and return the run."""
        out, err = io.StringIO(), io.StringIO()
        settings = {"query": self.platform, "platform": "linux", "uid": 1000,
                    "notify": lambda title, body: self.notices.append((title, body))}
        process = cli.Process(self.env, self.dir, lambda: self.now, io.StringIO(), **{**settings, **more})
        status = cli.main(list(argv or ("--fleet", "demo")), out, err, process)
        return support.Run(status, out.getvalue(), err.getvalue())

    @staticmethod
    def outcome(result="sent", cause=None, detail=None):
        """Return what the notifier's send gives back."""
        return cli.notifier.Outcome(result, cause, detail, cli.notifier.Found("auto", True, True))

    def recording(self, sent):
        """Return a stand-in for the notifier's send that records its arguments in `sent` and succeeds."""
        return lambda *given: sent.append(given) or self.outcome()

    def events(self):
        """Return the event log's entries."""
        return yaml_subset.loads(self.log.read_text(encoding="utf-8"))["events"] if self.log.exists() else []


class HealthyTests(ToolCase):
    """A fleet that needs nothing."""

    def test_a_fresh_heartbeat_and_a_running_daemon_exit_zero_and_write_nothing(self):
        self.beat()
        run = self.tool()
        self.assertEqual(run.status, 0, run.out)
        report = run.doc["watchdog"]
        self.assertEqual((report["fleet"], report["heartbeat_age_seconds"], report["stale"], report["alerts"],
                          report["enabled"], report["running"]), ("demo", 10, False, [], True, True))
        self.assertEqual(self.files(), ([], []))

    def test_the_fleet_comes_from_the_environment_and_is_noted(self):
        self.beat()
        self.env["FLEET_MONITOR_FLEET"] = "demo"
        run = self.tool("--config", "")
        self.assertEqual((run.status, run.doc["notes"][0]["code"]), (0, "defaulted"))

    def test_a_bad_fleet_name_is_a_usage_error_and_a_bad_policy_exits_16(self):
        self.assertEqual(self.tool("--fleet", "Bad Name").status, 2)
        nameless = self.dir / "nameless.yaml"
        nameless.write_text(support.CONFIG.replace("fleet: demo\n", ""), encoding="utf-8")
        self.assertEqual(self.tool("--config", str(nameless)).status, 2)
        self.set_policy("tick_seconds: nope\ncaptains: []\n")
        self.assertEqual(self.tool().status, 16)
        self.set_policy("operator_inbox: relative\n")
        self.assertEqual(self.tool().status, 16)
        self.policy.unlink()
        self.assertEqual(self.tool().status, 16)


class StaleTests(ToolCase):
    """A stale episode: opened once, closed on recovery."""

    def test_an_old_heartbeat_opens_one_alert_with_one_notice_and_exits_one(self):
        self.beat(age=400)
        run = self.tool()
        self.assertEqual(run.status, 1, run.out)
        self.assertEqual(run.doc["watchdog"]["alerts"], [{"key": KEY_STALE, "class": "stale_heartbeat"}])
        self.assertEqual(len(self.files()[0]), 1)
        self.assertEqual(len(self.notices), 1)
        again = self.tool()
        self.assertEqual((again.status, len(self.files()[0]), len(self.notices)), (1, 1, 1))
        text = (self.folder / self.files()[0][0]).read_text(encoding="utf-8")
        self.assertIn("400 seconds old", text)
        self.assertIn("never restarts", text)

    def test_with_no_notify_seam_a_stale_fleet_sends_its_note_through_the_notifier(self):
        self.beat(age=400)
        sent = []
        with mock.patch.object(cli.notifier, "real_host", return_value="host"), \
                mock.patch.object(cli.notifier, "send", side_effect=self.recording(sent)):
            self.assertEqual(self.tool(notify=None).status, 1)
        self.assertEqual([item[1:3] for item in sent], [("auto", "demo: stale heartbeat")])
        self.assertEqual([(item["event"], item["subject"], item["data"]) for item in self.events()
                          if item["event"] == "notify"],
                         [("notify", "daemon-stale:demo", {"key": "daemon-stale:demo", "result": "sent"})])

    def test_a_failed_note_is_recorded_with_its_cause_and_detail_and_reported_as_a_problem(self):
        self.beat(age=400)
        failed = self.outcome("failed", "notifier_failing", "notify-send exited 1")
        with mock.patch.object(cli.notifier, "real_host", return_value="host"), \
                mock.patch.object(cli.notifier, "send", return_value=failed):
            run = self.tool(notify=None)
        problem = {"key": "daemon-stale:demo", "error": "notify-send exited 1"}
        self.assertEqual(run.doc["watchdog"]["problems"], [problem])
        found = [item for item in self.events() if item["event"] == "notify"]
        self.assertEqual((found[0]["data"], found[0]["detail"]),
                         ({"key": "daemon-stale:demo", "result": "failed", "cause": "notifier_failing"},
                          "notify-send exited 1"))

    def test_a_recovered_note_is_left_out_in_quiet_hours_and_an_alert_is_not(self):
        self.set_policy(f"operator_inbox: {self.folder}\n{POLICY}notify:\n  quiet_hours:\n"
                        "    start: '00:00'\n    end: '23:59'\n")
        self.beat(age=400)
        self.assertEqual(self.tool().status, 1)
        self.beat()
        self.assertEqual(self.tool().status, 0)
        self.assertEqual([title.split(": ")[1] for title, _ in self.notices], ["stale heartbeat"])

    def test_a_fresh_heartbeat_closes_the_episode_with_one_event_and_one_notice(self):
        self.beat(age=400)
        self.tool()
        self.tick(minutes=5)
        self.beat()
        run = self.tool()
        self.assertEqual((run.status, run.doc["watchdog"]["alerts"]), (0, []))
        item = inbox.read_item(self.folder / self.files()[0][0], True)
        self.assertEqual(item.front["state"], "closed")
        self.assertEqual([(e["event"], e["subject"], e["actor"], e["data"]) for e in self.events()],
                         [("recovered", "fleet-monitor", "fleet-monitor-watchdog@demo",
                           {"component": "fleet-monitor", "condition": "heartbeat"})])
        self.assertEqual(len(self.notices), 2)
        self.assertEqual(self.tool().status, 0)
        self.assertEqual((len(self.events()), len(self.notices)), (1, 2))

    def test_an_enabled_daemon_that_is_not_running_is_daemon_down_even_with_a_fresh_heartbeat(self):
        self.beat()
        self.platform = systemd(active="failed")
        run = self.tool()
        self.assertEqual(run.doc["watchdog"]["alerts"], [{"key": KEY_STALE, "class": "daemon_down"}])
        self.assertEqual(run.status, 1)

    def test_a_missing_state_file_is_stale_and_a_young_running_daemon_gets_the_grace(self):
        self.assertEqual(self.tool().status, 1)
        shutil.rmtree(self.folder)
        self.notices.clear()
        self.platform = systemd(etime="00:30")
        run = self.tool()
        self.assertEqual((run.status, run.doc["watchdog"]["startup_grace"]),
                         (0, {"age_seconds": 30, "grace_seconds": 120}))
        self.assertFalse(self.folder.exists())
        self.set_policy(f"operator_inbox: {self.folder}\nwatchdog_startup_grace_seconds: 20\n{POLICY}")
        self.assertEqual(self.tool().status, 1)

    def test_an_unreadable_state_file_is_stale(self):
        self.state.parent.mkdir(parents=True)
        self.state.write_text("not: a state file\n", encoding="utf-8")
        self.assertEqual(self.tool().status, 1)

    def test_a_heartbeat_only_platform_still_alerts_and_says_why(self):
        self.beat(age=400)
        run = self.tool(platform="win32")
        self.assertEqual(run.status, 1)
        self.assertIn("daemon-down check is skipped", run.doc["watchdog"]["notes"][0])

    def test_a_damaged_alert_file_is_reported(self):
        self.beat()
        self.folder.mkdir()
        (self.folder / "bad.md").write_text("junk\n", encoding="utf-8")
        run = self.tool()
        self.assertEqual((run.status, run.doc["watchdog"]["damaged_alerts"]), (0, [str(self.folder / "bad.md")]))


def down(seconds_ago, now):
    """Return the `degraded` map of a daemon that has had herdr unreachable for `seconds_ago` seconds."""
    since = (now - timedelta(seconds=seconds_ago)).isoformat(timespec="seconds")
    key = daemon_health.key("herdr_unreachable")
    return {"degraded": {key: {"component": "fleet-monitor", "condition": "herdr_unreachable", "since": since}}}


class HerdrTests(ToolCase):
    """The herdr-unreachable episode."""

    def test_an_outcome_window_of_unreachable_herdr_opens_its_own_alert(self):
        self.beat(**down(300, self.now))
        self.assertEqual(self.tool().status, 0)
        self.beat(**down(600, self.now))
        run = self.tool()
        self.assertEqual((run.status, run.doc["watchdog"]["alerts"]),
                         (1, [{"key": KEY_HERDR, "class": "herdr_unreachable"}]))
        self.assertIn("unreachable", self.notices[0][0])
        self.assertIn("600 seconds", (self.folder / self.files()[0][0]).read_text(encoding="utf-8"))

    def test_the_daemon_reaching_herdr_again_closes_it_with_a_notice_and_no_event(self):
        self.beat(**down(900, self.now))
        self.tool()
        self.beat()
        run = self.tool()
        self.assertEqual(run.status, 0)
        self.assertEqual(inbox.read_item(self.folder / self.files()[0][0], True).front["state"], "closed")
        self.assertEqual((len(self.notices), self.events()), (2, []))

    def test_the_herdr_recovered_note_is_left_out_in_quiet_hours_and_the_alert_note_is_not(self):
        self.set_policy(f"operator_inbox: {self.folder}\n{POLICY}notify:\n  quiet_hours:\n"
                        "    start: '00:00'\n    end: '23:59'\n")
        self.beat(**down(900, self.now))
        self.tool()
        self.beat()
        self.assertEqual(self.tool().status, 0)
        self.assertEqual(len(self.notices), 1)
        self.assertIn("unreachable", self.notices[0][0])

    def test_a_scheduler_that_cannot_answer_does_not_hide_it(self):
        self.beat(**down(900, self.now))
        run = self.tool(query=Platform({}))
        self.assertEqual([item["class"] for item in run.doc["watchdog"]["alerts"]], ["herdr_unreachable"])

    def test_both_episodes_can_be_open_at_once_and_keep_their_own_class(self):
        self.beat(age=400, **down(900, self.now))
        self.platform = systemd(active="failed")
        run = self.tool()
        classes = [item["class"] for item in run.doc["watchdog"]["alerts"]]
        self.assertEqual(classes, ["daemon_down", "herdr_unreachable"])
        self.assertEqual(len(self.files()[0]), 2)


class FallbackTests(ToolCase):
    """No operator inbox: the first captain's decision log."""

    def setUp(self):
        super().setUp()
        self.set_policy(POLICY)
        self.cards, self.values = FakeCards(), None

    def make(self, environ, fleet, values):
        """Return alerts over the fake decision log."""
        del environ, fleet
        self.values = values
        return alerts_module.CardAlerts(self.cards, values.captain)

    def test_a_stale_fleet_opens_a_card_for_the_first_captain_and_recovery_closes_it(self):
        self.beat(age=400)
        run = self.tool(alerts=self.make)
        self.assertEqual((run.status, self.cards.calls[0][:3]), (1, ("open", "captain", KEY_STALE)))
        self.assertEqual(self.values.operator_inbox, None)
        self.beat()
        self.assertEqual(self.tool(alerts=self.make).status, 0)
        self.assertEqual([call[0] for call in self.cards.calls if call[2] == KEY_STALE], ["open", "close"])
        self.assertEqual([title.split(": ")[1] for title, _ in self.notices], ["stale heartbeat", "daemon recovered"])

    def test_a_card_that_cannot_be_opened_is_a_problem_and_an_error_exit(self):
        self.beat(age=400)
        self.cards.error = "no work_area"
        run = self.tool(alerts=self.make)
        problems = [{"key": KEY_STALE, "error": "no work_area"}]
        self.assertEqual((run.status, run.doc["watchdog"]["problems"]), (1, problems))
        self.assertEqual(self.notices, [])

    def test_make_alerts_chooses_the_inbox_or_the_card_and_needs_a_captain_for_the_card(self):
        values = policy_module.Values(60, 120, 600, self.folder, "captain", {})
        self.assertIsInstance(cli.make_alerts(self.env, "demo", values), alerts_module.InboxAlerts)
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        for skill in ("agent-fleet", "decision-log"):
            (root / "skills" / skill / "scripts").mkdir(parents=True)
            (root / "skills" / skill / "SKILL.md").write_text("---\nname: x\n---\n", encoding="utf-8")
        tool = str(root / "skills" / "agent-fleet" / "scripts" / "fleet_monitor_watchdog.py")
        self.set_policy("captains:\n  - name: captain\n    work_area: /area\n")
        alerts = cli.make_alerts(self.env, "demo", policy_module.Values(60, 120, 600, None, "captain", {}), tool)
        self.assertIsInstance(alerts, alerts_module.CardAlerts)
        self.assertEqual(alerts.cards.script, root / "skills" / "decision-log" / "scripts" / "decision_log.py")
        self.assertEqual(alerts.cards.work_areas, {"captain": "/area"})
        with self.assertRaises(FleetError):
            cli.make_alerts(self.env, "demo", policy_module.Values(60, 120, 600, None, None, {}), tool)

    def test_the_default_notice_shows_a_desktop_note_in_the_policys_mode_and_urgency(self):
        values = policy_module.Values(60, 120, 600, None, None, {}, policy_module.Notice("on", "critical"))
        sent = []
        with mock.patch.object(cli.notifier, "real_host", return_value="host") as made, \
                mock.patch.object(cli.notifier, "send", side_effect=self.recording(sent)):
            self.assertEqual(cli.desktop_notice(self.env, values)("title", "body"), ("sent", None, None))
        made.assert_called_once_with(self.env)
        self.assertEqual(sent, [("host", "on", "title", "body", "critical")])


class PolicyTests(ToolCase):
    """The values the watchdog reads."""

    def read(self, text):
        """Return the values of a policy text."""
        self.set_policy(text)
        return policy_module.read(self.env, "demo")

    def test_the_defaults_are_two_ticks_ten_minutes_and_the_first_captain(self):
        values = self.read("captains:\n  - name: b\n  - name: a\n")
        self.assertEqual((values.tick_seconds, values.grace_seconds, values.window_seconds, values.operator_inbox,
                          values.captain), (policy_module.Policy().tick_seconds,
                                            2 * policy_module.Policy().tick_seconds, 600, None, "b"))
        self.assertIsNone(self.read("{}\n").captain)

    def test_the_keys_are_read_and_the_top_level_inbox_wins_over_the_quartermasters(self):
        values = self.read("tick_seconds: 30\nwatchdog_startup_grace_seconds: 0\n"
                           "no_idle:\n  outcome_window_minutes: 2\n"
                           "quartermaster:\n  operator_inbox: /q\noperator_inbox: /top\n")
        self.assertEqual((values.tick_seconds, values.grace_seconds, values.window_seconds, values.operator_inbox),
                         (30, 0, 120, Path("/top")))
        self.assertEqual(self.read("quartermaster:\n  operator_inbox: /q\n").operator_inbox, Path("/q"))

    def test_the_notify_keys_are_read_with_their_defaults(self):
        values = self.read("{}\n")
        self.assertEqual(values.notice, policy_module.Notice("auto", None, None))
        values = self.read("notify:\n  desktop: 'off'\n  urgency: low\n  quiet_hours: {start: '22:00', end: '07:00'}\n")
        self.assertEqual(values.notice, policy_module.Notice("off", "low", ("22:00", "07:00")))

    def test_a_value_out_of_range_or_of_the_wrong_type_is_config_invalid(self):
        for text in ("notify: 5\n", "notify:\n  desktop: sometimes\n", "notify:\n  urgency: loud\n",
                     "notify:\n  quiet_hours: {start: '22:00'}\n", "tick_seconds: 0\n",
                     "watchdog_startup_grace_seconds: -1\n",
                     "no_idle:\n  outcome_window_minutes: 0\n", "tick_seconds: true\n",
                     "operator_inbox: 5\n", "quartermaster:\n  operator_inbox: rel\n"):
            with self.subTest(text=text), self.assertRaises(FleetError):
                self.read(text)
