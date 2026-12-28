"""Tests for every command, run through the command line (R-WORKLOG-005, R-WORKLOG-006, R-FLEET-077)."""

from __future__ import annotations

import contextlib
import io
import runpy
import shutil
import sys
import tempfile
import unittest
import unittest.mock
from datetime import datetime, timedelta
from pathlib import Path

from agent_fleet_lib import yaml_subset
from work_log_lib import cli, refresh
from work_log_lib.host import Host

SCRIPTS = Path(cli.__file__).parents[1]
CONFIG = "schema: 1\nkind: agent-fleet-config\nfleet: harbor\nagents:\n  alice: {purpose: x, kind: claude}\n"
FORCED = 17


class CommandCase(unittest.TestCase):
    """A test in a fleet work root, in the home of the agent alice, at 9:30 on 2026-05-04 in New York."""

    def setUp(self) -> None:
        self.folder = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.folder)
        self.cwd = self.folder / "work" / "agents" / "alice"
        self.cwd.mkdir(parents=True)
        self.config = self.put("work/agents/fleet-config.yaml", CONFIG)
        self.root = self.folder / "work" / "agents" / "_data" / "worklog"
        self.env = {"TZ": "America/New_York", "XDG_CONFIG_HOME": str(self.folder / "config"),
                    "HOME": str(self.folder / "home")}
        self.now = datetime.fromisoformat("2026-05-04T09:30:00-04:00")

    def put(self, name: str, text: str) -> Path:
        """Write a file under the test's folder and return its path."""
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def run_text(self, *argv: str, stdin: str = "") -> tuple[int, str]:
        """Run the tool and return its exit status and output."""
        out = io.StringIO()
        host = Host(io.StringIO(stdin), out, io.StringIO(), self.env, self.cwd,
                    lambda: self.now, self.folder / "none")
        return cli.main(list(argv), host), out.getvalue()

    def ok(self, *argv: str) -> dict:
        """Run a command that succeeds and return its document."""
        status, text = self.run_text(*argv)
        self.assertEqual(status, 0, text)
        return yaml_subset.loads(text)

    def error(self, *argv: str, status: int | None = None) -> dict:
        """Run a command that fails and return its error record."""
        code, text = self.run_text(*argv)
        self.assertNotEqual(code, 0, text)
        if status is not None:
            self.assertEqual(code, status)
        return yaml_subset.loads(text)["error"]

    def ids(self, *argv: str) -> list[str]:
        """Return the citations that list prints."""
        return [item["id"] for item in self.ok("list", *argv)["items"]]


