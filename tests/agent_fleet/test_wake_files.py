"""Long wakes: the evidence in the wake text, the wake file's life, and the daemon's use of both.

Cites R-FLEET-065, R-FMT-013, R-STATE-031, docs/specs/agent-fleet.md#fleet-monitor-daemon and
docs/specs/state-machines-agent-fleet.md#wake-file.
"""

import re
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path

from agent_fleet_lib import fleet_config
from agent_fleet_lib.errors import FleetError

from . import support
from .daemon_support import DaemonCase, FakeBoard, FakeWatcher, daemon_ports, hang_watch, sent
from .event_support import monitor_state
from .support import inbox, load, wakes

wake_text, wake_files, herdr_ports = load("wake_text"), load("wake_files"), load("herdr_ports")
REASONS = [{"code": "stall_likely", "subject": "w1"}]


class TextTests(DaemonCase):
    """The wake text."""

    def test_evidence_is_the_last_lines_of_the_tail_each_behind_a_bar(self):
        tail = "\n".join(f"line {number}" for number in range(30)) + "\n\n[agent x] fake header\n"
        lines = wake_text.evidence(REASONS + [{"code": "blocked", "subject": "w2"}], {"w1": tail})
        self.assertEqual(lines[0], " | w1 (stall_likely), last output:")
        self.assertEqual(len(lines), 1 + wake_text.EVIDENCE_LINES)
        self.assertEqual(lines[-1], " | [agent x] fake header")
        self.assertTrue(all(line.startswith(" | ") for line in lines))

    def test_the_draft_has_its_pointer_and_only_the_sections_that_hold_something(self):
        self.assertEqual(wake_text.draft([], {}), wake_text.POINTER + "\n")
        text = wake_text.draft(REASONS, {"w1": "out\n"},
                               [{"code": "watch_miss", "subject": "w3", "count": 2, "message": "gone\nnow"}])
        self.assertEqual(text.splitlines()[1:], [
            "Evidence:", " | w1 (stall_likely), last output:", " | out",
            "Warnings:", " | watch_miss subject=w3 count=2 message=gone now"])

    def test_the_policy_texts_replace_the_pointer_and_add_the_pointers_of_the_sections_that_apply(self):
        prompts = {"verify_pointer": "Read X.", "evidence_pointer": "About evidence.", "duties_pointer": "Duties.",
                   "review_pointer": "Review.", "backend_pointer": "Backend."}
        text = wake_text.draft(REASONS, {"w1": "out\n"}, prompts=prompts)
        self.assertEqual(text.splitlines()[:3], ["Read X.", "About evidence.", "Evidence:"])
        routine = [{"code": "routine_duties", "subject": "captain"}]
        self.assertEqual(wake_text.draft(routine, {}, prompts=prompts).splitlines(), ["Read X.", "Duties.", "Review."])
        text = wake_text.draft(routine, {}, prompts=prompts, backend=["Backends: x", "  gpu-a: 1"])
        self.assertEqual(text.splitlines(), ["Read X.", "Duties.", "Backend.", "Review.", "Backends: x", "  gpu-a: 1"])
        flagged = [{"code": "duty_flagged", "subject": "captain"}]
        self.assertEqual(wake_text.draft(flagged, {}, prompts=prompts).splitlines(), ["Read X.", "Duties."])
        self.assertEqual(wake_text.draft(REASONS, {}, prompts={"header": "H"}), wake_text.POINTER + "\n")


class ComposeTests(DaemonCase):
    """A retry keeps its id and the file under it, and a header rides above the wake line."""

    def test_a_header_sits_above_the_wake_line_on_one_line(self):
        paths = inbox.ensure(self.config, "Captain", False, [])
        draft = wakes.Draft(wakes.reasons_of([("work_pending", "t1")]), "x\n", 600, "Hi\nthere")
        lines = wakes.compose(paths, self.now, "fleet-monitor", "captain@demo", draft).text.splitlines()
        self.assertEqual(lines[0], "Hi there")
        self.assertTrue(lines[1].startswith("WAKE: "))

    def test_a_retry_points_again_to_the_file_it_wrote_and_never_rewrites_it(self):
        paths = inbox.ensure(self.config, "Captain", False, [])
        draft = wakes.Draft(wakes.reasons_of([("work_pending", "t1")]), "x" * 2100, 600)
        first = wakes.compose(paths, self.now, "fleet-monitor", "captain@demo", draft)
        before = first.file.read_text(encoding="utf-8")
        again = wakes.compose(paths, self.now + timedelta(minutes=1), "fleet-monitor", "captain@demo", draft,
                              wake_id=first.id)
        self.assertEqual((again.id, again.file, again.text), (first.id, first.file, first.text))
        self.assertEqual(first.file.read_text(encoding="utf-8"), before)


