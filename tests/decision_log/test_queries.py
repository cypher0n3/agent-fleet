"""Tests of `list`, `show`, `check`, and `export`.

Cites R-FLEET-011, R-FLEET-121 (since and until), R-FLEET-244 and R-KEEP-003 (search), R-FLEET-178 to R-FLEET-181
(short lists, `--all`, the summary field), R-OUT-004, R-OUT-005, R-STATE-025, R-STATE-052 (due, computed on read),
OQ-07 (check reads interim as open, hides deferred until due, and signals a stale one), R-STATE-036 (the exit
reason), R-FLEET-074 (sessions, citations, export).
"""

from .support import LogCase


class ListTests(LogCase):
    """What `list` shows and hides."""

    def setUp(self):
        super().setUp()
        self.init()
        self.decision("First?")
        self.decision("Second?")
        self.question("Third?", "--session", "S")

    def letters(self, *argv):
        """Return the letters a list command prints, in order."""
        return [item["letter"] for item in self.ok("list", *argv).doc["items"]]

    def test_the_default_shows_open_and_interim_cards_only(self):
        self.ok("interim", "B", "--option", "A", "--reason", "r")
        self.ok("defer", "A", "--until", "1d")
        self.assertEqual(self.letters(), ["B", "C"])
        self.answer("C")
        self.assertEqual(self.letters(), ["B"])

    def test_a_deferred_card_returns_when_due_with_due_true(self):
        self.ok("defer", "A", "--until", "1d")
        self.tick(days=2)
        run = self.ok("list")
        self.assertEqual([(item["letter"], item.get("due")) for item in run.doc["items"]],
                         [("A", True), ("B", None), ("C", None)])
        self.assertEqual(self.letters("--due"), ["A"])
        self.assertEqual(self.letters("--status", "deferred"), ["A"])

    def test_status_filters_are_folded_and_all_matches_every_status(self):
        self.answer("A")
        self.assertEqual(self.letters("--status", "Answered"), ["A"])
        self.assertEqual(self.letters("--status", "answered", "--status", "open"), ["A", "B", "C"])
        self.assertEqual(self.letters("--status", "all"), ["A", "B", "C"])
        self.assertEqual(self.run_log("list", "--status", "gone").error["code"], "input_unrecognized")

    def test_filters(self):
        self.answer("A", "--option", "A", "--operator")
        self.assertEqual(self.letters("--type", "QUESTION"), ["C"])
        self.assertEqual(self.letters("--session", "S"), ["C"])
        self.assertEqual(self.letters("--ruling", "alpha:1"), ["A"])
        self.assertEqual(self.letters("--ruling", "1"), ["A"])
        self.ok("add", "Keyed?", "--option", "x", "--option", "y", "--recommend", "A", "--reason", "r", "--key", "kk")
        self.assertEqual(self.letters("--key", "kk"), ["D"])

    def test_search_uses_the_shared_matcher(self):
        self.answer("A", "--note", "Postgres is fine")
        self.assertEqual(self.letters("--status", "all", "--search", "postgres"), ["A", "B"])
        self.assertEqual(self.letters("--status", "answered", "--search", "fine"), ["A"])
        self.assertEqual(self.letters("--search", "Second"), ["B"])
        self.assertEqual(self.letters("-F", "-e", "ctx", "-e", "Second"), ["B", "C"])
        self.assertEqual(self.letters("--search", "Second", "-v"), ["C"])

    def test_since_and_until_use_the_time_a_card_changed(self):
        self.tick(days=3)
        self.answer("A")
        self.assertEqual(self.letters("--status", "all", "--since", "1d"), ["A"])
        self.assertEqual(self.letters("--status", "all", "--until", "2026-12-28"), ["B", "C"])
        self.assertEqual(self.letters("--status", "all", "--since", "2026-12-27", "--until", "2026-12-27"),
                         ["B", "C"])
        self.assertEqual(self.run_log("list", "--since", "later").error["code"], "time_invalid")

    def test_the_summary_fields(self):
        self.answer("A", "--operator", "--option", "A")
        self.ok("archive", "A")
        self.ok("add", "Old?", "--option", "x", "--option", "y", "--recommend", "A", "--reason", "r",
                "--at", "2026-12-01")
        items = {item["letter"]: item for item in self.ok("list", "--status", "all").doc["items"]}
        self.assertEqual((items["A"]["quote"], items["A"]["ruling"]), ("yes", 1))
        self.assertIn("archived_at", items["A"])
        self.assertEqual((items["C"]["session"], items["C"]["ask"], items["C"]["owner"]), ("S", "Q1", "operator@alpha"))
        self.assertTrue(items["D"]["historical"])
        self.assertEqual(items["D"]["changed_at"], "2026-12-01T00:00:00-05:00")

    def test_subquestions_are_nested_under_a_listed_parent(self):
        self.question("Sub", "--parent", "C")
        doc = self.ok("list", "--session", "S").doc
        self.assertEqual([item["letter"] for item in doc["items"]], ["C"])
        self.assertEqual([sub["letter"] for sub in doc["items"][0]["subquestions"]], ["D"])
        self.assertEqual(self.letters("--status", "open"), ["A", "B", "C"])

    def test_session_cards_are_in_ask_order(self):
        self.question("Sub", "--parent", "C")
        self.question("Next", "--session", "S")
        self.assertEqual(self.letters("--session", "S"), ["C", "E"])

    def test_a_long_list_is_cut_at_20_and_says_so_unless_all_is_given(self):
        for number in range(22):
            self.question(f"More {number}")
        doc = self.ok("list").doc
        self.assertEqual((len(doc["items"]), doc["truncated"]["shown"], doc["truncated"]["total"]), (20, 20, 25))
        self.assertEqual(doc["truncated"]["rerun"][-1], "--all")
        self.assertEqual(doc["summary"]["matched"], 25)
        self.assertNotIn("truncated", self.ok("list", "--full").doc)
        self.assertEqual(len(self.ok("list", "--all").doc["items"]), 25)

    def test_the_log_is_named_and_the_file_is_left_alone(self):
        before = self.path.read_text(encoding="utf-8")
        doc = self.ok("list").doc
        self.assertEqual((doc["file"], doc["log"]), (str(self.path), "alpha"))
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)