class AddTest(CommandCase):
    """Adding entries, adding past ones, and appending."""

    def test_add_and_show(self) -> None:
        made = self.ok("add", "Built it", "--type", "done", "--task", "T-1", "--repo", "a", "--repo", "b",
                       "--ref", "PR:a/b#1", "--ref", "abc1234", "--body", "Two\nlines")
        path = self.root / "2026-05-usnyc" / "2026-05-04.yaml"
        self.assertEqual({key: made[key] for key in ("file", "log", "id", "created")}, {
            "file": str(path), "log": "2026-05-04", "id": "2026-05-04:1", "created": True})
        self.assertEqual((made["result"]["outcome"], made["result"]["kind"]), ("created", "work_log_entry"))
        self.assertEqual([note["code"] for note in made["notes"]], ["normalized", "created"])
        shown = self.ok("show", "1")
        self.assertEqual(shown["timezone"], "America/New_York")
        self.assertEqual({key: shown["entry"][key] for key in ("agent", "task", "repos", "refs", "body")}, {
            "agent": "alice@harbor", "task": "T-1", "repos": ["a", "b"], "body": "Two\nlines",
            "refs": [{"type": "pr", "id": "a/b#1"}, {"type": "other", "id": "abc1234"}]})

    def test_a_key_adds_an_entry_once(self) -> None:
        self.assertTrue(self.ok("add", "Built it", "--type", "done", "--key", "k")["created"])
        again = self.ok("add", "Built it", "--type", "done", "--key", "k")
        self.assertEqual((again["created"], again["id"], again["result"]["outcome"]),
                         (False, "2026-05-04:1", "unchanged"))

    def test_reference_types(self) -> None:
        error = self.error("add", "T", "--type", "note", "--ref", "card:AB")
        self.assertEqual((error["code"], error["subject"]), ("unknown_ref_type", "card"))
        self.assertFalse(self.root.exists())
        path = self.put("config/agent-fleet/todos-config.yaml", "ref_types: [card]\n")
        self.ok("add", "T", "--type", "note", "--ref", "card:AB", "--ref", "PLOT_thread:x")
        self.assertEqual([ref["type"] for ref in self.ok("show", "1")["entry"]["refs"]], ["card", "plot-thread"])
        path.write_text("ref_kinds: [sail]\n", encoding="utf-8")
        self.assertIn({"code": "repaired", "step": "key_synonym", "from": "ref_kinds", "to": "ref_types",
                       "file": str(path)},
                      self.ok("add", "T", "--type", "note", "--ref", "sail:x")["notes"])
        path.write_text("ref_kinds: [sail]\nref_types: [card]\n", encoding="utf-8")
        ignored = {"code": "source_ignored", "from": "ref_kinds", "to": "ref_types", "file": str(path)}
        self.assertEqual(self.ok("add", "U", "--type", "note", "--ref", "card:x", "--ref", "pr:1")["notes"], [ignored])
        self.assertEqual(self.error("add", "V", "--type", "note", "--ref", "sail:x")["code"], "unknown_ref_type")
        for text in ("- a\n", "ref_types: 3\n", "a: [\n"):
            path.write_text(text, encoding="utf-8")
            with self.subTest(text=text):
                self.assertIn({"code": "source_ignored", "file": str(path)},
                              self.ok("add", "T", "--type", "note", "--ref", "pr:1")["notes"])

    def test_add_history(self) -> None:
        self.assertEqual(self.ok("add-history", "yesterday", "Late", "--type", "note", "--time", "07:15")["id"],
                         "2026-05-03:1")
        self.ok("add-history", "2026-05-03", "No time", "--type", "note")
        items = self.ok("list", "--date", "yesterday")["items"]
        self.assertEqual([(item["created"], item["historical"]) for item in items], [
            ("2026-05-03T07:15:00-04:00", True), ("2026-05-03T00:00:00-04:00", True)])
        self.assertEqual(self.error("add-history", "2026-05-03", "T", "--type", "note", "--time", "7:75", status=2)[
            "subject"], "--time")

    def test_append(self) -> None:
        self.ok("add", "Built it", "--type", "done")
        self.now += timedelta(days=1)
        made = self.ok("append", "2026-05-04:1", "--text", "Landed.", "--type", "landed")
        self.assertEqual((made["id"], made["at"]), ("2026-05-04:1", "2026-05-05T09:30:00-04:00"))
        self.cwd = self.folder / "work"
        self.assertEqual(self.error("append", "2026-05-04:1", "--text", "More.", status=2)["subject"], "--agent")
        self.ok("append", "2026-05-04:1", "--note", "More.", "--agent", "bob@harbor")
        entry = self.ok("show", "1", "--day", "yesterday")["entry"]
        self.assertEqual([(item["by"], item["text"], item.get("type")) for item in entry["appends"]], [
            ("alice@harbor", "Landed.", "landed"), ("bob@harbor", "More.", None)])

    def test_an_entry_from_outside_an_agents_home_has_no_agent(self) -> None:
        self.cwd = self.folder / "work"
        self.ok("add", "T", "--type", "note")
        self.assertNotIn("agent", self.ok("show", "1")["entry"])

    def test_an_error_other_than_an_unknown_caller_is_reported(self) -> None:
        self.config.write_text("fleet: harbor\n", encoding="utf-8")
        self.assertEqual(self.error("add", "T", "--type", "note", "--root", "x")["code"], "old_format")

    def test_a_command_near_midnight_has_one_time(self) -> None:
        times = iter(datetime.fromisoformat(f"2026-05-0{text}-04:00") for text in ("4T23:59:59", "5T00:00:01"))
        out = io.StringIO()
        host = Host(io.StringIO(), out, io.StringIO(), self.env, self.cwd, lambda: next(times), self.folder / "none")
        self.assertEqual(cli.main(["add", "Late", "--type", "note"], host), 0)
        self.assertEqual(yaml_subset.loads(out.getvalue())["id"], "2026-05-04:1")
        self.assertEqual(self.ok("show", "2026-05-04:1")["entry"]["created"], "2026-05-04T23:59:59-04:00")

    def test_a_batch(self) -> None:
        status, text = self.run_text("--input", "-", stdin="- add: {title: One, type: done}\n"
                                     "- show: {id: 9}\n- add: {title: Two, type: done}\n")
        self.assertNotEqual(status, 0)
        self.assertEqual([item["status"] for item in yaml_subset.loads(text)["operations"]],
                         ["done", "failed", "skipped"])
        self.assertEqual(self.ids(), ["2026-05-04:1"])


