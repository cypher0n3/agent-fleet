"""Tests of `agent_mail.py` through its command line, and of the `deliver` API.

Cites R-MAIL-001 to R-MAIL-010, R-FLEET-089, R-FLEET-151 to R-FLEET-156, BR-02, OQ-11, OQ-17e, R-STATE-031.
"""

import io
import os
import runpy
import sys
import unittest
from pathlib import Path
from unittest import mock

from agent_fleet_lib import yaml_subset
from agent_fleet_lib.errors import FleetError

from .support import SCRIPTS_TOOL, FleetCase, inbox, load, mail, mail_cli

state_paths = load("state_paths")


class SendTests(FleetCase):
    """Sending."""

    def test_send_writes_one_message_and_prints_its_id_and_path(self):
        run = self.send("worker1", "Please review.", ("--subject", "Review needed"))
        result = run.doc["result"]
        self.assertEqual(result["outcome"], "created")
        self.assertEqual(result["id"], "20261227T100000-0500-captain-review-needed")
        path = Path(result["path"])
        self.assertEqual(path.parent, self.home())
        front, body = inbox.split(path.read_text(encoding="utf-8"), path)
        self.assertEqual((front["message_kind"], front["from"], front["to"], front["subject"], body),
                         ("message", "captain@demo", "worker1@demo", "Review needed", "Please review."))
        self.assertEqual([item["code"] for item in run.notes], ["normalized"] * 0 + ["created"] * 4)

    def test_no_subject_gives_the_slug_message_and_no_subject_field(self):
        result = self.send().doc["result"]
        self.assertTrue(result["id"].endswith("-captain-message"))
        front = Path(result["path"]).read_text(encoding="utf-8").split("\n---\n")[0].removeprefix("---\n")
        self.assertNotIn("subject", yaml_subset.loads(front))

    def test_the_recipient_matches_in_any_case_with_a_note_and_to_is_a_synonym_for_the_agent(self):
        run = self.ok("send", "--to", "WORKER1", "--body", "hi", "--from", "captain")
        self.assertIn({"code": "normalized", "step": "case_fold", "switch": "agent", "from": "WORKER1",
                       "to": "worker1"}, run.notes)

    def test_to_and_the_agent_must_agree_and_one_is_needed(self):
        self.assertEqual(self.call("send", "worker1", "--to", "worker2", "--text", "x").status, 2)
        self.assertEqual(self.call("send", "--text", "x", "--from", "captain").status, 2)
        self.assertEqual(self.call("send", "worker1", "--to", "WORKER1", "--text", "x", "--from", "captain").status, 0)

    def test_text_xor_file_and_empty_text_are_usage_errors(self):
        self.assertEqual(self.call("send", "worker1", "--from", "captain").status, 2)
        self.assertEqual(self.call("send", "worker1", "--text", "a", "--file", "b").status, 2)
        self.assertEqual(self.call("send", "worker1", "--text", "  ", "--from", "captain").status, 2)

    def test_file_text_is_copied_as_is_and_typed_breaks_are_read(self):
        source = self.dir / "body.txt"
        source.write_text("a\\nb\n", encoding="utf-8")
        copied = self.ok("send", "worker1", "--file", str(source), "--from", "captain").doc["result"]["path"]
        self.assertEqual(inbox.split(Path(copied).read_text(encoding="utf-8"), Path(copied))[1], "a\\nb\n")
        self.tick(seconds=1)
        run = self.send("worker1", "a\\nb\\\\nc")
        self.assertTrue(any(item["switch"] == "text" for item in run.notes if item["code"] == "normalized"))
        path = Path(run.doc["result"]["path"])
        self.assertEqual(inbox.split(path.read_text(encoding="utf-8"), path)[1], "a\nb\\\\nc")

    def test_a_missing_file_is_an_error(self):
        run = self.call("send", "worker1", "--file", str(self.dir / "none"), "--from", "captain")
        self.assertEqual((run.status, run.error["code"]), (10, "file_missing"))

    def test_unknown_agents_and_lanes_are_refused_and_nothing_is_created(self):
        run = self.call("send", "nobody", "--text", "x", "--from", "captain")
        self.assertEqual((run.status, run.error["code"]), (1, "agent_not_found"))
        run = self.call("send", "crew", "--text", "x", "--from", "captain")
        self.assertEqual((run.status, run.error["code"], run.error["candidates"]),
                         (1, "lane_not_address", ["worker2", "worker3"]))
        self.assertFalse((self.dir / "agents" / "nobody").exists())

    def test_the_sender_defaults_from_the_agent_folder_then_the_pane(self):
        home = self.dir / "agents" / "worker1"
        home.mkdir()
        run = self.ok("send", "worker2", "--text", "x", cwd=home)
        self.assertIn({"code": "defaulted", "switch": "from", "from": None, "to": "worker1"}, run.notes)
        self.assertEqual(inbox.items(inbox.locate(self.config, "worker2"))[0].front["from"], "worker1@demo")
        env = {**self.env, "HERDR_PANE_ID": "w1:p2"}
        self.tick(seconds=1)
        run = self.ok("send", "worker2", "--text", "x", env=env, pane_name=lambda pane: "WORKER3")
        self.assertIn({"code": "defaulted", "switch": "from", "from": None, "to": "worker3"}, run.notes)

    def test_an_unknown_sender_is_a_usage_error(self):
        env = {**self.env, "HERDR_PANE_ID": "w1:p2"}
        for pane_name in (lambda pane: None, lambda pane: "stranger"):
            run = self.call("send", "worker2", "--text", "x", env=env, pane_name=pane_name)
            self.assertEqual((run.status, run.error["code"]), (2, "usage"), run.out)
        self.assertEqual(self.call("send", "worker2", "--text", "x").status, 2)

    def test_the_sender_fleet_comes_from_from_or_the_configuration(self):
        self.ok("send", "worker2", "--text", "x", "--from", "captain@demo")
        self.assertEqual(self.call("send", "worker2", "--text", "x", "--from", "captain@Bad Fleet").status, 10)

    def test_no_fleet_anywhere_is_a_usage_error(self):
        (self.dir / "agents" / "fleet-config.yaml").write_text(self.config_text.replace("fleet: demo\n", ""),
                                                               encoding="utf-8")
        self.assertEqual(self.call("send", "worker1", "--text", "x", "--from", "captain").status, 2)
        self.assertEqual(self.call("send", "worker1@demo", "--text", "x", "--from", "captain").status, 2)
        self.ok("send", "worker1@demo", "--text", "x", "--from", "captain@demo")

    def test_reserved_senders_are_refused_and_the_daemon_is_the_one_exception(self):
        for name in ("operator", "Operator-1"):
            run = self.call("send", "worker1", "--text", "x", "--from", name)
            self.assertEqual((run.status, run.error["code"]), (10, "reserved_name"), name)
        env = {**self.env, "HERDR_PANE_ID": "w1:p2"}
        self.assertEqual(self.call("send", "worker1", "--text", "x", "--from", "fleet-monitor", env=env).status, 10)
        self.assertEqual(self.call("send", "worker1", "--text", "x", "--from", "fleet-monitor",
                                   env={**self.env, "HERDR_ENV": "1"}).status, 10)
        self.ok("send", "worker1", "--text", "x", "--from", "fleet-monitor")
        self.assertEqual(inbox.items(inbox.locate(self.config, "worker1"))[0].front["from"], "fleet-monitor@demo")

    def test_a_recipient_in_another_fleet_is_refused(self):
        run = self.call("send", "worker1@other", "--text", "x", "--from", "captain")
        self.assertEqual((run.status, run.error["code"]), (1, "agent_not_found"))

    def test_dry_run_reports_and_writes_nothing(self):
        run = self.ok("send", "worker1", "--text", "x", "--from", "captain", "--dry-run")
        self.assertEqual(run.doc["result"]["outcome"], "unchanged")
        self.assertEqual({item["code"] for item in run.notes}, {"would_create", "normalized"})
        self.assertFalse((self.dir / "agents" / "worker1").exists())

    def test_an_unknown_switch_is_refused_on_a_changing_command(self):
        run = self.call("send", "worker1", "--text", "x", "--dry-runn")
        self.assertEqual(run.status, 2)

    def test_a_batch_of_sends_is_one_document(self):
        document = ("- send:\n    agent: worker1\n    text: one\n    from: captain\n"
                    "- send:\n    agent: worker2\n    text: two\n    from: captain\n")
        run = self.ok("--input", "-", stdin=io.StringIO(document))
        self.assertEqual([entry["status"] for entry in run.doc["operations"]], ["done", "done"])
        self.assertEqual(len(inbox.items(inbox.locate(self.config, "worker2"))), 1)
        failed = self.call("--input", "-", stdin=io.StringIO(document.replace("worker2", "nobody")))
        self.assertEqual(failed.status, 1)
        self.assertEqual([entry["status"] for entry in failed.doc["operations"]], ["done", "failed"])


