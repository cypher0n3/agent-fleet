"""Tests of the tolerant command line.

Cites R-FLEET-077 through R-FLEET-093 (repairs as notes, synonyms, folded choices, switches in any position),
R-FLEET-151 through R-FLEET-156 (command input, the stdin wait, batches that check every operation first),
owner ruling OQ-05, R-OUT-011.
"""

import io
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from agent_fleet_lib import input_repair as ir
from agent_fleet_lib import yaml_subset
from agent_fleet_lib import tolerant_cli as tc
from agent_fleet_lib.errors import FleetError

KINDS = ("question", "finding")
ADD = tc.Command(
    ir.CommandSpec("add", (ir.Field("kind", allowed=KINDS, required=True), ir.Field("title"),
                           ir.Field("evidence_where"), ir.Field("tag"), ir.Field("force")),
                   synonyms={"type": "kind"}),
    flags=frozenset({"force"}), lists=frozenset({"tag"}), positionals=("title",))
DONE = tc.Command(ir.CommandSpec("done", (ir.Field("task_id", required=True),), synonyms={"id": "task_id"}),
                  positionals=("task_id",))
CLI = tc.Cli((ADD, DONE))
SINGLE = tc.Cli((tc.Command(ir.CommandSpec("", (ir.Field("file"), ir.Field("name"))), positionals=()),))
WORDS = tc.Cli((tc.Command(ir.CommandSpec("", (ir.Field("name"), ir.Field("tag"))), lists=frozenset({"tag"}),
                           positionals=("name", "tag")),))


LOG = tc.Command(
    ir.CommandSpec("log", (ir.Field("entry", required=True), ir.Field("file"), ir.Field("force"),
                           ir.Field("tag"), ir.Field("mode", allowed=("full", "short"), default="full"),
                           ir.Field("sort")), changes=True),
    flags=frozenset({"force"}), lists=frozenset({"tag"}), positionals=("entry",),
    short={"e": "entry", "F": "force", "f": "file", "t": "tag", "m": "mode", "S": "sort", "s": "sort"},
    summary="Append a log entry.")
SHOW = tc.Command(ir.CommandSpec("show", (ir.Field("file"),)), short={"f": "file"}, summary="Show a file.")
SHORTS = tc.Cli((LOG, SHOW))


class Stream(io.StringIO):
    """A text stream that says whether it is a terminal."""

    def __init__(self, text="", tty=False):
        super().__init__(text)
        self.tty = tty

    def isatty(self):
        return self.tty


def steps(parsed):
    """Return the step tokens of the notes of a parsed operation."""
    return [n["step"] for n in parsed.notes]


