"""Tests of the header check, old-format refusal, and the load and save of YAML and NDJSON files.

Cites R-FMT-025, R-FMT-026, R-FMT-024, R-FMT-027, R-COMPAT-001 to R-COMPAT-005, R-COMPAT-007, R-MIG-002,
R-PKG-008 (no private names in fixtures).
"""

import fcntl
import os
import shutil
import stat
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from agent_fleet_lib import envelope, file_check, fileio, locked_file, ndjson, schema_lite
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.repair_copy import RepairCopy

KIND = "agent-fleet-todo"
SCHEMA = schema_lite.schema_for(KIND, {"required": ["n"], "additionalProperties": False, "properties": {
    "n": {"type": "integer"}, "items": {"type": "array", "items": {"type": "string"}}}})
REPAIRING = schema_lite.schema_for(KIND, {"required": ["n", "status"], "additionalProperties": False, "properties": {
    "n": {"type": "integer"},
    "status": {"enum": ["pending", "in_progress", "done"], "x-aliases": "task_status", "default": "pending"},
    "tasks": {"type": "array", "items": {"type": "object", "properties": {
        "status": {"$ref": "#/$defs/status"}}}}},
    "$defs": {"status": {"enum": ["pending", "in_progress", "done"], "x-aliases": "task_status"}}})
RECORDS = schema_lite.schema_for("agent-fleet-saved-message", {
    "required": ["n"], "additionalProperties": False, "properties": {"n": {"type": "integer"}}})


class TempCase(unittest.TestCase):
    """A scratch folder per test."""

    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        self.dir = Path(tmp)

    def write(self, name, text):
        """Write a file in the scratch folder and return its path."""
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        return path


class HeaderTests(TempCase):
    """What file_check decides from the header alone."""

    def check(self, text, kind=KIND):
        """Return the version, or the error raised, for text."""
        return file_check.check_text(text, "/f", kind)

    def test_current_files(self):
        self.assertEqual(self.check("schema: 1\nkind: agent-fleet-todo\nn: 1\n"), 1)
        self.assertEqual(self.check("# note\n\nschema: 1   # v\nkind: agent-fleet-todo\n"), 1)
        self.assertEqual(self.check("---\nschema: 1\nkind: agent-fleet-todo\n---\nbody\n"), 1)
        self.assertEqual(self.check('{"schema":1,"kind":"agent-fleet-todo","n":1}\n'), 1)
        self.assertEqual(self.check("\ufeffschema: 1\nkind: agent-fleet-todo\n"), 1)

    def test_old_files_are_refused_with_the_migrate_remedy(self):
        old = ["", "tasks: []\n", "kind: agent-fleet-todo\nschema: 1\n", "schema: 1\nn: 2\n",
               "schema: one\nkind: agent-fleet-todo\n", "schema: 0\nkind: agent-fleet-todo\n",
               "schema: 1\n", "not yaml at all: [\n", "{broken json\n", '{"n": 1}\n', '[1]\n',
               '{"schema": true, "kind": "agent-fleet-todo"}\n', "schema: 1\nkind:\n"]
        for text in old:
            with self.subTest(text=text), self.assertRaises(FleetError) as caught:
                self.check(text)
            error = caught.exception
            self.assertEqual((error.code, error.exit_code, error.retryable), ("old_format", 11, False))
            self.assertIn("agent-fleet-migrate", error.message)
            self.assertEqual(error.record()["remedies"][0]["skill"], "agent-fleet-migrate")
            self.assertEqual(error.subject, "/f")

    def test_unsupported_files(self):
        for text in ("schema: 2\nkind: agent-fleet-todo\n", "schema: 1\nkind: agent-fleet-policy\n"):
            with self.subTest(text=text), self.assertRaises(FleetError) as caught:
                self.check(text)
            self.assertEqual((caught.exception.code, caught.exception.exit_code), ("unsupported_file", 1))
        self.assertEqual(caught.exception.record()["schema"], 1)
        self.assertEqual(caught.exception.record()["kind"], "agent-fleet-policy")

    def test_the_expected_kind_must_be_listed(self):
        with self.assertRaises(ValueError):
            self.check("schema: 1\nkind: x\n", "agent-fleet-nope")

    def test_read_header_reads_only_the_start_and_leaves_the_file_alone(self):
        path = self.write("a.yaml", "schema: 1\nkind: agent-fleet-todo\n" + "x: 1\n" * 100)
        before = path.read_bytes()
        self.assertEqual(file_check.read_header(path, KIND), 1)
        old = self.write("old.yaml", "tasks: []\n")
        with self.assertRaises(FleetError):
            file_check.read_header(old, KIND)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(old.read_text(), "tasks: []\n")
        with self.assertRaises(FleetError) as caught:
            file_check.read_header(self.dir / "none", KIND)
        self.assertEqual(caught.exception.code, "file_missing")
        with self.assertRaises(FleetError) as caught:
            file_check.read_header(self.dir, KIND)
        self.assertEqual(caught.exception.code, "file_unreadable")