class DeliverTests(FleetCase):
    """The API `herdr_send.py` calls for a long message (R-MAIL-007)."""

    def test_deliver_returns_the_path_and_a_dry_run_the_would_be_path(self):
        would = mail.deliver(self.config, "worker1@demo", "captain@demo", "long text", dry_run=True,
                             clock=lambda: self.now)
        self.assertFalse(would.exists())
        path = mail.deliver(self.config, "worker1@demo", "captain@demo", "long text", clock=lambda: self.now)
        self.assertEqual(path, would)
        self.assertEqual(inbox.read_item(path, True).body, "long text")

    def test_deliver_refuses_before_writing(self):
        for recipient, sender, text in (("nobody@demo", "captain@demo", "x"), ("worker1@demo", "nobody@demo", "x"),
                                        ("worker1@demo", "captain@demo", " ")):
            with self.assertRaises(FleetError):
                mail.deliver(self.config, recipient, sender, text)
        self.assertFalse((self.dir / "agents" / "worker1" / "_inbox").exists())

    def test_a_recipient_without_a_fleet_is_refused(self):
        with self.assertRaises(FleetError) as caught:
            mail.deliver(self.config, "worker1", "captain@demo", "x")
        self.assertEqual(caught.exception.code, "identity_invalid")

    def test_deliver_takes_the_sender_in_any_case(self):
        path = mail.deliver(self.config, "worker1@demo", "CAPTAIN@demo", "x")
        self.assertEqual(inbox.read_item(path, True).front["from"], "captain@demo")

    def test_the_shim_and_the_tool_run(self):
        shim = runpy.run_path(str(SCRIPTS_TOOL / "mail.py"))
        self.assertIs(shim["deliver"], mail.deliver)
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["agent_mail.py", "--help"]), mock.patch.object(sys, "stdout", out):
            with self.assertRaises(SystemExit) as caught:
                runpy.run_path(str(SCRIPTS_TOOL / "agent_mail.py"), run_name="__main__")
        self.assertEqual(caught.exception.code, 0)
        self.assertIn("commands", out.getvalue())
        self.assertIn("main", runpy.run_path(str(SCRIPTS_TOOL / "agent_mail.py")))


