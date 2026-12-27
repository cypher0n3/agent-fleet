"""Tests of the command line: parsing, repair notes, help, printing, and the exit status.

Cites R-OUT-001 and R-OUT-002 (one YAML document, no JSON mode), R-OUT-008 and R-OUT-020 (a failure is an error
record, and a terminal also gets one `Error:` line), R-STATE-036 and OQ-06 (the exit status is the shared table's code
for the reason; `help exit-codes`), R-FLEET-077 to R-FLEET-093 and OQ-05 (synonyms, switches in any position, a
repaired mistake is a note, an unrepairable one a retryable refusal), R-SEND-016 (`--from`, `--sender`, `--name`),
BR-02 (`check` strips an unknown switch; a changing command refuses it).
"""

import io
import unittest
from unittest import mock

from agent_fleet_lib import yaml_subset
from herdr_lib import cli

from .support import HerdrCase, agent


class Tty(io.StringIO):
    """A standard error that is a terminal."""

    def isatty(self):
        """Say it is one."""
        return True


class CliCase(HerdrCase):
    """Run the command line against the fake herdr."""

    def setUp(self):
        super().setUp()
        self.err = ""

    def call(self, *argv, stderr=None):
        """Return the document and exit status of one call."""
        out, err = io.StringIO(), stderr or io.StringIO()
        status = cli.main(list(argv), out, err, context=self.ctx)
        self.err = err.getvalue()
        return yaml_subset.loads(out.getvalue()), status


class HelpTests(CliCase):
    """Help."""

    def test_help_lists_every_command_and_one_command_shows_its_switches(self):
        document, status = self.call("--help")
        self.assertEqual((status, [c["command"] for c in document["commands"]]),
                         (0, ["check", "prompt", "run", "deliver", "pending"]))
        document, _ = self.call("prompt", "--help")
        self.assertEqual(document["command"], "prompt")
        self.assertIn("--from", [item["switch"] for item in document["switches"]])
        self.assertEqual(document["positionals"], ["target", "stdin"])

    def test_help_exit_codes_prints_the_shared_table_or_one_row(self):
        document, status = self.call("help", "exit-codes")
        self.assertEqual(status, 0)
        self.assertIn("refused_retryable", str(document))
        self.assertIn("14", str(self.call("help", "exit-codes", "target_not_ready")[0]))

    def test_no_command_is_a_usage_error_with_exit_2(self):
        document, status = self.call()
        self.assertEqual((status, document["error"]["code"]), (2, "usage"))


class ParseTests(CliCase):
    """Repair and tolerance."""

    def test_synonyms_and_switches_in_any_position_reach_the_command(self):
        document, status = self.call("--sender", "captain@demo", "prompt", "worker", "--message",
                                     "Please review the change carefully.", "--timeout", "0")
        self.assertEqual((status, document["outcome"]), (0, "sent"))
        self.assertIn("captain@demo", self.herdr.sent[0][3])

    def test_a_repaired_mistake_is_a_note_in_the_document(self):
        document, _ = self.call("PROMPT", "worker", "--Text", "Please review the change carefully.",
                                "--from", "captain@demo")
        self.assertEqual(document["outcome"], "sent")
        self.assertTrue(document["notes"])

    def test_expect_tui_has_kind_and_expect_kind_as_synonyms_that_repair_with_a_note(self):
        for switch in ("--expect-tui", "--expect-kind", "--kind"):
            document, status = self.call("check", "worker", switch, "claude")
            self.assertEqual((status, document["result"]), (0, "ready"), switch)
        document, status = self.call("check", "worker", "--expect-kind", "codex")
        self.assertEqual((status, document["reason"]), (1, "wrong_kind"))
        self.assertTrue(document["notes"])

    def test_an_infinite_wait_is_a_usage_error_not_an_internal_error(self):
        document, status = self.call("check", "worker", "--wait", "inf")
        self.assertEqual((status, document["error"]["code"]), (2, "usage"))

    def test_a_dash_reads_the_message_from_standard_input(self):
        self.ctx.stdin = io.StringIO("Please review the change carefully.\n")
        document, _ = self.call("prompt", "worker", "-", "--from", "captain@demo")
        self.assertEqual(document["outcome"], "sent")

    def test_a_changing_command_refuses_an_unknown_switch_and_check_strips_it(self):
        document, status = self.call("prompt", "worker", "hello there my friend", "--bogus", "1")
        self.assertEqual((status, document["error"]["code"]), (2, "unknown_switch"))
        self.assertEqual(self.herdr.sent, [])
        document, status = self.call("check", "worker", "--bogus", "1")
        self.assertEqual((status, document["result"]), (0, "ready"))
        self.assertTrue(document["notes"])

    def test_a_pane_that_is_not_there_exits_with_the_shared_code_and_the_error_line_on_a_terminal(self):
        err = Tty()
        document, status = self.call("check", "nobody", stderr=err)
        self.assertEqual((status, document["reason"]), (1, "target_missing"))
        self.assertTrue(self.err.startswith("Error: "))
        self.assertIn("exit 1 (target_missing)", self.err)

    def test_no_error_line_without_a_terminal(self):
        self.call("check", "nobody")
        self.assertEqual(self.err, "")

    def test_a_busy_target_exits_10_and_a_blocked_one_14(self):
        self.set_screen("claude_typed.ansi")
        self.assertEqual(self.call("check", "worker")[1], 10)
        self.herdr.agents = [agent(status="blocked")]
        self.assertEqual(self.call("check", "worker")[1], 14)


class PendingTests(CliCase):
    """pending list and pending drop."""

    def test_list_takes_an_optional_target_after_the_word_and_drop_takes_ids(self):
        self.call("prompt", "worker", "Please review the change carefully.", "--from", "captain@demo", "--wait", "0")
        document, status = self.call("pending", "list", "worker")
        self.assertEqual((status, document["result"]), (0, "listed"))
        self.assertEqual(self.call("PENDING", "LIST")[0]["result"], "listed")
        document, status = self.call("pending", "drop", "nope")
        self.assertEqual((status, document["not_found"]), (10, ["nope"]))

    def test_a_target_switch_wins_over_a_positional_one(self):
        document, _ = self.call("pending", "list", "--target", "worker", "extra")
        self.assertEqual(document["result"], "listed")

    def test_another_action_is_an_unrecognized_input_with_the_candidates(self):
        document, status = self.call("pending", "purge")
        self.assertEqual((status, document["error"]["code"]), (10, "input_unrecognized"))
        self.assertEqual(document["error"]["candidates"], ["list", "drop"])
        self.assertEqual(self.call("pending")[1], 10)


class MainTests(unittest.TestCase):
    """main with the process's own context."""

    def test_a_real_context_reads_the_environment_and_working_folder(self):
        context = cli.make_context(io.StringIO("x"))
        self.assertEqual(context.stdin.read(), "x")
        self.assertIsNotNone(context.runner)

    def test_without_an_argument_list_the_process_arguments_are_used(self):
        out = io.StringIO()
        with mock.patch.object(cli.sys, "argv", ["herdr_send.py"]):
            self.assertEqual(cli.main(None, out, io.StringIO()), 2)
        with mock.patch.object(cli.sys, "argv", ["herdr_send.py", "--help"]), \
                mock.patch.object(cli, "make_context", return_value=None):
            self.assertEqual(cli.main(None, io.StringIO(), io.StringIO()), 0)


if __name__ == "__main__":
    unittest.main()