class ShowTests(LogCase):
    """Showing one card."""

    def setUp(self):
        super().setUp()
        self.init()
        self.decision()
        self.answer("A", "--option", "A")
        self.decision("Deferred?")
        self.ok("defer", "B", "--until", "1d")

    def test_by_letter_citation_and_ruling(self):
        for argv in (["A"], ["alpha:a"], ["alpha:1"], ["1"], ["--ruling", "1"]):
            with self.subTest(argv=argv):
                self.assertEqual(self.ok("show", *argv).doc["card"]["letter"], "A")

    def test_a_due_card_says_so(self):
        self.assertNotIn("due", self.ok("show", "B").doc["card"])
        self.tick(days=2)
        self.assertTrue(self.ok("show", "B").doc["card"]["due"])

    def test_errors(self):
        self.assertEqual(self.run_log("show", "Z").error["code"], "card_unknown")
        self.assertEqual(self.run_log("show", "--ruling", "9").error["code"], "input_invalid")
        self.assertEqual(self.run_log("show").error["code"], "input_invalid")
        self.assertEqual(self.run_log("show", "beta:A").error["code"], "log_mismatch")


class CheckTests(LogCase):
    """The result and exit of `check`."""

    def setUp(self):
        super().setUp()
        self.init()
        self.decision()

    def check(self, *given):
        """Run check on a letter (the first argument, A by default) without requiring success."""
        letter, extra = (given[0], given[1:]) if given else ("A", ())
        return self.run_log("check", letter, *extra)

    def test_open_interim_and_a_deferred_card_not_yet_due_exit_zero(self):
        run = self.check()
        self.assertEqual((run.status, run.doc["check"]["result"], run.doc["exit"]), (0, "open", "success"))
        self.ok("interim", "A", "--option", "A", "--reason", "r")
        run = self.check()
        self.assertEqual((run.status, run.doc["check"]["status"], run.doc["check"]["result"]), (0, "interim", "open"))
        self.decision("Two?")
        self.ok("defer", "B", "--until", "1d")
        run = self.check("B")
        self.assertEqual((run.status, run.doc["check"]["result"]), (0, "deferred"))

    def test_a_deferred_card_past_its_time_is_open_and_exits_nonzero(self):
        self.ok("defer", "A", "--until", "1d")
        self.tick(days=1, minutes=1)
        run = self.check()
        verdict = run.doc["check"]
        self.assertEqual((run.status, verdict["result"], verdict["attention"]), (10, "open", "deferred_due"))
        self.assertEqual(run.doc["exit"], "refused_retryable")

    def test_an_interim_card_older_than_the_age_exits_nonzero(self):
        self.ok("interim", "A", "--option", "A", "--reason", "r")
        self.tick(seconds=604800)
        self.assertEqual(self.check().status, 0)
        self.tick(seconds=1)
        run = self.check()
        self.assertEqual((run.status, run.doc["check"]["attention"]), (10, "interim_aged"))
        self.assertEqual(self.check("A", "--interim-max-age", "10000000").status, 0)
        self.assertEqual(self.check("A", "--interim-max-age", "5").status, 10)
        self.env["DECISION_LOG_INTERIM_MAX_AGE_SECONDS"] = "10000000"
        self.assertEqual(self.check().status, 0)

    def test_answered_closed_and_missing_are_told_apart(self):
        self.decision("Two?")
        self.decision("Three?")
        self.answer("A", "--option", "A")
        self.ok("close", "B", "--reason", "x")
        results = {letter: self.check(letter) for letter in ("A", "B", "Z")}
        self.assertEqual({letter: run.doc["check"]["result"] for letter, run in results.items()},
                         {"A": "answered", "B": "closed_without_answer", "Z": "missing"})
        self.assertEqual({run.status for run in results.values()}, {10})
        self.assertEqual((results["Z"].doc["check"]["exists"], results["Z"].doc["check"]["status"]), (False, None))
        self.assertNotIn("attention", results["A"].doc["check"])

    def test_a_failed_check_is_an_error_and_not_a_missing_card(self):
        self.path.unlink()
        run = self.check()
        self.assertEqual((run.status, run.error["code"]), (10, "file_missing"))
        self.assertNotIn("check", run.doc)