class ListTest(CommandCase):
    """Listing, filtering, and exporting."""

    def setUp(self) -> None:
        super().setUp()
        self.ok("add", "Built the Harbor", "--type", "done", "--task", "T-1", "--repo", "a", "--body", "one\ntwo")
        self.ok("add", "Found a leak", "--type", "finding", "--agent", "bob@harbor")
        self.ok("append", "2", "--text", "Fixed in harbor", "--type", "result")

    def test_filters(self) -> None:
        for argv, numbers in (
                ((), "12"), (("--type", "done"), "1"), (("--task", "T-1"), "1"), (("--repo", "a"), "1"),
                (("--repo", "z"), ""), (("--agent", "bob@harbor"), "2"), (("--append-kind", "result"), "2"),
                (("--search", "harbor"), "12"), (("-e", "Harbor"), "1"), (("-e", "Harbor", "-i"), "12"),
                (("-e", "harbor", "-s"), "2"), (("-e", "Harbor", "-S"), "1"), (("-e", "h.rbor", "-F"), ""),
                (("-e", "leak", "-v"), "1"), (("-e", "leak", "-e", "two"), "12"), (("--limit", "1"), "2")):
            with self.subTest(argv=argv):
                self.assertEqual(self.ids(*argv), [f"2026-05-04:{number}" for number in numbers])

    def test_summary(self) -> None:
        document = self.ok("list")
        self.assertEqual(document["items"][1], {
            "id": "2026-05-04:2", "type": "finding", "title": "Found a leak", "agent": "bob@harbor",
            "created": "2026-05-04T09:30:00-04:00", "changed_at": "2026-05-04T09:30:00-04:00", "appends": 1,
            "timezone": "America/New_York"})
        self.assertEqual(document["summary"], {"entries": 2, "text": "2 entries listed"})
        self.assertEqual(self.ok("list", "--limit", "1")["summary"]["text"], "1 entry listed")
        self.assertEqual(self.ok("list", "--task", "none")["summary"]["text"], "no entries match")

    def test_a_long_list_names_the_command_that_shows_the_rest(self) -> None:
        for number in range(20):
            self.ok("add", f"More {number}", "--type", "note")
        document = self.ok("list", "-e", ".", "--repo", "a", "--repo", "b", "-v", "--from", "2026-05-01")
        self.assertNotIn("truncated", document)
        cut = self.ok("list", "-e", ".", "-U")
        self.assertEqual((len(cut["items"]), cut["truncated"]), (20, {
            "shown": 20, "total": 22, "rerun": ["work_log.py", "list", "--search", ".", "--multiline", "--all"]}))
        self.assertEqual(len(self.ids("--all")), 22)

    def test_dates(self) -> None:
        self.now += timedelta(days=2)
        self.ok("add", "Later", "--type", "note")
        document = self.ok("list", "--since", "2026-05-04")
        self.assertEqual([item["id"] for item in document["items"]],
                         ["2026-05-04:1", "2026-05-04:2", "2026-05-06:1"])
        self.assertEqual(len(document["files"]), 2)
        self.assertEqual(document["notes"][-1]["to"], "2026-05-06")
        self.assertEqual(self.ids("--from", "2026-05-05", "--to", "today"), ["2026-05-06:1"])
        for argv in (("--to", "today"), ("--date", "today", "--from", "today"),
                     ("--from", "2026-05-06", "--to", "2026-05-05"), ("--limit", "0"), ("--limit", "x")):
            with self.subTest(argv=argv):
                self.error("list", *argv, status=2)

    def test_export(self) -> None:
        status, text = self.run_text("export", "--type", "done")
        self.assertEqual((status, text.splitlines()[:3]), (0, ["## Work Log", "", "### 2026-05-04:1 Built the Harbor"]))

    def test_export_ends_with_its_notes_in_a_comment(self) -> None:
        self.assertNotIn("<!--", self.run_text("export")[1])
        text = self.run_text("export", "--from", "2026-05-04", "--a-->b", "x")[1]
        body, _, rest = text.partition("\n<!--\n")
        self.assertTrue(body.startswith("## Work Log"))
        self.assertTrue(rest.endswith("-->\n"))
        self.assertEqual(rest.count("-->"), 1)
        self.assertEqual([note["code"] for note in yaml_subset.loads(rest.removesuffix("-->\n"))["notes"]],
                         ["dropped", "defaulted"])

    def test_a_range_read_collects_each_old_format_file_and_reads_the_rest(self) -> None:
        good = self.ids("--date", "2026-05-04")
        folder = self.root / "2026-05-usnyc"
        for name in ("2026-05-05.yaml", "2026-05-06.yaml"):
            (folder / name).write_text("entries: []\n", encoding="utf-8")
        status, text = self.run_text("list", "--from", "2026-05-01", "--to", "2026-05-31")
        self.assertEqual(status, 11, text)
        document = yaml_subset.loads(text)
        self.assertEqual([item["id"] for item in document["items"]], good)
        self.assertEqual([(item["code"], Path(item["subject"]).name) for item in document["errors"]],
                         [("old_format", "2026-05-05.yaml"), ("old_format", "2026-05-06.yaml")])
        self.assertEqual(self.run_text("show", "2026-05-05:1")[0], 11)
        self.assertEqual(self.run_text("list", "--date", "2026-05-04")[0], 0)

    def test_the_day_is_the_roots_day_when_the_host_zone_is_already_a_day_ahead(self) -> None:
        self.ok("add", "First", "--type", "note")
        self.env["TZ"] = "Pacific/Auckland"
        self.now = datetime.fromisoformat("2026-05-04T23:30:00-04:00")  # 2026-05-05 15:30 in Auckland
        added = self.ok("add", "Late", "--type", "note")
        self.assertEqual(added["id"].split(":")[0], "2026-05-04")
        self.assertEqual(Path(added["file"]).name, "2026-05-04.yaml")

    def test_a_valid_header_with_old_meta_keys_is_a_damaged_new_file_and_exit_16(self) -> None:
        self.ok("add", "One", "--type", "note")
        day = next(self.root.glob("*/2026-05-04.yaml"))
        for path, key in ((day, "id: x\n"), (self.root / "work-log.yaml", "timezone: America/New_York\n")):
            with self.subTest(path=path.name):
                original = path.read_text(encoding="utf-8")
                path.write_text(original.replace("meta:\n", f"meta:\n  {key}", 1), encoding="utf-8")
                error = self.error("list", "--date", "2026-05-04", status=16)
                self.assertEqual(error["code"], "file_invalid")
                path.write_text(original, encoding="utf-8")

    def test_a_batch_with_an_old_format_file_exits_11_and_export_lists_the_refused_files(self) -> None:
        self.ok("add", "One", "--type", "note")
        (self.root / "2026-05-usnyc" / "2026-05-05.yaml").write_text("entries: []\n", encoding="utf-8")
        status, text = self.run_text("--input", "-", stdin="- list: {from: 2026-05-01, to: 2026-05-31}\n"
                                     "- list: {date: 2026-05-04}\n")
        self.assertEqual(status, 11, text)
        self.assertEqual([item["status"] for item in yaml_subset.loads(text)["operations"]], ["done", "done"])
        status, text = self.run_text("export", "--from", "2026-05-01", "--to", "2026-05-31")
        self.assertEqual(status, 11, text)
        self.assertIn("2026-05-05.yaml", text)
        self.assertIn("old_format", text)

    def test_a_date_with_two_files_has_full_citations(self) -> None:
        self.ok("timezone", "Europe/Paris", "--force")
        self.now += timedelta(minutes=1)
        self.assertEqual(self.ok("add", "Again", "--type", "note")["id"], "2026-05-04@frpar:1")
        self.assertEqual(self.ids(), ["2026-05-04@usnyc:1", "2026-05-04@usnyc:2", "2026-05-04@frpar:1"])
        self.assertEqual(self.ids("--date", "2026-05-04@usnyc")[0], "2026-05-04@usnyc:1")
        refused = self.error("delete", "--log", "--date", "2026-05-04", "--force", status=2)
        self.assertEqual(refused["code"], "usage")
        self.assertIn("2026-05-04@usnyc", refused["message"])
        self.assertIn("2026-05-04@frpar", refused["message"])
        gone = self.ok("delete", "2026-05-04@frpar:1", "2026-05-04@usnyc:1", "--force")
        self.assertEqual([item["title"] for item in gone["removed"]], ["Again", "Built the Harbor"])