class Mailbox(FleetCase):
    """A fleet case that can fill an inbox."""

    def fill(self, count=3, to="worker1"):
        """Send `count` messages a second apart and return their ids."""
        ids = []
        for number in range(count):
            self.tick(seconds=1)
            ids.append(self.send(to, f"body {number}", ("--subject", f"s{number}")).doc["result"]["id"])
        return ids


class ReadTests(Mailbox):
    """Listing and reading."""

    def test_list_shows_the_unread_items_oldest_first_with_a_summary(self):
        ids = self.fill()
        run = self.ok("list", "worker1")
        self.assertEqual([item["id"] for item in run.doc["items"]], ids)
        self.assertEqual(run.doc["items"][0]["state"], "unread")
        self.assertEqual(run.doc["summary"], {"text": "3 unread", "counts": {"unread": 3}})
        self.assertNotIn("kind", run.doc["items"][0])

    def test_list_defaults_to_the_current_agent_and_caps_at_twenty_until_all(self):
        self.fill(21)
        home = self.dir / "agents" / "worker1"
        run = self.ok("list", cwd=home)
        self.assertIn({"code": "defaulted", "switch": "agent", "from": None, "to": "worker1"}, run.notes)
        self.assertEqual((len(run.doc["items"]), run.doc["left_out"]), (20, 1))
        self.assertEqual(run.doc["remedies"][0]["command"][-1], "--all")
        everything = self.ok("list", "worker1", "--full")
        self.assertEqual(len(everything.doc["items"]), 21)
        self.assertNotIn("left_out", everything.doc)

    def test_list_without_an_agent_outside_an_agent_folder_is_an_error(self):
        run = self.call("list")
        self.assertEqual((run.status, run.error["code"]), (10, "caller_unknown"))

    def test_read_prints_then_moves_and_keep_leaves_it(self):
        ids = self.fill()
        first, second = ids[0], ids[1]
        kept = self.ok("read", first, "--agent", "worker1", "--keep").doc["result"]
        self.assertEqual((kept["state"], kept["text"]), ("unread", "body 0"))
        self.assertTrue(Path(kept["path"]).exists())
        run = self.ok("read", second, "--agent", "worker1")
        result = run.doc["result"]
        self.assertEqual((result["state"], result["text"]), ("read", "body 1"))
        self.assertEqual(Path(result["path"]).parent.name, "read")
        self.assertTrue(Path(result["path"]).exists())
        again = self.ok("read", second, "--agent", "worker1").doc["result"]
        self.assertEqual((again["state"], again["path"]), ("read", result["path"]))
        self.assertEqual([item.id for item in inbox.items(inbox.locate(self.config, "worker1"))], [first, *ids[2:]])

    def test_a_prefix_and_a_md_name_and_case_find_the_message(self):
        ids = self.fill(2)
        run = self.ok("read", ids[0].upper() + ".md", "--agent", "worker1", "--keep")
        self.assertEqual(run.doc["result"]["id"], ids[0])
        self.assertIn("separator_fold", [item.get("step") for item in run.notes])
        self.assertEqual(self.ok("read", ids[1][:30].upper(), "--agent", "worker1", "--keep").doc["result"]["id"],
                         ids[1])

    def test_an_ambiguous_prefix_and_a_missing_id_are_errors_with_candidates(self):
        ids = self.fill(2)
        run = self.call("read", ids[0][:12], "--agent", "worker1")
        self.assertEqual((run.status, run.error["code"], run.error["candidates"]), (1, "message_ambiguous", ids))
        run = self.call("read", ids[0][:-1] + "z", "--agent", "worker1")
        self.assertEqual((run.status, run.error["code"]), (1, "message_not_found"))
        self.assertEqual(run.error["candidates"], [ids[0]])
        self.assertEqual(self.call("read", "zzz", "--agent", "worker1").error["candidates"], [])

    def test_an_exact_id_wins_over_longer_ids_and_unread_wins_over_read(self):
        first = self.fill(1)[0]
        paths = inbox.locate(self.config, "worker1")
        copy = paths.read / (first + ".md")
        copy.write_text((paths.inbox / (first + ".md")).read_text(encoding="utf-8"), encoding="utf-8")
        run = self.ok("read", first, "--agent", "worker1", "--keep")
        self.assertEqual(run.doc["result"]["state"], "unread")

    def test_read_moves_to_a_numbered_name_when_read_holds_the_name(self):
        first = self.fill(1)[0]
        paths = inbox.locate(self.config, "worker1")
        (paths.read / (first + ".md")).write_text((paths.inbox / (first + ".md")).read_text(encoding="utf-8"),
                                                  encoding="utf-8")
        run = self.ok("read", first, "--agent", "worker1")
        self.assertTrue(run.doc["result"]["path"].endswith(first + "-2.md"))

    def test_read_dry_run_moves_nothing(self):
        first = self.fill(1)[0]
        run = self.ok("read", first, "--agent", "worker1", "--dry-run")
        self.assertEqual(run.doc["result"]["state"], "unread")
        self.assertTrue(Path(run.doc["result"]["path"]).exists())

    def test_the_move_happens_only_after_the_document_is_printed(self):
        first = self.fill(1)[0]

        class Broken(io.StringIO):
            """A standard output that fails when written to."""

            failed = False

            def write(self, text):
                if not self.failed:
                    self.failed = True
                    raise BrokenPipeError("closed")
                return super().write(text)

        process = mail_cli.Process(self.env, self.dir, lambda: self.now, io.StringIO())
        status = mail_cli.main(["read", first, "--agent", "worker1"], Broken(), io.StringIO(), process)
        self.assertEqual(status, 1)
        self.assertTrue((inbox.locate(self.config, "worker1").inbox / (first + ".md")).exists())

    def test_a_failing_move_is_an_error_record(self):
        first = self.fill(1)[0]
        with mock.patch.object(inbox, "mark_read", side_effect=FleetError("lock_timeout", "busy")):
            run = self.call("read", first, "--agent", "worker1")
        self.assertEqual(run.status, 12)


