"""Tests of the error type and the output document.

Cites R-OUT-001 to R-OUT-006, R-OUT-008 to R-OUT-011, R-OUT-019, R-OUT-020, R-STATE-036, R-KEEP-004.
"""

import io
import os
import signal
import subprocess
import time
import unittest
from unittest import mock

from agent_fleet_lib import records, yaml_subset
from agent_fleet_lib.errors import FleetError, UsageError, remedy


class Terminal(io.StringIO):
    """A stream that says it is a terminal."""

    def isatty(self):
        return True


class ErrorTests(unittest.TestCase):
    """FleetError and its record."""

    def test_record_fields_in_order(self):
        error = FleetError("old_format", "old", subject="/x", remedies=[remedy("fix", ["a", "b"], skill="s")],
                           candidates=["p", "q"], extra=1)
        self.assertEqual(list(error.record()),
                         ["code", "retryable", "message", "subject", "candidates", "remedies", "extra"])
        self.assertFalse(error.record()["retryable"])
        self.assertEqual(error.record()["remedies"], [{"label": "fix", "command": ["a", "b"], "skill": "s"}])
        self.assertEqual((error.exit_code, error.reason), (11, "old_format"))

    def test_minimal_record_and_exit_codes(self):
        error = FleetError("file_missing", "gone")
        self.assertEqual(error.record(), {"code": "file_missing", "retryable": True, "message": "gone",
                                          "remedies": []})
        self.assertEqual(error.exit_code, 10)
        self.assertEqual(FleetError("file_unreadable", "x").exit_code, 1)
        self.assertEqual(FleetError("skill_missing", "x").exit_code, 13)
        self.assertEqual(FleetError("lock_timeout", "x").exit_code, 12)
        self.assertEqual(FleetError("ndjson_invalid", "x").exit_code, 16)
        self.assertEqual(UsageError("bad", "x").exit_code, 2)
        self.assertEqual(remedy("just a label"), {"label": "just a label"})

    def test_code_must_be_in_the_closed_list(self):
        with self.assertRaises(ValueError):
            raise FleetError("made_up", "x")


class RecordTests(unittest.TestCase):
    """Result, note, and list records."""

    def test_result_record(self):
        record = records.result_record("updated", "task", 3, "/f", [records.change("status", "pending", "done")])
        self.assertEqual(record["changes"], [{"field": "status", "old": "pending", "new": "done"}])
        self.assertEqual(records.result_record("unchanged", "task", 3, "/f")["changes"], [])
        with self.assertRaises(ValueError):
            records.result_record("exploded", "task", 3, "/f")

    def test_notes(self):
        self.assertEqual(records.note("defaulted", switch="--x", old=1, new=2),
                         {"code": "defaulted", "switch": "--x", "from": 1, "to": 2})
        self.assertEqual(records.note("created", file="/f"), {"code": "created", "file": "/f"})
        self.assertEqual(records.note("repaired", switch="--x", old="A", new="a", step="case_fold"),
                         {"code": "repaired", "step": "case_fold", "switch": "--x", "from": "A", "to": "a"})
        with self.assertRaises(ValueError):
            records.note("repaired", step="guess")
        with self.assertRaises(ValueError):
            records.note("whatever")

    def test_capped_lists_hold_only_items(self):
        self.assertEqual(records.capped([1, 2, 3], 2, ["run", "--all"]),
                         {"items": [1, 2], "truncated": {"shown": 2, "total": 3, "rerun": ["run", "--all"]}})
        self.assertEqual(records.capped([1], 2, ["run"]), {"items": [1]})