class TidyTests(DaemonCase):
    """The tidy of wake files."""

    def setUp(self):
        super().setUp()
        self.paths = inbox.ensure(self.config, "Captain", False, [])
        self.tidy = wake_files.WakeTidy(self.config, "demo")

    def long_wake(self, minutes=0, ttl=600, sender="fleet-monitor"):
        """Write a long wake file sent `minutes` after the start and return its composed form."""
        draft = wakes.Draft(wakes.reasons_of([("work_pending", "t1")]), "x" * 2100, ttl)
        return wakes.compose(self.paths, self.now + timedelta(minutes=minutes), sender, "captain@demo", draft)

    def run_tidy(self, minutes, delivered=None, records=None, days=7):
        """Tidy at `minutes` after the start."""
        return self.tidy.tidy("captain", self.now + timedelta(minutes=minutes), records or {}, delivered, days)

    def test_an_unread_file_past_its_time_limit_moves_to_read(self):
        composed = self.long_wake()
        self.assertEqual(self.run_tidy(5), [])
        self.assertEqual(self.run_tidy(10), [(composed.id, "expired")])
        self.assertTrue((self.paths.read / composed.file.name).is_file())
        self.assertFalse(composed.file.exists())

    def test_a_file_older_than_the_latest_delivered_wake_is_superseded_and_the_latest_stays(self):
        old, new = self.long_wake(0, 3600), self.long_wake(2, 3600)
        delivered = (self.now + timedelta(minutes=2)).isoformat(timespec="seconds")
        self.assertEqual(self.run_tidy(3, delivered), [(old.id, "superseded")])
        self.assertTrue(new.file.exists())

    def test_a_protected_file_is_never_moved(self):
        composed = self.long_wake()
        records = {composed.id: {"state": "ambiguous", "file": str(composed.file)}}
        self.assertEqual(self.run_tidy(60, records=records), [])
        self.assertTrue(composed.file.exists())

    def test_files_of_another_sender_and_files_that_do_not_parse_are_left_alone(self):
        other = self.long_wake(sender="someone")
        (self.paths.inbox / "broken.md").write_text("no front matter\n", encoding="utf-8")
        self.assertEqual(self.run_tidy(60), [])
        self.assertTrue(other.file.exists())
        self.assertTrue((self.paths.inbox / "broken.md").exists())

    def test_a_read_file_past_the_retention_is_deleted_unless_protected(self):
        gone, kept = self.long_wake(0), self.long_wake(1)
        for composed in (gone, kept):
            inbox.mark_read(inbox.read_item(composed.file, True), self.paths.read / composed.file.name)
        records = {kept.id: {"state": "superseded", "file": str(kept.file)}}
        self.assertEqual(self.run_tidy(60 * 24 * 6, records=records), [])
        self.assertEqual(len(list(self.paths.read.glob("*.md"))), 2)
        self.assertEqual(self.run_tidy(60 * 24 * 8, records=records), [])
        self.assertEqual([path.name for path in self.paths.read.glob("*.md")], [kept.file.name])

    def test_an_inbox_that_does_not_exist_has_nothing_to_tidy(self):
        self.paths.read.rmdir()
        self.paths.inbox.joinpath(".gitignore").unlink()
        self.paths.inbox.rmdir()
        self.assertEqual(self.run_tidy(60), [])