class YamlFileTests(TempCase):
    """Load, save, and update."""

    def test_round_trip_puts_the_header_first(self):
        path = self.dir / "t.yaml"
        envelope.save(path, SCHEMA, {"n": 2, "items": ["a"]})
        self.assertEqual(path.read_text().splitlines()[:2], ["schema: 1", "kind: agent-fleet-todo"])
        self.assertEqual(envelope.load(path, SCHEMA), {"n": 2, "items": ["a"]})

    def test_old_file_is_untouched_by_load_and_update(self):
        path = self.write("old.yaml", "n: 1\n")
        with self.assertRaises(FleetError) as caught:
            envelope.load(path, SCHEMA)
        self.assertEqual(caught.exception.code, "old_format")
        with self.assertRaises(FleetError):
            envelope.update(path, SCHEMA, lambda body: body.update(n=5))
        self.assertEqual(path.read_text(), "n: 1\n")

    def test_damaged_new_file_is_yaml_invalid(self):
        path = self.write("bad.yaml", "schema: 1\nkind: agent-fleet-todo\nn: [1\n")
        with self.assertRaises(FleetError) as caught:
            envelope.load(path, SCHEMA)
        self.assertEqual((caught.exception.code, caught.exception.record()["line"]), ("yaml_invalid", 3))

    def test_schema_is_checked_on_load_and_before_write(self):
        path = self.write("s.yaml", "schema: 1\nkind: agent-fleet-todo\nn: x\n")
        with self.assertRaises(FleetError) as caught:
            envelope.load(path, SCHEMA)
        self.assertEqual((caught.exception.code, caught.exception.retryable), ("file_invalid", False))
        good = self.dir / "g.yaml"
        envelope.save(good, SCHEMA, {"n": 1})
        before = good.read_text()
        with self.assertRaises(FleetError) as refused:
            envelope.save(good, SCHEMA, {"n": "x"})
        self.assertEqual((refused.exception.code, refused.exception.retryable), ("validation_failed", True))
        self.assertEqual(good.read_text(), before)

    def test_missing_file(self):
        with self.assertRaises(FleetError) as caught:
            envelope.load(self.dir / "none.yaml", SCHEMA)
        self.assertEqual(caught.exception.code, "file_missing")

    def test_update_creates_changes_and_refuses_without_changing(self):
        path = self.dir / "u.yaml"
        body = envelope.update(path, SCHEMA, lambda b: b.update(n=b["n"] + 1), create=lambda: {"n": 0})
        self.assertEqual(body, {"n": 1})
        envelope.update(path, SCHEMA, lambda b: b.update(n=b["n"] + 1), create=lambda: {"n": 0})
        self.assertEqual(envelope.load(path, SCHEMA), {"n": 2})
        with self.assertRaises(FleetError):
            envelope.update(path, SCHEMA, lambda b: b.update(n="bad"))
        self.assertEqual(envelope.load(path, SCHEMA), {"n": 2})
        with self.assertRaises(FleetError):
            envelope.update(self.dir / "absent.yaml", SCHEMA, lambda b: None)

    def test_concurrent_updates_do_not_lose_a_write(self):
        path = self.dir / "c.yaml"
        envelope.save(path, SCHEMA, {"n": 0})

        def bump():
            for _ in range(10):
                envelope.update(path, SCHEMA, lambda b: b.update(n=b["n"] + 1))

        threads = [threading.Thread(target=bump) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(envelope.load(path, SCHEMA)["n"], 40)


class RepairTests(TempCase):
    """A stored file is repaired before it is refused (OQ-05)."""

    def test_aliases_and_defaults_are_repaired_with_notes_and_written_back_on_save(self):
        text = ("schema: 1\nkind: agent-fleet-todo\nn: 1\nstatus: WIP\n"
                "tasks:\n  - status: Complete\n  - status: todo\n  - {}\n")
        path = self.write("t.yaml", text)
        notes = []
        body = envelope.load(path, REPAIRING, notes)
        self.assertEqual(body["status"], "in_progress")
        self.assertEqual([t.get("status") for t in body["tasks"]], ["done", "pending", None])
        self.assertEqual([(n["code"], n["step"]) for n in notes],
                         [("repaired", "alias_dictionary")] * 3)
        self.assertEqual(path.read_text(), text)
        envelope.update(path, REPAIRING, lambda body: body.update(n=2))
        self.assertIn("status: in_progress", path.read_text())
        self.assertNotIn("WIP", path.read_text())

    def test_comments_and_layout_survive_a_load_and_save(self):
        text = ("# kept\nschema: 1   # version\nkind: agent-fleet-todo\n# about n\nn: 1   # count\n"
                "status: WIP   # old spelling\ntasks:\n  # first\n  - status: todo\n")
        path = self.write("c.yaml", text)
        envelope.update(path, REPAIRING, lambda body: body.update(n=2))
        expected = text.replace("n: 1 ", "n: 2 ").replace("WIP ", "in_progress ")
        expected = expected.replace("status: todo", "status: pending")
        self.assertEqual(path.read_text(), expected)

    def test_a_missing_field_takes_its_declared_default(self):
        path = self.write("d.yaml", "schema: 1\nkind: agent-fleet-todo\nn: 1\n")
        notes = []
        self.assertEqual(envelope.load(path, REPAIRING, notes), {"n": 1, "status": "pending"})
        self.assertEqual([(n["code"], n["step"]) for n in notes], [("defaulted", "default_filled")])

    def test_an_unrepairable_value_is_still_refused(self):
        path = self.write("u.yaml", "schema: 1\nkind: agent-fleet-todo\nn: 1\nstatus: sideways\n")
        with self.assertRaises(FleetError) as caught:
            envelope.load(path, REPAIRING)
        self.assertEqual(caught.exception.code, "file_invalid")

    def test_records_are_repaired_too(self):
        schema = schema_lite.schema_for("agent-fleet-saved-message", {"required": ["status"], "properties": {
            "status": {"enum": ["pending", "done"], "x-aliases": "task_status"}}})
        path = self.write("r.ndjson", '{"schema":1,"kind":"agent-fleet-saved-message","status":"complete"}\n')
        notes = []
        self.assertEqual(envelope.load_records(path, schema, notes), [{"status": "done"}])
        self.assertEqual(len(notes), 1)

    def test_each_record_note_names_its_record(self):
        schema = schema_lite.schema_for("agent-fleet-saved-message", {"required": ["status"], "properties": {
            "status": {"enum": ["pending", "done"], "x-aliases": "task_status"}}})
        header = '"schema":1,"kind":"agent-fleet-saved-message"'
        path = self.write("r2.ndjson", f'{{{header},"status":"done"}}\n{{{header},"status":"complete"}}\n'
                                       f'{{{header},"status":"complete"}}\n')
        notes = []
        envelope.load_records(path, schema, notes)
        self.assertEqual([n["switch"] for n in notes], ["$[1].status", "$[2].status"])


class RepairCopyTests(TempCase):
    """A repaired file's original is kept in the user's temporary folder before the save writes it back."""

    def test_the_original_is_copied_with_a_note_and_a_clean_file_is_not(self):
        schema = schema_lite.schema_for("agent-fleet-saved-message", {"required": ["status"], "properties": {
            "status": {"enum": ["pending", "done"], "x-aliases": "task_status"}}})
        path = self.write("c.yaml", "schema: 1\nkind: agent-fleet-saved-message\nstatus: complete\n")
        original = path.read_text()
        moment = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
        notes = []
        place = RepairCopy("demo", {"TMPDIR": str(self.dir)}, moment)
        envelope.update(path, schema, lambda body: None, notes=notes, copying=place)
        saved = [n for n in notes if n["code"] == "saved_original"]
        copy = Path(saved[0]["file"])
        self.assertEqual((copy.parent, copy.name), (self.dir / "agent-tool-repair" / "demo",
                                                    "20260102T030405+0000-c.yaml"))
        self.assertEqual((copy.read_text(encoding="utf-8"), copy.stat().st_mode & 0o777), (original, 0o600))
        self.assertEqual(saved[0]["remedies"][0]["label"][:8], "move the")
        self.assertIn("status: done", path.read_text())
        again = []
        envelope.update(path, schema, lambda body: None, notes=again, copying=RepairCopy("demo", place.env))
        self.assertEqual(again, [])
        path.write_text(original)
        envelope.update(path, schema, lambda body: None, copying=RepairCopy("demo", {"TMPDIR": str(self.dir)}, moment))
        self.assertEqual(sorted(p.name for p in copy.parent.iterdir()),
                         ["20260102T030405+0000-c.yaml", "20260102T030405+0000-c.yaml-1"])

    def test_the_process_environment_and_clock_are_the_defaults_and_no_tool_means_no_copy(self):
        schema = schema_lite.schema_for("agent-fleet-saved-message", {"properties": {
            "status": {"enum": ["pending", "done"], "x-aliases": "task_status"}}})
        path = self.write("d.yaml", "schema: 1\nkind: agent-fleet-saved-message\nstatus: complete\n")
        notes = []
        envelope.update(path, schema, lambda body: None, notes=notes)
        self.assertNotIn("saved_original", [n["code"] for n in notes])
        path.write_text("schema: 1\nkind: agent-fleet-saved-message\nstatus: complete\n")
        with mock.patch.dict(os.environ, {"TMPDIR": str(self.dir)}):
            envelope.update(path, schema, lambda body: None, notes=notes, copying=RepairCopy("demo"))
        self.assertEqual(len(list((self.dir / "agent-tool-repair" / "demo").iterdir())), 1)


class NdjsonTests(TempCase):
    """NDJSON files: the header is in every record."""

    def test_append_and_load(self):
        path = self.dir / "m.ndjson"
        envelope.append_record(path, RECORDS, {"n": 1})
        envelope.append_record(path, RECORDS, {"n": 2})
        lines = path.read_text().splitlines()
        self.assertEqual(lines[0], '{"schema":1,"kind":"agent-fleet-saved-message","n":1}')
        self.assertEqual(len(lines), 2)
        self.assertEqual(envelope.load_records(path, RECORDS), [{"n": 1}, {"n": 2}])

    def test_old_file_is_refused_and_untouched(self):
        path = self.write("old.ndjson", '{"n":1}\n')
        with self.assertRaises(FleetError) as caught:
            envelope.append_record(path, RECORDS, {"n": 2})
        self.assertEqual(caught.exception.code, "old_format")
        with self.assertRaises(FleetError):
            envelope.load_records(path, RECORDS)
        self.assertEqual(path.read_text(), '{"n":1}\n')

    def test_load_checks_the_header_before_parsing(self):
        path = self.write("junk.ndjson", '{"n":1}\nnot json at all\n')
        with self.assertRaises(FleetError) as caught:
            envelope.load_records(path, RECORDS)
        self.assertEqual(caught.exception.code, "old_format")
        newer = self.write("newer.ndjson", '{"schema":9,"kind":"agent-fleet-saved-message"}\n{bad\n')
        with self.assertRaises(FleetError) as caught:
            envelope.load_records(newer, RECORDS)
        self.assertEqual(caught.exception.code, "unsupported_file")
        self.assertEqual(envelope.load_records(self.write("blank.ndjson", "\n"), RECORDS), [])

    def test_an_empty_first_line_is_old(self):
        path = self.write("empty.ndjson", "\n")
        with self.assertRaises(FleetError) as caught:
            envelope.append_record(path, RECORDS, {"n": 2})
        self.assertEqual(caught.exception.code, "old_format")

    def test_records_are_checked(self):
        path = self.dir / "v.ndjson"
        with self.assertRaises(FleetError):
            envelope.append_record(path, RECORDS, {"n": "x"})
        self.assertFalse(path.exists())
        bad = self.write("bad.ndjson", '{"schema":1,"kind":"agent-fleet-saved-message","n":"x"}\n')
        with self.assertRaises(FleetError) as caught:
            envelope.load_records(bad, RECORDS)
        self.assertEqual(caught.exception.code, "file_invalid")

    def test_ndjson_reader(self):
        self.assertEqual(ndjson.loads('{"a":1}\n\n{"b":"é"}\n', "/f"), [{"a": 1}, {"b": "é"}])
        self.assertEqual(ndjson.dumps_line({"b": "é\n"}), '{"b":"é\\n"}')
        for text in ("{bad\n", "[1]\n"):
            with self.subTest(text=text), self.assertRaises(FleetError) as caught:
                ndjson.loads(text, "/f")
            self.assertEqual((caught.exception.code, caught.exception.record()["line"]), ("ndjson_invalid", 1))


class FileIoTests(TempCase):
    """Atomic writes and locks."""

    def test_atomic_write_replaces_and_leaves_no_temporary_file(self):
        path = self.write("a.txt", "old")
        fileio.write_text_atomic(path, "new")
        self.assertEqual(path.read_text(), "new")
        self.assertEqual([p.name for p in self.dir.iterdir()], ["a.txt"])

    def test_a_failed_write_keeps_the_old_file(self):
        path = self.write("a.txt", "old")
        with self.assertRaises(UnicodeEncodeError):
            fileio.write_text_atomic(path, "bad \ud800")
        self.assertEqual(path.read_text(), "old")
        self.assertEqual([p.name for p in self.dir.iterdir()], ["a.txt"])

    def test_atomic_write_through_a_symlink_keeps_the_link_and_the_mode(self):
        target = self.write("real.txt", "old")
        target.chmod(0o640)
        link = self.dir / "link.txt"
        link.symlink_to(target)
        fileio.write_text_atomic(link, "new")
        self.assertTrue(link.is_symlink())
        self.assertEqual(target.read_text(), "new")
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o640)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["link.txt", "real.txt"])

    def test_atomic_write_takes_a_given_mode_and_syncs_the_directory(self):
        path = self.write("m.txt", "old")
        calls = []
        real_fsync = os.fsync
        with mock.patch("os.fsync", side_effect=lambda fd: (calls.append(fd), real_fsync(fd))[1]):
            fileio.write_text_atomic(path, "x", mode=0o600)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(len(calls), 2)  # the file, then its directory
        fresh = self.dir / "fresh.txt"
        fileio.write_text_atomic(fresh, "y\r\nz")
        self.assertEqual(fresh.read_bytes(), b"y\r\nz")

    def test_update_writes_through_a_symlink_and_the_lock_removes_stale_temporaries(self):
        target = self.write("real.yaml", "schema: 1\nkind: agent-fleet-todo\nn: 1\n")
        link = self.dir / "link.yaml"
        link.symlink_to(target)
        stale = self.dir / ".real.yaml.99999-ab.tmp"
        stale.write_text("left by a dead writer")
        os.utime(stale, (1, 1))
        young = self.dir / ".real.yaml.99998-cd.tmp"
        young.write_text("a writer still at work")
        envelope.update(link, SCHEMA, lambda body: body.update(n=2))
        self.assertTrue(link.is_symlink())
        self.assertEqual(envelope.load(target, SCHEMA), {"n": 2})
        self.assertFalse(stale.exists())
        self.assertTrue(young.exists())

    def test_nested_locked_and_save_do_not_deadlock_and_other_threads_still_wait(self):
        path = self.write("n.yaml", "schema: 1\nkind: agent-fleet-todo\nn: 1\n")
        with locked_file.locked(path, timeout=0.5) as real:
            with locked_file.locked(path, timeout=0.5) as again:
                self.assertEqual(real, again)
                envelope.save(path, SCHEMA, {"n": 5})
            outcome = []

            def other():
                try:
                    with locked_file.locked(path, timeout=0.2):
                        outcome.append("got it")
                except FleetError as error:
                    outcome.append(error.code)

            thread = threading.Thread(target=other)
            thread.start()
            thread.join()
            self.assertEqual(outcome, ["lock_timeout"])
            envelope.save(path, SCHEMA, {"n": 6})
        self.assertEqual(envelope.load(path, SCHEMA), {"n": 6})
        with locked_file.locked(path, timeout=0.5):
            pass

    def test_save_takes_the_lock_itself_and_temporary_names_are_unique(self):
        path = self.write("s.yaml", "schema: 1\nkind: agent-fleet-todo\nn: 1\n")
        with locked_file.locked(path):
            other = os.open(locked_file.lock_path(path), os.O_RDWR)
            try:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                os.close(other)
        envelope.save(path, SCHEMA, {"n": 3})
        self.assertEqual(envelope.load(path, SCHEMA), {"n": 3})
        names = []
        real_replace = os.replace
        with mock.patch("os.replace", side_effect=lambda src, dst: (names.append(Path(src).name),
                                                                    real_replace(src, dst))[1]):
            fileio.write_text_atomic(path, "a: 1\n")
            fileio.write_text_atomic(path, "a: 2\n")
        self.assertEqual(len(set(names)), 2)

    def test_read_text_errors_and_bom(self):
        self.assertEqual(fileio.read_text(self.write("b.txt", "\ufeffhi")), "hi")
        bad = self.dir / "bad.bin"
        bad.write_bytes(b"\xff\xfe\x00")
        cases = ((self.dir / "none", "file_missing"), (bad, "file_unreadable"), (self.dir, "file_unreadable"))
        for path, code in cases:
            with self.subTest(code=code), self.assertRaises(FleetError) as caught:
                fileio.read_text(path)
            self.assertEqual(caught.exception.code, code)

    def test_lock_excludes_and_times_out(self):
        path = self.dir / "f.yaml"
        with locked_file.locked(path) as resolved:
            self.assertEqual(resolved, path.resolve())
            started = time.monotonic()
            caught = []

            def other():
                try:
                    with locked_file.locked(path, timeout=0.2):
                        caught.append("the lock was taken twice")
                except FleetError as error:
                    caught.append(error.code)

            thread = threading.Thread(target=other)
            thread.start()
            thread.join()
            self.assertGreaterEqual(time.monotonic() - started, 0.2)
            self.assertEqual(caught, ["lock_timeout"])
        with locked_file.locked(path, timeout=0.2):
            pass

    def test_lock_is_beside_the_resolved_file(self):
        target = self.write("real.yaml", "x")
        link = self.dir / "link.yaml"
        link.symlink_to(target)
        self.assertEqual(locked_file.lock_path(link), self.dir.resolve() / "real.yaml.lock")