class ExportTests(LogCase):
    """The Markdown export of a session."""

    def setUp(self):
        super().setUp()
        self.init()
        self.ok("add", "Which one? It matters.", "--type", "question", "--owner", "operator", "--context",
                "Some context. More.", "--session", "S", "--option", "x", "--option", "y", "--recommend", "A",
                "--reason", "Because. Really.")
        self.ok("add", "Sub?", "--type", "question", "--owner", "operator", "--context", "c", "--parent", "A")
        self.ok("add", "Next?", "--type", "question", "--owner", "operator", "--context", "c", "--session", "S",
                "--follows", "A")

    def test_the_section_title_intro_headings_and_lists(self):
        self.answer("A", "--option", "A", "--operator", "--by", "operator", "--note", "Fine. Done.")
        self.ok("close", "B", "--reason", "Not needed.")
        text = self.run_log("export", "--session", "S").out
        lines = text.splitlines()
        self.assertEqual(lines[0], "## Resolved Questions")
        self.assertEqual(lines[2], "The questions of session `S` in decision log `alpha`, in the order they were "
                                   "asked.")
        headings = [line for line in lines if line.startswith("#")]
        self.assertEqual(headings, ["## Resolved Questions", "### Q1", "#### Q1a", "### Q2"])
        for expected in ("- Card: alpha:A", "- Follows: alpha:A", "  - A: x (recommended)", "  - B: y",
                         "- Recommendation reason: Because.", "  Really.", "- Answer:", "  - Ruling: 1",
                         "  - Answered by: operator@alpha", "  - Note: Fine.",
                         "    Done.", "- Closed: Not needed.", "- Context: Some context.", "  More."):
            with self.subTest(expected=expected):
                self.assertIn(expected, lines)
        self.assertNotIn("|", text)
        self.assertTrue(text.endswith("\n") and not text.endswith("\n\n"))

    def test_an_interim_ruling_is_printed(self):
        self.ok("interim", "A", "--option", "B", "--reason", "go on")
        self.assertIn("- Interim ruling: B, go on", self.run_log("export", "--session", "S").out.splitlines())

    def test_a_session_with_no_cards_is_an_error_listing_the_sessions(self):
        run = self.run_log("export", "--session", "nope")
        self.assertEqual((run.error["code"], run.error["candidates"]), ("input_invalid", ["S"]))