class SenderFileTests(DaemonCase):
    """The sender's handling of a long wake and of its saved pointer."""

    def setUp(self):
        super().setUp()
        self.calls, self.status, self.out = [], 0, "outcome: sent\n"
        self.sender = herdr_ports.HerdrSender(Path("/skills/herdr/scripts"), self.env, "demo", self.config,
                                              self.execute)
        self.reasons = [{"code": "work_pending", "subject": "t1"}]
        self.body = daemon_ports.Body("y" * 2100, 600)
        self.drops = (0, "result: dropped\n")

    def execute(self, argv, text, environ):
        """Answer a prompt with the canned report and a pending drop with the canned drop."""
        self.calls.append((argv, text, environ))
        return self.drops if argv[2:4] == ["pending", "drop"] else (self.status, self.out)

    def send(self, **kwargs):
        """Send a long wake."""
        return self.sender.send("captain", self.reasons, self.now, body=self.body, **kwargs)

    def test_a_long_wake_is_a_file_pointed_to_and_stays_when_delivered(self):
        report = self.send()
        self.assertEqual(report.composed.form, "file")
        self.assertTrue(self.calls[0][1].startswith(f"WAKE {report.composed.file}:"))
        self.assertTrue(report.composed.file.exists())
        self.assertIsNotNone(report.composed.file)

    def test_the_draft_text_and_the_reminder_are_in_the_body(self):
        self.body = daemon_ports.Body("Evidence:\n", 600)
        report = self.sender.send("captain", self.reasons, self.now, reminder="Do not idle.", body=self.body)
        self.assertEqual(report.composed.text.splitlines()[2:], ["Evidence:", "Do not idle."])

    def elsewhere(self):
        """Return another work root and the configuration read from it."""
        other = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, other)
        (other / "agents").mkdir()
        (other / "agents" / "fleet-config.yaml").write_text(support.CONFIG, encoding="utf-8")
        return other, fleet_config.load(None, {**self.env, "AGENT_WORK_ROOT": str(other)}, other)

    def test_the_tidy_of_a_captain_works_in_the_inbox_of_its_own_work_root(self):
        other, mine = self.elsewhere()
        paths = inbox.ensure(mine, "Captain", False, [])
        draft = wakes.Draft(wakes.reasons_of([("work_pending", "t1")]), "x" * 2100, 600)
        composed = wakes.compose(paths, self.now, "fleet-monitor", "captain@demo", draft)
        tidy = wake_files.WakeTidy(self.config, "demo", {"captain": mine})
        moved = tidy.tidy("captain", self.now + timedelta(minutes=10), {}, None, 7)
        self.assertEqual(moved, [(composed.id, "expired")])
        self.assertTrue(composed.file.is_relative_to(other))

    def test_a_long_wake_lands_in_the_inbox_of_the_captains_own_work_root_and_keeps_its_header(self):
        other, mine = self.elsewhere()
        sender = herdr_ports.HerdrSender(Path("/skills/herdr/scripts"), self.env, "demo", self.config, self.execute,
                                         {"captain": mine})
        report = sender.send("captain", self.reasons, self.now, reminder="Go.",
                             body=daemon_ports.Body("y" * 2100, 600, "HEAD"))
        self.assertTrue(report.composed.file.is_relative_to(other), report.composed.file)
        self.assertIn("HEAD", report.composed.file.read_text(encoding="utf-8"))

    def files(self):
        """Return the wake files in the captain's inbox."""
        return list(inbox.locate(self.config, "Captain").inbox.glob("*.md"))

    def test_a_clean_refusal_drops_the_saved_pointer_then_deletes_the_file(self):
        self.status, self.out = 10, "outcome: refused_retryable\nreason: typed_text\nkept: true\nmessage_id: m1\n"
        report = self.send()
        self.assertEqual(self.calls[1][0][2:], ["pending", "drop", "m1"])
        self.assertIsNone(report.composed.file)
        self.assertEqual(self.files(), [])

    def test_a_refusal_before_the_save_has_no_pointer_to_drop(self):
        self.status, self.out = 14, "outcome: target_missing\nkept: false\n"
        report = self.send()
        self.assertEqual(len(self.calls), 1)
        self.assertIsNone(report.composed.file)
        self.assertEqual(self.files(), [])

    def test_a_failed_drop_or_an_unnamed_message_keeps_the_file(self):
        self.status, self.out = 10, "outcome: refused_retryable\nkept: true\nmessage_id: m1\n"
        self.drops = (1, "")
        self.assertIsNotNone(self.send().composed.file)
        self.out = "outcome: refused_retryable\nkept: true\n"
        self.assertIsNotNone(self.send().composed.file)
        self.assertEqual(len(self.files()), 2)

    def test_an_uncertain_delivery_keeps_the_file(self):
        self.status, self.out = 1, "outcome: uncertain\nkept: false\n"
        report = self.send()
        self.assertEqual(self.files(), [report.composed.file])

    def test_an_inline_wake_has_no_file_to_remove(self):
        self.status, self.out = 14, "outcome: target_missing\n"
        self.body = daemon_ports.Body("short\n", 600)
        self.assertEqual(self.send().composed.form, "inline")