class CommandLineTest(CommandCase):
    """Help, switches, and input documents."""

    def test_help(self) -> None:
        self.assertEqual([item["command"] for item in self.ok("--help")["commands"]], cli.CLI.names())
        described = self.ok("add", "--help")
        self.assertEqual((described["command"], described["positionals"]), ("add", ["title"]))
        self.assertTrue(all(command.summary for command in cli.CLI.commands))
        self.assertEqual(self.ok("help", "exit-codes", "17")["exit_codes"][0]["name"], "approval_required")

    def test_one_letter_switches_that_are_values_stay_values(self) -> None:
        self.ok("add", "Read -v", "--type", "note")
        self.assertEqual(self.ids("--search", "-v"), ["2026-05-04:1"])
        self.assertEqual(self.ids("--search=-v", "-i"), ["2026-05-04:1"])
        self.assertEqual(self.error("list", "--", "-v")["code"], "input_unrecognized")

    def test_a_document_may_give_one_value_for_a_switch_that_repeats(self) -> None:
        status, _ = self.run_text("--input", "-", stdin="add: {title: One, type: done, repo: harbor, ref: 'pr:1'}\n")
        self.assertEqual((status, self.ok("show", "1")["entry"]["repos"]), (0, ["harbor"]))

    def test_an_unknown_switch(self) -> None:
        error = self.error("add", "T", "--type", "note", "--colour", "red", status=2)
        self.assertEqual(error["code"], "unknown_switch")
        self.assertEqual(self.ok("list", "--colour", "red")["notes"][0]["step"], "unknown_key_stripped")