class DrainDeleteTests(Mailbox):
    """Draining and deleting, and the small commands."""

    def test_drain_prints_oldest_first_with_text_up_to_the_limit_and_moves_them(self):
        ids = self.fill(4)
        run = self.ok("drain", "worker1", "--limit", "3")
        self.assertEqual([item["id"] for item in run.doc["items"]], ids[:3])
        self.assertEqual([item["text"] for item in run.doc["items"]], ["body 0", "body 1", "body 2"])
        self.assertEqual((run.doc["remaining_unread"], run.doc["remedies"][0]["command"][-1]), (1, "worker1"))
        self.assertEqual([item.id for item in inbox.items(inbox.locate(self.config, "worker1"))], ids[3:])
        last = self.ok("drain", "worker1")
        self.assertNotIn("remaining_unread", last.doc)
        self.assertEqual(self.ok("drain", "worker1").doc["items"], [])

    def test_the_drain_limit_defaults_from_the_configuration_and_below_one_is_refused(self):
        self.fill(3)
        (self.dir / "agents" / "fleet-config.yaml").write_text(self.config_text + "mail:\n  drain_limit: 2\n",
                                                               encoding="utf-8")
        run = self.ok("drain", "worker1", "--dry-run")
        self.assertEqual((len(run.doc["items"]), run.doc["remaining_unread"]), (2, 1))
        self.assertEqual(len(inbox.items(inbox.locate(self.config, "worker1"))), 3)
        self.assertEqual(self.call("drain", "worker1", "--limit", "0").status, 2)
        self.assertEqual(self.call("drain", "worker1", "--limit", "many").status, 2)

    def test_delete_moves_to_read_and_an_item_already_read_stays(self):
        first = self.fill(1)[0]
        self.assertEqual(self.ok("delete", first, "--agent", "worker1", "--dry-run").doc["result"]["outcome"],
                         "would_move")
        moved = self.ok("delete", first, "--agent", "worker1").doc["result"]
        self.assertEqual(moved["outcome"], "moved")
        self.assertTrue(Path(moved["path"]).exists())
        self.assertEqual(self.ok("delete", first, "--agent", "worker1").doc["result"]["outcome"], "already_read")

    def test_delete_force_removes_unread_and_read_items(self):
        ids = self.fill(2)
        first, second = ids[0], ids[1]
        self.assertEqual(self.ok("delete", first, "--agent", "worker1", "--force", "--dry-run")
                         .doc["result"]["outcome"], "would_remove")
        removed = self.ok("delete", first, "--agent", "worker1", "--force").doc["result"]
        self.assertEqual(removed["outcome"], "removed")
        self.assertFalse(Path(removed["path"]).exists())
        self.ok("read", second, "--agent", "worker1")
        self.ok("delete", second, "--agent", "worker1", "--force")
        self.assertEqual(inbox.items(inbox.locate(self.config, "worker1"), True), [])

    def test_anyone_may_read_another_agents_mail(self):
        first = self.fill(1)[0]
        home = self.dir / "agents" / "worker3"
        home.mkdir()
        self.assertEqual(self.ok("read", first, "--agent", "worker1", cwd=home).doc["result"]["text"], "body 0")

    def test_wake_files_and_alerts_are_listed_by_their_kind_and_a_wake_read_is_moved_unchanged(self):
        paths = inbox.ensure(self.config, "Captain", False, [])
        wake = {"message_kind": "wake", "id": "", "from": "fleet-monitor@demo", "to": "captain@demo",
                "sent": "2026-12-27T10:00:00-05:00", "expires": "2026-12-27T12:00:00-05:00",
                "reasons": [{"code": "routine_duties", "subject": "captain@demo"}]}
        alert = {"message_kind": "alert", "id": "", "from": "fleet-monitor@demo", "to": "captain@demo",
                 "sent": "2026-12-27T10:00:01-05:00", "key": "k", "class": "missing_captain", "state": "open",
                 "closed_at": None}
        inbox.write_new(paths, self.now, "fleet-monitor", None, wake, "Wake up.\n")
        inbox.write_new(paths, self.now, "fleet-monitor", "Captain missing", alert, "Alert.\n")
        run = self.ok("list", "captain")
        self.assertEqual([item["message_kind"] for item in run.doc["items"]], ["wake", "alert"])
        wake_id = run.doc["items"][0]["id"]
        read = self.ok("read", wake_id, "--agent", "captain").doc["result"]
        self.assertEqual(read["message_kind"], "wake")
        stored = inbox.read_item(Path(read["path"]), False)
        self.assertEqual(("state" in stored.front, stored.unread), (False, False))

    def wake_events(self):
        """Return the `wake_read` events of the fleet's event log."""
        path = state_paths.event_log_file(self.env, "demo")
        events = yaml_subset.loads(path.read_text(encoding="utf-8"))["events"] if path.exists() else []
        return [(item["event"], item["subject"], item["actor"], item["data"]["reason"]) for item in events]

    def drop_wake(self):
        """Write one wake file to the captain and return its id."""
        paths = inbox.ensure(self.config, "Captain", False, [])
        wake = {"message_kind": "wake", "id": "", "from": "fleet-monitor@demo", "to": "captain@demo",
                "sent": "2026-12-27T10:00:00-05:00", "expires": "2026-12-27T12:00:00-05:00",
                "reasons": [{"code": "routine_duties", "subject": "captain@demo"}]}
        return inbox.write_new(paths, self.now, "fleet-monitor", None, wake, "Wake up.\n").stem

    def test_every_move_of_a_wake_file_to_read_writes_a_wake_read_event(self):
        for command in (("read",), ("delete",), ("drain",)):
            with self.subTest(command=command):
                wake_id = self.drop_wake()
                self.tick(seconds=1)
                self.ok(*command, *([wake_id] if command != ("drain",) else []), "--agent", "captain")
                self.assertIn(("wake_read", wake_id, "captain@demo", "read"), self.wake_events())
        self.assertEqual(len(self.wake_events()), 3)

    def test_no_event_for_a_kept_wake_a_dry_run_a_plain_message_or_a_second_read(self):
        wake_id = self.drop_wake()
        self.ok("read", wake_id, "--agent", "captain", "--keep")
        self.ok("read", wake_id, "--agent", "captain", "--dry-run")
        self.assertEqual(self.wake_events(), [])
        self.send(to="Captain")
        self.ok("drain", "--agent", "captain")
        self.assertEqual(self.wake_events(), [("wake_read", wake_id, "captain@demo", "read")])
        self.ok("read", wake_id, "--agent", "captain")
        self.assertEqual(len(self.wake_events()), 1)

    def test_an_old_format_file_is_refused_naming_the_file(self):
        paths = inbox.ensure(self.config, "worker1", False, [])
        (paths.inbox / "2026-old.md").write_text("plain old wake\n", encoding="utf-8")
        run = self.call("list", "worker1")
        self.assertEqual((run.status, run.error["code"]), (11, "old_format"))
        self.assertIn("2026-old.md", run.error["subject"])

    def test_list_all_includes_read_items_with_both_counts(self):
        first = self.fill(2)[0]
        self.ok("read", first, "--agent", "worker1")
        run = self.ok("list", "worker1", "--all")
        self.assertEqual(run.doc["summary"]["counts"], {"unread": 1, "read": 1})
        self.assertEqual([item["state"] for item in run.doc["items"]], ["read", "unread"])

    def test_list_of_an_inbox_that_does_not_exist_yet_is_empty_on_a_dry_run(self):
        run = self.ok("list", "worker3", "--dry-run", "--all")
        self.assertEqual(run.doc["items"], [])
        self.assertFalse((self.dir / "agents" / "+crew").exists())

    def test_help_and_exit_code_help(self):
        run = self.ok("--help")
        self.assertEqual([entry["command"] for entry in run.doc["commands"]],
                         ["send", "list", "read", "drain", "delete"])
        self.assertIn("exit", self.ok("help", "exit-codes").out)
        self.assertEqual(self.call("help", "exit_codes", "11").status, 0)

    def test_no_work_root_is_an_error_record(self):
        run = self.call("list", "worker1", env={"HOME": str(self.dir), "XDG_CONFIG_HOME": str(self.dir / "x")},
                        cwd=self.dir.parent)
        self.assertEqual(run.status, 10)


class MainTests(unittest.TestCase):
    """The entry point reads the real process state when it is given none."""

    def test_defaults_come_from_the_process(self):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["agent_mail.py", "--help"]), mock.patch.object(sys, "stdout", out), \
                mock.patch.object(sys, "stdin", io.StringIO()), mock.patch.dict(os.environ, {}, clear=False):
            self.assertEqual(mail_cli.main(), 0)
            self.assertEqual(mail_cli.Process().cwd, Path.cwd())
        self.assertIn("commands", out.getvalue())


if __name__ == "__main__":
    unittest.main()