class ShortSwitchTests(unittest.TestCase):
    """One-letter switches keep their case, and a command declares them per field."""

    def test_short_switches_read_as_their_fields(self):
        parsed = tc.parse(SHORTS, ["log", "-e", "did it", "-F", "-t", "a", "-t=b", "-m", "short", "-f", "x.yaml"])
        self.assertEqual(parsed.arguments, {"entry": "did it", "force": True, "tag": ["a", "b"], "mode": "short",
                                            "file": "x.yaml"})

    def test_case_is_kept_so_two_letters_are_two_switches(self):
        self.assertEqual(tc.parse(SHORTS, ["log", "-e", "x", "-S", "a"]).arguments["sort"], "a")
        self.assertEqual(tc.parse(SHORTS, ["log", "-e", "x", "-s", "b"]).arguments["sort"], "b")
        with self.assertRaises(FleetError) as caught:
            tc.parse(SHORTS, ["log", "-e", "x", "-S", "a", "-s", "b"])
        self.assertIn("two values", caught.exception.message)

    def test_a_short_switch_may_stand_anywhere_and_a_flag_takes_no_value(self):
        parsed = tc.parse(SHORTS, ["-F", "-e", "x", "log"])
        self.assertEqual(parsed.arguments, {"force": True, "entry": "x", "mode": "full"})
        self.assertEqual(tc.parse(SHORTS, ["log", "-F=false", "-e", "x"]).arguments["force"], False)

    def test_an_undeclared_or_wrong_case_letter_is_an_unknown_switch(self):
        with self.assertRaises(FleetError) as caught:
            tc.parse(SHORTS, ["log", "-e", "x", "-E", "y"])
        self.assertEqual((caught.exception.code, caught.exception.subject), ("unknown_switch", "-E"))
        shown = tc.parse(SHORTS, ["show", "-f", "a", "-z", "1"])
        self.assertEqual(shown.arguments, {"file": "a"})
        self.assertEqual([n["step"] for n in shown.notes], ["unknown_key_stripped"])

    def test_negative_numbers_and_longer_dash_words_are_not_short_switches(self):
        parsed = tc.parse(SHORTS, ["log", "--entry", "-5"])
        self.assertEqual(parsed.arguments, {"entry": "-5", "mode": "full"})
        with self.assertRaises(FleetError):
            tc.parse(SHORTS, ["log", "-ef", "x"])

    def test_short_switches_override_a_document_and_do_not_name_the_document(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ops.yaml"
            path.write_text("log:\n  entry: from file\n  mode: full\n")
            for argv in ([str(path), "-m", "short"], ["-m", "short", str(path)], [str(path), "-F"]):
                resolved = tc.resolve(SHORTS, argv, Stream(""), {tc.WAIT_VARIABLE: "1"}, Path(folder))
                self.assertEqual(resolved.operations[0].arguments["entry"], "from file")
            self.assertEqual(resolved.operations[0].arguments["force"], True)

    def test_declarations_are_checked(self):
        for short in ({"ee": "entry"}, {"1": "entry"}, {"e": "nothing"}):
            with self.subTest(short=short), self.assertRaises(ValueError):
                tc.Command(ir.CommandSpec("c", (ir.Field("entry"),)), short=short)


class CommandRulesTests(unittest.TestCase):
    """A switch is read by the rules of the command it belongs to, and a dash-letter word is never a positional."""

    SEE = tc.Command(ir.CommandSpec("see", (ir.Field("id"), ir.Field("number"))), short={"n": "number"},
                     positionals=("id",))
    NEW = tc.Command(ir.CommandSpec("new", (ir.Field("names"), ir.Field("fresh", default=False),
                                            ir.Field("dry", default=False), ir.Field("note")), changes=True),
                     flags=frozenset({"fresh", "dry"}), lists=frozenset({"names"}), positionals=("names",),
                     short={"n": "fresh", "d": "dry", "m": "note"})
    CLI = tc.Cli((SEE, NEW))

    def test_a_letter_shared_by_two_commands_follows_the_named_command(self):
        self.assertEqual(tc.parse(self.CLI, ["see", "-n", "5"]).arguments, {"number": "5"})
        self.assertEqual(tc.parse(self.CLI, ["see", "-n", "5", "x"]).arguments, {"number": "5", "id": "x"})
        self.assertEqual(tc.parse(self.CLI, ["-n", "new", "bob"]).arguments["fresh"], True)
        self.assertEqual(tc.parse(self.CLI, ["new", "-n", "bob"]).arguments["names"], ["bob"])

    def test_bundled_bare_letters_are_each_a_switch(self):
        parsed = tc.parse(self.CLI, ["new", "-dn", "bob"])
        self.assertEqual((parsed.arguments["dry"], parsed.arguments["fresh"], parsed.arguments["names"]),
                         (True, True, ["bob"]))

    def test_an_attached_value_or_a_bundle_with_a_valued_letter_is_refused_on_a_changing_command(self):
        for argv in (["new", "-dVALUE", "bob"], ["new", "-dm", "bob"], ["new", "-zz", "bob"]):
            with self.subTest(argv=argv), self.assertRaises(FleetError) as caught:
                tc.parse(self.CLI, argv)
            self.assertEqual(caught.exception.code, "unknown_switch")

    def test_an_attached_value_of_a_declared_valued_switch_is_read_as_that_switch(self):
        parsed = tc.parse(self.CLI, ["new", "-mhello", "bob"])
        self.assertEqual((parsed.arguments["note"], parsed.arguments["names"]), ("hello", ["bob"]))
        folds = [n for n in parsed.notes if n["step"] == "separator_fold"]
        self.assertEqual((folds[0]["from"], folds[0]["to"]), ("-mhello", "-m hello"))
        self.assertEqual(tc.parse(self.CLI, ["see", "-n5", "x"]).arguments, {"number": "5", "id": "x"})

    def test_a_one_edit_switch_name_is_refused_with_the_close_names(self):
        with self.assertRaises(FleetError) as caught:
            tc.parse(self.CLI, ["new", "--fresch", "bob"])
        self.assertEqual((caught.exception.code, "fresh" in caught.exception.candidates), ("unknown_switch", True))

    def test_an_attached_value_is_stripped_with_a_note_on_a_read_only_command(self):
        parsed = tc.parse(self.CLI, ["see", "-zzz", "x"])
        self.assertEqual(parsed.arguments, {"id": "x"})
        self.assertEqual([(n["step"], n["switch"]) for n in parsed.notes], [("unknown_key_stripped", "-zzz")])

    def test_a_batch_checks_each_operation_by_its_own_command(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ops.yaml"
            path.write_text("- see:\n    id: a\n- new:\n    names: [b]\n")
            resolved = tc.resolve(self.CLI, [str(path), "-n"], Stream(""), {tc.WAIT_VARIABLE: "1"}, Path(folder))
            self.assertEqual([op.command for op in resolved.operations], ["see", "new"])


class HelpTests(unittest.TestCase):
    """The shared `--help`."""

    def test_the_tool_help_lists_the_commands(self):
        document = tc.help_document(SHORTS, ["--help"])
        self.assertEqual([c["command"] for c in document["commands"]], ["log", "show"])
        self.assertEqual(document["commands"][0]["summary"], "Append a log entry.")
        self.assertIn("COMMAND --help", document["help"])

    def test_a_command_help_lists_its_switches_as_yaml(self):
        document = tc.help_document(SHORTS, ["log", "--help"])
        self.assertEqual(tc.help_document(SHORTS, ["--help", "LOG"]), document)
        switches = {item["switch"]: item for item in document["switches"]}
        self.assertEqual(switches["--entry"], {"switch": "--entry", "short": "-e", "takes": "a value",
                                               "required": True})
        self.assertEqual(switches["--force"]["takes"], "nothing")
        self.assertEqual(switches["--tag"]["takes"], "a value, repeatable")
        self.assertEqual((switches["--mode"]["allowed"], switches["--mode"]["default"]), (["full", "short"], "full"))
        self.assertEqual(document["positionals"], ["entry"])
        self.assertEqual(yaml_subset.loads(yaml_subset.dumps(document)), document)

    def test_the_help_of_a_tool_without_subcommands_is_its_one_command(self):
        document = tc.help_document(SINGLE, ["--help"])
        self.assertEqual([item["switch"] for item in document["switches"]], ["--file", "--name"])
        self.assertNotIn("positionals", document)

    def test_a_call_without_help_has_none_and_an_unknown_command_is_refused(self):
        self.assertIsNone(tc.help_document(SHORTS, ["log"]))
        with self.assertRaises(FleetError) as caught:
            tc.help_document(SHORTS, ["nope", "--help"])
        self.assertEqual(caught.exception.candidates, ["log", "show"])

    def test_resolve_returns_the_help_instead_of_operations(self):
        resolved = tc.resolve(SHORTS, ["show", "--help"], Stream(""), {}, None)
        self.assertEqual((resolved.operations, resolved.help["command"]), ([], "show"))

    def test_help_after_the_double_dash_is_a_value(self):
        self.assertIsNone(tc.help_document(SHORTS, ["log", "--", "--help"]))
        self.assertIsNotNone(tc.help_document(SHORTS, ["log", "--help", "--", "x"]))
        resolved = tc.resolve(SHORTS, ["log", "--", "--help"], Stream(""), {}, None)
        self.assertIsNone(resolved.help)


class ParseTests(unittest.TestCase):
    """Command line parsing."""

    def test_canonical_command_line_has_no_notes(self):
        parsed = tc.parse(CLI, ["add", "--kind", "question", "--evidence-where=here", "Title"])
        self.assertEqual(parsed.arguments, {"kind": "question", "evidence_where": "here", "title": "Title"})
        self.assertEqual(parsed.notes, [])

    def test_synonym_folded_choice_and_any_position(self):
        parsed = tc.parse(CLI, ["--TYPE", "Question", "add", "T", "--tag", "a", "--tag", "b"])
        self.assertEqual(parsed.arguments["kind"], "question")
        self.assertEqual(parsed.arguments["tag"], ["a", "b"])
        self.assertEqual(steps(parsed), ["key_synonym", "case_fold"])

    def test_command_name_is_folded_with_a_note(self):
        parsed = tc.parse(CLI, ["ADD", "--kind", "finding"])
        self.assertEqual(parsed.notes[0]["step"], "case_fold")
        self.assertEqual(parsed.notes[0]["to"], "add")
        parsed = tc.parse(CLI, ["Add", "--kind", "finding"])
        self.assertEqual(parsed.command, "add")

    def test_command_with_separator_fold(self):
        cli = tc.Cli((tc.Command(ir.CommandSpec("set_up", (ir.Field("x"),))),))
        self.assertEqual(steps(tc.parse(cli, ["set-up"])), ["separator_fold"])
        self.assertEqual(tc.parse(cli, ["set_up"]).notes, [])

    def test_flags(self):
        self.assertIs(tc.parse(CLI, ["add", "--kind", "finding", "--force"]).arguments["force"], True)
        self.assertIs(tc.parse(CLI, ["add", "--kind", "finding", "--force=FALSE"]).arguments["force"], False)
        with self.assertRaises(FleetError) as caught:
            tc.parse(CLI, ["add", "--kind", "finding", "--force=maybe"])
        self.assertEqual(caught.exception.candidates, ["true", "false"])

    def test_repeated_switch(self):
        parsed = tc.parse(CLI, ["add", "--kind", "finding", "--title", "a", "--title", "a"])
        self.assertEqual(steps(parsed), ["repeat_collapsed"])
        with self.assertRaises(FleetError) as caught:
            tc.parse(CLI, ["add", "--kind", "finding", "--title", "a", "--title", "b"])
        self.assertEqual(caught.exception.details["conflict"], ["a", "b"])

    def test_the_canonical_switch_beats_its_synonym(self):
        parsed = tc.parse(CLI, ["add", "--kind", "finding", "--type", "question"])
        self.assertEqual(parsed.arguments["kind"], "finding")
        self.assertEqual([n["code"] for n in parsed.notes], ["repaired", "dropped"])

    def test_missing_value_and_double_dash(self):
        parsed = tc.parse(CLI, ["add", "--kind", "finding", "--title"])
        self.assertEqual(steps(parsed), ["null_stripped"])
        parsed = tc.parse(CLI, ["add", "--kind", "finding", "--", "--odd title"])
        self.assertEqual(parsed.arguments["title"], "--odd title")
        parsed = tc.parse(CLI, ["add", "--kind", "finding", "--title", "-1"])
        self.assertEqual(parsed.arguments["title"], "-1")

    def test_errors_name_candidates(self):
        for argv, subject in ((["--kind", "finding"], "command"), (["nope"], "command"),
                              (["add", "--kind", "finding", "one", "two"], "arguments"),
                              (["add", "--kind", "bogus"], "kind")):
            with self.subTest(argv=argv), self.assertRaises(FleetError) as caught:
                tc.parse(CLI, argv)
            self.assertEqual(caught.exception.code, "input_unrecognized")
            self.assertEqual(caught.exception.subject, subject)
            self.assertTrue(caught.exception.retryable)

    def test_unknown_switch_is_dropped(self):
        parsed = tc.parse(CLI, ["add", "--kind", "finding", "--evid", "x"])
        self.assertEqual(steps(parsed), ["unknown_key_stripped"])

    def test_tool_without_subcommands_and_list_positionals(self):
        self.assertEqual(tc.parse(SINGLE, ["--file", "f"]).arguments, {"file": "f"})
        parsed = tc.parse(WORDS, ["n", "a", "b", "c"])
        self.assertEqual(parsed.arguments, {"name": "n", "tag": ["a", "b", "c"]})
        self.assertEqual(tc.parse(WORDS, ["n"]).arguments, {"name": "n"})

    def test_command_declaration_is_checked(self):
        with self.assertRaises(ValueError):
            tc.Command(ir.CommandSpec("x", (ir.Field("a"),)), flags=frozenset({"b"}))

    def test_cli_names(self):
        self.assertEqual(CLI.names(), ["add", "done"])
        self.assertFalse(CLI.implicit)
        self.assertTrue(SINGLE.implicit)


class PlanTests(unittest.TestCase):
    """Documents and batches."""

    def test_document_with_commands_and_overrides(self):
        document = [{"add": {"type": "Finding", "title": "A", "tag": ["x", "y"]}}, {"DONE": {"id": "t-1"}}]
        operations = tc.plan(CLI, document)
        self.assertEqual(operations[0].arguments, {"kind": "finding", "title": "A", "tag": ["x", "y"]})
        self.assertEqual(operations[1].arguments, {"task_id": "t-1"})
        line = tc.parse(CLI, ["add", "--kind", "question"])
        operations = tc.plan(CLI, {"title": "B", "kind": "finding"}, line)
        self.assertEqual(operations[0].arguments, {"title": "B", "kind": "question"})

    def test_mapping_with_several_commands_and_null_options(self):
        operations = tc.plan(CLI, {"add": {"kind": "finding"}, "done": {"id": "t"}})
        self.assertEqual([o.command for o in operations], ["add", "done"])
        with self.assertRaises(FleetError):
            tc.plan(CLI, {"done": None})

    def test_tool_without_subcommands(self):
        self.assertEqual(tc.plan(SINGLE, [{"file": "a"}, {"name": "b"}])[1].arguments, {"name": "b"})

    def test_problems_are_all_reported(self):
        document = [{"add": {"kind": "bogus"}}, {"done": {}}, {"add": {"kind": "finding", "title": {"a": 1}}},
                    {"done": {"task_id": ["x", {"y": 1}]}}]
        with self.assertRaises(FleetError) as caught:
            tc.plan(CLI, document)
        problems = caught.exception.details["problems"]
        self.assertEqual([p["op"] for p in problems], ["1 add", "2 done", "3 add", "4 done"])
        self.assertEqual(problems[0]["candidates"], list(KINDS))

    def test_document_shape_errors(self):
        for document in (["text"], 5, {"nope": {}}):
            with self.subTest(document=document), self.assertRaises(FleetError):
                tc.plan(CLI, document)
        with self.assertRaises(FleetError):
            tc.plan(CLI, {"add": "text"})

    def test_batch_runs_in_order_and_stops(self):
        operations = tc.plan(CLI, [{"add": {"kind": "finding"}}, {"done": {"task_id": "x"}},
                                   {"done": {"task_id": "y"}}, {"add": {"kind": "question"}}])
        seen = []

        def run(operation):
            seen.append(operation.command)
            if operation.arguments.get("task_id") == "y":
                raise FleetError("transition_refused", "no")
            return {"id": 1} if operation.command == "add" else None

        document, code = tc.run_batch(operations, run)
        self.assertEqual(code, 10)
        self.assertEqual([e["status"] for e in document["operations"]], ["done", "done", "failed", "skipped"])
        self.assertEqual(document["operations"][0]["output"], {"id": 1})
        self.assertEqual(document["operations"][2]["code"], "transition_refused")
        self.assertEqual(seen, ["add", "done", "done"])
        self.assertEqual(tc.run_batch([], run), ({"operations": []}, 0))


class WaitTests(unittest.TestCase):
    """The stdin wait and reading."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.folder))

    def test_default_environment_file_and_notes(self):
        self.assertEqual(tc.stdin_wait_seconds({}, None), (2.0, []))
        self.assertEqual(tc.stdin_wait_seconds({}, self.folder), (2.0, []))
        env = {tc.WAIT_VARIABLE: " 0 "}
        self.assertEqual(tc.stdin_wait_seconds(env, None), (0.0, []))
        (self.folder / "cli.yaml").write_text("stdin_wait_seconds: 5\n")
        self.assertEqual(tc.stdin_wait_seconds({}, self.folder), (5.0, []))
        self.assertEqual(tc.stdin_wait_seconds(env, self.folder)[0], 0.0)
        seconds, notes = tc.stdin_wait_seconds({tc.WAIT_VARIABLE: "soon"}, self.folder)
        self.assertEqual((seconds, notes[0]["code"]), (5.0, "source_ignored"))

    def test_bad_sources_are_ignored_with_notes(self):
        path = self.folder / "cli.yaml"
        for text, count in (("stdin_wait_seconds: -1\n", 1), ("stdin_wait_seconds: true\n", 1),
                            ("stdin_wait_seconds: [\n", 1), ("other: 1\n", 0), ("- a\n", 0)):
            path.write_text(text)
            seconds, notes = tc.stdin_wait_seconds({tc.WAIT_VARIABLE: "nan"}, self.folder)
            self.assertEqual((seconds, len(notes)), (2.0, count + 1), text)

    def test_read_stdin(self):
        self.assertIsNone(tc.read_stdin(Stream("x", tty=True), 0))
        self.assertEqual(tc.read_stdin(Stream("a: 1\n"), 0), "a: 1\n")
        self.assertIsNone(tc.read_stdin(Stream("  \n"), 0))
        self.assertEqual(tc.read_stdin(Stream("a"), None), "a")

    def test_read_stdin_on_a_real_pipe(self):
        read, write = os.pipe()
        with os.fdopen(read) as reader:
            self.assertIsNone(tc.read_stdin(reader, 0))
            os.write(write, b"k: v\n")
            os.close(write)
            self.assertEqual(tc.read_stdin(reader, 0), "k: v\n")

    def test_thread_fallback_when_select_cannot_watch(self):
        self.assertEqual(tc.read_in_thread(Stream("text"), 1), "text")

        class Slow(Stream):
            """A stream whose read is slow."""

            def read(self, *_):
                time.sleep(0.3)
                return "late"

        self.assertIsNone(tc.read_in_thread(Slow(), 0))
        # StringIO has no file descriptor, so `read_stdin` takes the thread path itself.
        self.assertEqual(tc.read_stdin(Stream("b: 2"), 1), "b: 2")


class ResolveTests(unittest.TestCase):
    """Where a call's operations come from."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.folder))

    def resolve(self, cli, argv, text="", tty=False, env=None):
        """Resolve argv against a stream holding text."""
        return tc.resolve(cli, argv, Stream(text, tty), env or {tc.WAIT_VARIABLE: "1"}, self.folder)

    def test_command_line_alone_never_reads_a_pipe(self):
        resolved = self.resolve(CLI, ["add", "--kind", "finding"], "add:\n  kind: question\n")
        self.assertEqual(resolved.operations[0].arguments, {"kind": "finding"})

    def test_input_file_json_and_dash(self):
        path = self.folder / "doc.json"
        path.write_text('{"add": {"kind": "finding"}}')
        self.assertEqual(self.resolve(CLI, ["--input", str(path)]).operations[0].arguments, {"kind": "finding"})
        self.assertEqual(self.resolve(CLI, [f"--input={path}"]).operations[0].command, "add")
        resolved = self.resolve(CLI, ["--input", "-"], "- add:\n    kind: question\n- done:\n    id: t\n")
        self.assertEqual(len(resolved.operations), 2)

    def test_empty_dash_falls_back_to_the_command_line(self):
        with self.assertRaises(FleetError):
            self.resolve(CLI, ["--input", "-"], "")

    def test_first_positional_document(self):
        path = self.folder / "ops.yaml"
        path.write_text("add:\n  kind: finding\n")
        self.assertEqual(self.resolve(CLI, [str(path)]).operations[0].command, "add")
        path.write_text("file: f\n")
        self.assertEqual(self.resolve(SINGLE, [str(path)]).operations[0].arguments, {"file": "f"})
        with self.assertRaises(FleetError):
            self.resolve(CLI, [str(self.folder / "missing.yaml")])
        self.assertEqual(self.resolve(WORDS, ["name"]).operations[0].arguments, {"name": "name"})
        wordy = self.folder / "w.yaml"
        wordy.write_text("name: a\n")
        self.assertEqual(self.resolve(WORDS, [str(wordy)]).operations[0].arguments, {"name": str(wordy)})

    def test_subcommand_takes_options_alone_and_line_overrides(self):
        path = self.folder / "opts.yaml"
        path.write_text("kind: finding\ntitle: From file\n")
        resolved = self.resolve(CLI, ["add", "--title", "Line", "--input", str(path)])
        self.assertEqual(resolved.operations[0].arguments, {"kind": "finding", "title": "Line"})
        resolved = self.resolve(CLI, ["add", "--input", str(path)])
        self.assertEqual(resolved.operations[0].arguments["title"], "From file")

    def test_implicit_tool_line_overrides_document(self):
        path = self.folder / "o.yaml"
        path.write_text("file: a\nname: n\n")
        resolved = self.resolve(SINGLE, ["--input", str(path), "--file", "b"])
        self.assertEqual(resolved.operations[0].arguments, {"file": "b", "name": "n"})

    def test_bare_switches_override_every_operation_of_a_document(self):
        path = self.folder / "ops.yaml"
        path.write_text("- add:\n    kind: finding\n    title: One\n- add:\n    kind: question\n")
        for argv in ([str(path), "--title", "Line"], ["--title", "Line", str(path)], [str(path), "--title=Line"],
                     ["--title", "Line", "--input", str(path)]):
            with self.subTest(argv=argv):
                resolved = self.resolve(CLI, argv)
                self.assertEqual([op.arguments["title"] for op in resolved.operations], ["Line", "Line"])
        resolved = self.resolve(CLI, [str(path), "--type", "finding"])
        self.assertEqual([op.arguments["kind"] for op in resolved.operations], ["finding", "finding"])
        self.assertEqual(self.resolve(CLI, [str(path)]).operations[1].arguments, {"kind": "question"})

    def test_the_repairs_of_bare_switches_are_noted_on_each_operation(self):
        path = self.folder / "n.yaml"
        path.write_text("- add:\n    kind: finding\n")
        notes = self.resolve(CLI, [str(path), "--TYPE", "question"]).operations[0].notes
        found = [n["step"] for n in notes]
        self.assertIn("key_synonym", found)
        read_only = tc.Cli((tc.Command(ir.CommandSpec("", (ir.Field("mode", allowed=("full", "short")),))),))
        path.write_text("mode: short\n")
        notes = self.resolve(read_only, [str(path), "--mode", "FULL", "--bogus", "1"]).operations[0].notes
        self.assertEqual(sorted(n["step"] for n in notes), ["case_fold", "unknown_key_stripped"])

    def test_only_the_positional_that_named_the_document_is_removed(self):
        path = self.folder / "w.yaml"
        path.write_text("name: a\n")
        both = tc.Cli((tc.Command(ir.CommandSpec("", (ir.Field("name"), ir.Field("mode"))), positionals=()),))
        other = self.folder / "x.yaml"
        other.write_text("name: b\n")
        self.assertEqual(self.resolve(both, ["--mode", "m", str(path)]).operations[0].arguments,
                         {"name": "a", "mode": "m"})
        self.assertEqual(self.resolve(both, [str(path), "--mode", "m"]).operations[0].arguments,
                         {"name": "a", "mode": "m"})
        resolved = self.resolve(both, ["--", str(path)])
        self.assertEqual(resolved.operations[0].arguments, {"name": "a"})

    def test_a_file_that_names_itself_is_not_followed_again(self):
        path = self.folder / "self.txt"
        path.write_text(f"{path}\n")
        with self.assertRaises(FleetError) as caught:
            tc.load_document(path.read_text(), str(path))
        self.assertEqual(caught.exception.code, "input_unrecognized")
        inner = self.folder / "in.yaml"
        inner.write_text("a: 1\n")
        self.assertEqual(tc.load_document(f"{inner}\n", "x"), {"a": 1})

    def test_piped_batch_without_input_switch(self):
        resolved = self.resolve(CLI, [], "add:\n  kind: finding\n")
        self.assertEqual(resolved.operations[0].command, "add")

    def test_pipe_with_a_path_line_and_the_wait_notes(self):
        path = self.folder / "p.yaml"
        path.write_text("done:\n  task_id: x\n")
        resolved = self.resolve(CLI, [], f"{path}\n", env={tc.WAIT_VARIABLE: "bad"})
        self.assertEqual(resolved.operations[0].arguments, {"task_id": "x"})
        self.assertEqual(resolved.notes[0]["code"], "source_ignored")

    def test_terminal_and_empty_pipe_leave_the_command_line(self):
        with self.assertRaises(FleetError) as caught:
            self.resolve(CLI, [], "add:\n  kind: finding\n", tty=True)
        self.assertEqual(caught.exception.subject, "command")
        self.assertEqual(self.resolve(SINGLE, [], "").operations[0].arguments, {})

    def test_invalid_document(self):
        with self.assertRaises(FleetError) as caught:
            self.resolve(CLI, ["--input", "-"], "a: [1, {\n")
        self.assertIn("not a valid document", caught.exception.message)
        missing = self.folder / "none.yaml"
        with self.assertRaises(FleetError) as caught:
            self.resolve(CLI, ["--input", str(missing)])
        self.assertEqual(caught.exception.code, "file_missing")

    def test_double_dash_ends_input_search(self):
        parsed = self.resolve(CLI, ["add", "--kind", "finding", "--", "--input"]).operations[0]
        self.assertEqual(parsed.arguments["title"], "--input")


if __name__ == "__main__":
    unittest.main()