class DeleteTest(CommandCase):
    """Deleting entries and days."""

    def test_entries(self) -> None:
        for title in ("One", "Two"):
            self.ok("add", title, "--type", "note")
        error = self.error("delete", "1", "--date", "today", status=FORCED)
        self.assertEqual((error["code"], error["remedies"][0]["command"]), ("force_required", [
            "work_log.py", "delete", "1", "--date", "today", "--force"]))
        self.assertEqual(self.ok("delete", "1", "--force")["removed"], [{"id": "2026-05-04:1", "title": "One"}])
        self.assertEqual(self.ids(), ["2026-05-04:2"])

    def test_a_day(self) -> None:
        path = Path(self.ok("add", "One", "--type", "note")["file"])
        self.assertEqual(self.error("delete", "--log", status=FORCED)["remedies"][0]["command"],
                         ["work_log.py", "delete", "--log", "--force"])
        self.assertEqual(self.ok("delete", "--log", "--force")["result"]["outcome"], "removed")
        self.assertFalse(path.exists())
        for argv in ((), ("1", "--log")):
            with self.subTest(argv=argv):
                self.error("delete", *argv, status=2)


class TimezoneTest(CommandCase):
    """Showing, changing, and repairing the root's zone."""

    def test_a_new_root(self) -> None:
        self.assertEqual(self.ok("timezone"), {
            "file": str(self.root / "work-log.yaml"), "timezone": None, "host_timezone": "America/New_York"})
        made = self.ok("timezone", "europe/paris")
        self.assertEqual((made["old_timezone"], made["timezone"], made["result"]["outcome"]),
                         (None, "Europe/Paris", "created"))
        self.assertEqual(made["notes"][0]["code"], "normalized")

    def test_a_change_needs_force(self) -> None:
        self.ok("add", "T", "--type", "note")
        self.assertEqual(self.ok("timezone", "America/New_York")["result"]["outcome"], "unchanged")
        self.assertEqual(self.error("timezone", "Asia/Tokyo", status=FORCED)["code"], "force_required")
        made = self.ok("timezone", "Asia/Tokyo", "--force")
        self.assertEqual((made["old_timezone"], made["result"]["outcome"]), ("America/New_York", "updated"))
        self.assertEqual(self.error("timezone", "Mars/Base", "--force")["code"], "timezone_unknown")

    def test_an_unreadable_root_file(self) -> None:
        day = self.ok("add", "T", "--type", "note")["file"]
        root_file = self.root / "work-log.yaml"
        root_file.write_text("a: [\n", encoding="utf-8")
        self.assertEqual(self.ok("list")["notes"], [
            {"code": "would_create", "file": str(root_file), "from": day, "to": "America/New_York"}])
        self.error("timezone", "America/New_York", status=FORCED)
        self.assertEqual(root_file.read_text(encoding="utf-8"), "a: [\n")
        notes = self.ok("add", "Next", "--type", "note")["notes"]
        self.assertEqual([note["code"] for note in notes], ["saved_original", "created"])
        copy = Path(notes[0]["file"])
        self.addCleanup(shutil.rmtree, copy.parent)
        self.assertEqual(copy.read_text(encoding="utf-8"), "a: [\n")
        self.assertEqual(self.ok("timezone")["timezone"], "America/New_York")

    def test_a_zone_that_cannot_be_known_is_set_with_force(self) -> None:
        self.ok("add", "T", "--type", "note")
        (self.root / "work-log.yaml").unlink()
        (self.root / "2026-05-usnyc").rename(self.root / "2026-05-nowhere")
        self.assertEqual(self.error("timezone")["code"], "timezone_unknown")
        self.error("timezone", "Asia/Tokyo", status=FORCED)
        self.assertIsNone(self.ok("timezone", "Asia/Tokyo", "--force")["old_timezone"])

    def test_a_root_file_that_breaks_its_schema_is_an_error(self) -> None:
        self.ok("timezone", "Asia/Tokyo")
        (self.root / "work-log.yaml").write_text("schema: 1\nkind: agent-fleet-work-log-root\n", encoding="utf-8")
        self.assertEqual(self.error("timezone", "Asia/Tokyo", "--force")["code"], "file_invalid")