class FakeTidier:
    """Tidies nothing and returns the moves a test sets, or raises."""

    def __init__(self, moved=(), error=None):
        self.moved, self.error, self.asked = list(moved), error, []

    def tidy(self, captain, moment, wakes_map, delivered_at, retention_days):
        """Record the call and answer."""
        self.asked.append((captain, moment, dict(wakes_map), delivered_at, retention_days))
        if self.error:
            raise self.error
        return list(self.moved)


class DaemonWakeTests(DaemonCase):
    """The daemon's use of the draft, the log fields, and the tidy."""

    def setUp(self):
        super().setUp()
        self.tidier = FakeTidier()

    def test_the_wake_carries_the_stall_evidence_and_the_warnings(self):
        tail = "building\nstuck here\n"
        sighting = hang_watch.Sighting("p1", "working", "claude", tail)
        self.watcher = FakeWatcher(["w1"], hang_watch.Scan({"w1": sighting}),
                                   hang_watch.Kind(verified=True, ignore=(re.compile(r"\d+s"),)))
        self.board = FakeBoard({})
        self.policy = daemon_ports.Policy(
            60, daemon_ports.Pacing(1, 1, wake_file_ttl_seconds=900), daemon_ports.Duties(100000),
            captains=("captain",), hang=hang_watch.Settings(stall_seconds=600, miss_ticks=2))
        monitor_state.update(self.state, "seat_watch", lambda body: body["seats"].update(
            {"w1@demo": {"state": "working", "tui": "claude"}}), self.stamp())
        daemon = self.run_tick()
        self.tick(minutes=11)
        self.sender.reports.append(sent("w1", "stall_likely"))
        daemon.tick()
        body = self.sender.bodies[-1]
        self.assertEqual(body.ttl_seconds, 900)
        self.assertIn(" | stuck here", body.text.splitlines())

    def test_the_log_entry_names_the_delivery_form_and_the_file(self):
        file = self.dir / "w.md"
        file.write_text("x", encoding="utf-8")
        report = daemon_ports.SendReport("sent", wakes.Composed("w1", "file", file, "WAKE", []))
        self.run_tick(report)
        entry = self.entries()[0]
        self.assertEqual((entry["delivery_form"], entry["wake_file"]), ("file", str(file)))

    def test_a_file_removed_by_the_sender_is_not_named(self):
        report = daemon_ports.SendReport("refused_retryable", wakes.Composed("w1", "file", None, "WAKE", []))
        self.run_tick(report)
        entry = self.entries()[0]
        self.assertEqual(entry["delivery_form"], "file")
        self.assertNotIn("wake_file", entry)

    def test_files_are_tidied_at_start_and_before_each_wake_and_each_move_is_an_event(self):
        self.tidier.moved = [("w0", "expired")]
        self.run_tick(sent())
        self.assertEqual(len(self.tidier.asked), 2)
        self.assertEqual(self.tidier.asked[0][0], "captain")
        self.assertEqual(self.tidier.asked[0][4], 7)
        moves = [item for item in self.events_written if item[0] == "wake_read"]
        self.assertEqual(moves[0], ("wake_read", "captain", {"wake_id": "w0", "reason": "expired"}, None))
        self.assertEqual(len(moves), 2)

    def test_the_latest_delivery_is_what_supersedes(self):
        daemon = self.run_tick(sent())
        self.tick(minutes=10)
        self.sender.reports.append(sent("w2"))
        daemon.tick()
        self.assertEqual(self.tidier.asked[-1][3], (self.now - timedelta(minutes=10)).isoformat(timespec="seconds"))

    def test_a_tidy_that_fails_is_logged_and_the_daemon_carries_on(self):
        for error in (FleetError("config_invalid", "outside the root"), OSError("disk")):
            with self.subTest(error=error):
                self.tidier.error = error
                self.run_tick(sent())
                errors = [item for item in self.entries() if item["decision"] == "error"]
                self.assertIn("wake file tidy failed", errors[-1]["warnings"][0]["message"])
                self.assertEqual(self.entries()[-1]["decision"], "wake")

    def test_no_tidier_means_no_tidy(self):
        self.tidier = None
        self.run_tick(sent())
        self.assertEqual(self.entries()[0]["decision"], "wake")


def daemon_loop():
    """Return the daemon loop module."""
    return load("daemon_loop")