class EmitTests(unittest.TestCase):
    """What reaches standard output and standard error."""

    def test_one_yaml_document(self):
        out = io.StringIO()
        records.emit({"summary": {"text": "ok"}, "items": [1]}, out)
        self.assertEqual(yaml_subset.loads(out.getvalue()), {"summary": {"text": "ok"}, "items": [1]})

    def test_long_output_is_saved_and_announced(self):
        out = io.StringIO()
        saved = []

        def saver(text):
            saved.append(text)
            return {"path": "/saved", "lines": text.count("\n")}

        records.emit({"summary": {"text": "s"}, "items": list(range(10))}, out, limit=5, saver=saver)
        self.assertEqual(yaml_subset.loads(out.getvalue()),
                         {"output": {"saved_to": "/saved", "lines": 13}, "summary": {"text": "s"}})
        self.assertEqual(len(saved), 1)

    def test_long_output_without_summary(self):
        out = io.StringIO()
        records.emit({"items": list(range(10))}, out, limit=5, saver=lambda text: {"path": "/p", "lines": 1})
        self.assertEqual(yaml_subset.loads(out.getvalue()), {"output": {"saved_to": "/p", "lines": 1}})

    def test_default_saver_is_the_private_folder(self):
        out = io.StringIO()
        with mock.patch("agent_fleet_lib.long_output.save", return_value={"path": "/q", "lines": 2}) as save:
            records.emit({"items": list(range(10))}, out, limit=3)
        save.assert_called_once()

    def test_error_goes_to_stdout_and_only_a_terminal_hears_it_on_stderr(self):
        error = FleetError("file_missing", "gone", subject="/f")
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(records.emit_error(error, out, err), 10)
        self.assertEqual(yaml_subset.loads(out.getvalue())["error"]["code"], "file_missing")
        self.assertEqual(err.getvalue(), "")
        out, err = io.StringIO(), Terminal()
        records.emit_error(error, out, err)
        self.assertEqual(err.getvalue(), "Error: gone; exit 10 (refused_retryable)\n")

    def test_run(self):
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(records.run(lambda: {"a": 1}, out, err), 0)
        self.assertEqual(out.getvalue(), "a: 1\n")
        out = io.StringIO()
        self.assertEqual(records.run(lambda: None, out, err), 0)
        self.assertEqual(out.getvalue(), "")

        def fail():
            raise UsageError("bad")

        self.assertEqual(records.run(fail, out, err), 2)
        self.assertIn("code: usage", out.getvalue())

        def interrupt():
            raise KeyboardInterrupt

        out = io.StringIO()
        self.assertEqual(records.run(interrupt, out, err), 130)
        self.assertEqual(yaml_subset.loads(out.getvalue())["error"]["code"], "interrupted")

        def crash():
            raise KeyError("boom")

        out = io.StringIO()
        self.assertEqual(records.run(crash, out, err), 1)
        error = yaml_subset.loads(out.getvalue())["error"]
        self.assertEqual((error["code"], error["retryable"]), ("internal_error", False))
        self.assertIn("KeyError", error["message"])

    def test_sigterm_is_terminated_and_the_handler_is_restored(self):
        before = signal.getsignal(signal.SIGTERM)
        out = io.StringIO()

        def term():
            os.kill(os.getpid(), signal.SIGTERM)
            time.sleep(1)

        self.assertEqual(records.run(term, out, io.StringIO()), 143)
        self.assertEqual(yaml_subset.loads(out.getvalue())["error"]["code"], "terminated")
        self.assertIs(signal.getsignal(signal.SIGTERM), before)

    def test_an_unsaveable_long_document_is_printed_whole_with_a_note_record(self):
        def unsafe(_text):
            raise FleetError("output_folder_unsafe", "not private")

        def broken(_text):
            raise OSError("disk full")

        for saver, reason in ((unsafe, "not private"), (broken, "disk full")):
            out = io.StringIO()
            records.emit({"items": list(range(10))}, out, limit=3, saver=saver)
            shown = yaml_subset.loads(out.getvalue())
            self.assertEqual(shown["items"][-1], 9)
            self.assertEqual(shown["notes"], [{"code": "output_not_saved", "switch": "output", "reason": reason}])

    def test_a_saver_note_goes_in_the_saved_output_record(self):
        out = io.StringIO()
        notes = [{"code": "source_ignored", "switch": "AGENT_TOOL_OUTPUT_DAYS", "from": "x", "to": 30}]
        records.emit({"items": list(range(10)), "summary": "s"}, out, limit=3,
                     saver=lambda _text: {"path": "/p", "lines": 11, "notes": notes})
        self.assertEqual(yaml_subset.loads(out.getvalue()),
                         {"output": {"saved_to": "/p", "lines": 11}, "summary": "s", "notes": notes})

    def test_a_failure_while_printing_is_an_error_record_not_a_traceback(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("agent_fleet_lib.records.emit", side_effect=subprocess.SubprocessError("boom")):
            self.assertEqual(records.run(lambda: {"a": 1}, out, err), 1)
        self.assertEqual(yaml_subset.loads(out.getvalue())["error"]["code"], "internal_error")
        out = io.StringIO()
        with mock.patch("agent_fleet_lib.records.emit", side_effect=FleetError("usage", "bad")):
            self.assertEqual(records.run(lambda: {"a": 1}, out, err), 2)