class RootTest(CommandCase):
    """Where the root is."""

    def file(self, *argv: str) -> Path:
        """Return the root file that the tool would use."""
        return Path(self.ok("timezone", *argv)["file"]).parent

    def test_order(self) -> None:
        self.assertEqual(self.file(), self.root)
        for text, expected in (("~/log", self.folder / "home" / "log"), (f"{self.folder}/x", self.folder / "x")):
            self.config.write_text(f"{CONFIG}work_log: {{root: '{text}'}}\n", encoding="utf-8")
            with self.subTest(text=text):
                self.assertEqual(self.file(), expected)
        self.config.write_text(f"{CONFIG}work_log: {{root: log}}\n", encoding="utf-8")
        self.assertEqual(self.error("timezone")["code"], "invalid_work_root")
        self.env["WORK_LOG_ROOT"] = str(self.folder / "env")
        self.assertEqual(self.file(), self.folder / "env")
        self.assertEqual(self.file("--dir", "flag"), self.cwd / "flag")

    def test_outside_a_fleet(self) -> None:
        self.cwd = self.folder
        self.assertEqual(self.file(), self.folder / "home" / ".local" / "share" / "work-log")
        self.env["XDG_DATA_HOME"] = str(self.folder / "data")
        self.assertEqual(self.file(), self.folder / "data" / "work-log")
        self.assertEqual(self.error("timezone", "--fleet", status=1)["code"], "no_work_root")
        self.env["WORK_LOG_FLEET"] = "1"
        self.assertEqual(self.error("timezone")["code"], "no_work_root")


class RefreshTest(CommandCase):
    """The tool that makes the zone table."""

    def refresh(self, *argv: str, stdin: str = "") -> tuple[int, dict]:
        """Run the refresh tool on a table in the test's folder."""
        out = io.StringIO()
        host = Host(io.StringIO(stdin), out, io.StringIO(), self.env, self.folder)
        return refresh.main(list(argv), host, self.folder / "table.yaml"), yaml_subset.loads(out.getvalue())

    def test_refresh(self) -> None:
        self.put("timezone.xml", '<cldrVersion version="50"/><type name="usnyc" alias="America/New_York US/Eastern"/>')
        for outcome in ("updated", "unchanged"):
            status, document = self.refresh("timezone.xml")
            self.assertEqual((status, document["result"]["outcome"], document["summary"]["zones"]), (0, outcome, 2))
        self.assertEqual(self.refresh("--help")[1]["positionals"], ["path"])
        self.assertEqual(self.refresh("--input", "-", stdin="- {path: a}\n- {path: b}\n")[0], 2)

    def test_a_file_without_zones_changes_nothing(self) -> None:
        self.put("timezone.xml", "<key/>")
        self.assertNotEqual(self.refresh("timezone.xml")[0], 0)
        self.assertFalse((self.folder / "table.yaml").exists())


class ScriptTest(unittest.TestCase):
    """The two scripts and the real host."""

    def run_script(self, name: str, *, library: bool) -> tuple[object, dict]:
        """Run a script with no arguments, with or without the library beside it."""
        out = io.StringIO()
        with (unittest.mock.patch.object(Path, "is_file", lambda path: library),
              unittest.mock.patch.object(sys, "path", list(sys.path)), unittest.mock.patch.object(sys, "argv", [name]),
              unittest.mock.patch.object(sys, "stdin", io.StringIO()), contextlib.redirect_stdout(out),
              self.assertRaises(SystemExit) as caught):
            runpy.run_path(str(SCRIPTS / name), run_name="__main__")
        return caught.exception.code, yaml_subset.loads(out.getvalue())["error"]

    def test_scripts(self) -> None:
        for name in ("work_log.py", "refresh_timezone_codes.py"):
            with self.subTest(name=name):
                status, error = self.run_script(name, library=False)
                self.assertEqual((status, error["code"], error["subject"]), (13, "skill_missing", "agent-fleet-lib"))
                self.assertEqual(self.run_script(name, library=True)[0], 10)
                with unittest.mock.patch.object(sys, "path", list(sys.path)):
                    self.assertIn("import_module", runpy.run_path(str(SCRIPTS / name)))

    def test_host(self) -> None:
        host = Host()
        self.assertEqual((host.stdin, host.stdout, host.stderr), (sys.stdin, sys.stdout, sys.stderr))
        self.assertIsNotNone(host.clock().tzinfo)
        self.assertTrue(host.environ is not None and host.cwd.is_dir())


if __name__ == "__main__":
    unittest.main()
