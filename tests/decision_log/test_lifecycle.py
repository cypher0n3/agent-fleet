"""Tests of the status commands: interim, defer, reopen, close, archive, and follow-up.

Cites R-STATE-023, R-STATE-024 and OQ-13 (table, no reopen of an answer, guarded supersede, history),
R-STATE-048 (interim ruling), R-STATE-050 (no silent default), R-STATE-051 (archived_at and followed_up_at),
R-STATE-052 (revisit_at), R-FLEET-011 (close by key), R-STATE-022 (open and resolved read through one
function), R-STATE-005, OQ-05.
"""

from .support import LogCase, load

states = load("states")


class InterimTests(LogCase):
    """An agent acting before an answer."""

    def setUp(self):
        super().setUp()
        self.install_agents()
        self.init()
        self.decision()

    def test_an_interim_ruling_records_option_reason_who_and_when(self):
        self.tick(minutes=5)
        run = self.ok("interim", "A", "--option", "b", "--reason", "keep moving", "--by", "coder")
        card = self.card("A")
        coder = {"name": "coder", "fleet": "alpha", "type": "coder", "kind": "claude"}
        self.assertEqual(card["status"], "interim")
        self.assertEqual(card["interim"], {"option": "B", "reason": "keep moving", "applied_by": coder,
                                           "at": "2026-12-27T10:05:00-05:00"})
        self.assertEqual(card["history"][-1], {"status": "interim", "at": "2026-12-27T10:05:00-05:00",
                                               "actor": coder})
        self.assertEqual(run.doc["status"], "interim")

    def test_interim_needs_an_option_and_a_reason_and_an_open_card(self):
        self.assertEqual(self.run_log("interim", "A", "--reason", "r").error["subject"], "--option")
        self.assertEqual(self.run_log("interim", "A", "--option", "A").error["subject"], "--reason")
        self.assertEqual(self.run_log("interim", "A", "--option", "Z", "--reason", "r").error["code"],
                         "option_unknown")
        self.ok("interim", "A", "--option", "A", "--reason", "r")
        self.assertEqual(self.run_log("interim", "A", "--option", "A", "--reason", "r").error["code"],
                         "transition_refused")

    def test_a_question_without_options_cannot_take_an_interim_ruling(self):
        self.question()
        self.assertEqual(self.run_log("interim", "B", "--option", "A", "--reason", "r").error["code"],
                         "option_unknown")


class DeferTests(LogCase):
    """Putting a card off."""

    def setUp(self):
        super().setUp()
        self.init()
        self.decision()

    def test_defer_sets_revisit_at_and_reopen_clears_it(self):
        run = self.ok("defer", "A", "--until", "7d", "--note", "later")
        self.assertEqual(run.doc["revisit_at"], "2027-01-03T10:00:00-05:00")
        card = self.card("A")
        self.assertEqual((card["status"], card["history"][-1]["note"]), ("deferred", "later"))
        self.ok("reopen", "A")
        card = self.card("A")
        self.assertEqual((card["status"], "revisit_at" in card), ("open", False))

    def test_defer_takes_a_timestamp_and_refuses_the_past(self):
        self.ok("defer", "A", "--until", "2027-02-01 09:00")
        self.assertEqual(self.card("A")["revisit_at"], "2027-02-01T09:00:00-05:00")
        self.ok("reopen", "A")
        self.assertEqual(self.run_log("defer", "A", "--until", "2026-12-01").error["switch"], "--until")
        self.assertEqual(self.run_log("defer", "A").error["subject"], "--until")

    def test_a_deferred_card_can_be_answered_and_loses_its_revisit_time(self):
        self.ok("defer", "A", "--until", "1d")
        self.answer("A")
        self.assertNotIn("revisit_at", self.card("A"))

    def test_deferring_an_interim_card_is_refused(self):
        self.ok("interim", "A", "--option", "A", "--reason", "r")
        self.assertEqual(self.run_log("defer", "A", "--until", "1d").error["code"], "transition_refused")


class FinalAnswerTests(LogCase):
    """An answered card is final; a new card supersedes it (OQ-13)."""

    def setUp(self):
        super().setUp()
        self.init()
        self.decision()
        self.answer("A", "--option", "A")

    def test_reopen_and_close_refuse_an_answered_card_and_name_the_remedy(self):
        for argv in (("reopen", "A"), ("close", "A", "--reason", "x")):
            with self.subTest(argv=argv):
                refused = self.run_log(*argv)
                self.assertEqual(refused.error["code"], "input_invalid")
                self.assertEqual(refused.error["remedies"][0]["command"], ["add", "QUESTION", "--supersedes", "A"])
        self.assertEqual(self.card("A")["status"], "answered")

    def test_a_new_card_supersedes_the_answered_one_and_links_back(self):
        self.tick(hours=1)
        self.decision("Better?", "--supersedes", "A")
        old, new = self.card("A"), self.card("B")
        self.assertEqual((old["status"], new["supersedes"]), ("superseded", ["A"]))
        self.assertEqual(old["closed"], {"note": "superseded by card B", "at": "2026-12-27T11:00:00-05:00",
                                         "superseded_by": "B"})
        self.assertEqual(old["answer"]["ruling"], 1)
        self.assertEqual([entry["status"] for entry in old["history"]], ["open", "answered", "superseded"])
        self.assertEqual(self.body()["meta"]["last_ruling"], 1)

    def test_a_card_that_is_not_answered_is_not_superseded_and_nothing_changes(self):
        self.decision("Two?")
        before = self.path.read_text(encoding="utf-8")
        run = self.run_log("add", "Three?", "--supersedes", "A", "--supersedes", "B", "--option", "x", "--option", "y",
                           "--recommend", "A", "--reason", "r")
        self.assertEqual((run.status, run.error["code"], run.error["subject"]), (10, "input_invalid", "B"))
        self.assertEqual(run.error["remedies"][0]["command"], ["close", "B", "--superseded-by", "LETTER"])
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.ok("close", "B", "--reason", "x")
        self.assertEqual(self.run_log("add", "Four?", "--supersedes", "B", "--option", "x", "--option", "y",
                                      "--recommend", "A", "--reason", "r").error["code"], "input_invalid")
        self.assertEqual(self.run_log("add", "Five?", "--supersedes", "Z", "--option", "x", "--option", "y",
                                      "--recommend", "A", "--reason", "r").error["code"], "card_unknown")
        self.assertEqual(len(self.body()["cards"]), 2)

    def test_a_card_cannot_supersede_itself(self):
        with self.assertRaises(Exception) as caught:
            load("lifecycle").supersede(self.session(), self.card("A"), "A", None)
        self.assertEqual(caught.exception.code, "input_invalid")

    def session(self):
        """Return a session on the scratch log."""
        return load("session").Session(self.path, self.env, lambda: self.now)


class CloseTests(LogCase):
    """Closing without an answer."""

    def setUp(self):
        super().setUp()
        self.init()
        self.decision()
        self.decision("Other?")

    def test_withdraw_supersede_and_duplicate(self):
        self.ok("close", "A", "--reason", "gone")
        self.assertEqual(self.card("A")["closed"], {"note": "gone", "at": "2026-12-27T10:00:00-05:00"})
        self.assertEqual(self.card("A")["status"], "withdrawn")
        self.decision("Third?")
        self.ok("close", "B", "--reason", "replaced", "--superseded-by", "c")
        self.assertEqual(self.card("B")["closed"]["superseded_by"], "C")
        self.decision("Fourth?")
        self.ok("close", "D", "--reason", "same", "--duplicate-of", "C")
        self.assertEqual((self.card("D")["status"], self.card("D")["closed"]["duplicate_of"]), ("duplicate", "C"))

    def test_close_rules(self):
        self.assertEqual(self.run_log("close", "A").error["subject"], "--reason")
        both = ["--superseded-by", "B", "--duplicate-of", "B"]
        for extra in (["--superseded-by", "A"], ["--superseded-by", "Z"], both):
            with self.subTest(extra=extra):
                self.assertEqual(self.run_log("close", "A", "--reason", "r", *extra).status, 10)
        self.assertEqual(self.run_log("close", "--reason", "r").error["code"], "input_invalid")
        self.assertEqual(self.run_log("close", "A", "--key", "k", "--reason", "r").error["code"], "input_invalid")
        self.assertEqual(self.run_log("close", "--key", "k", "--superseded-by", "B", "--reason", "r").error["code"],
                         "input_invalid")
        self.ok("close", "A", "--reason", "r")
        self.assertEqual(self.run_log("close", "A", "--reason", "r").error["code"], "transition_refused")

    def test_close_by_key_closes_every_open_card_with_the_key_and_none_is_success(self):
        self.decision("K1?", "--key", "stuck")
        run = self.ok("close", "--key", "stuck", "--reason", "cleared")
        self.assertEqual(run.doc["closed"], ["C"])
        again = self.ok("close", "--key", "stuck", "--reason", "cleared")
        self.assertEqual((again.doc["closed"], again.doc["result"]["outcome"]), ([], "unchanged"))

    def test_an_interim_card_can_be_closed(self):
        self.ok("interim", "A", "--option", "A", "--reason", "r")
        self.ok("close", "A", "--reason", "x")
        self.assertEqual(self.card("A")["status"], "withdrawn")


class ArchiveTests(LogCase):
    """Archive and follow-up are dated fields, not statuses."""

    def setUp(self):
        super().setUp()
        self.init()
        self.decision()
        self.decision("Two?")
        self.answer("A", "--option", "A")

    def test_archive_sets_archived_at_and_leaves_the_card_in_the_list(self):
        self.tick(hours=2)
        run = self.ok("archive")
        self.assertEqual(run.doc["letters"], ["A"])
        self.assertEqual(self.card("A")["archived_at"], "2026-12-27T12:00:00-05:00")
        self.assertEqual(len(self.body()["cards"]), 2)
        self.assertEqual(self.ok("archive").doc["result"]["outcome"], "unchanged")

    def test_archive_by_letter_refuses_an_open_card_naming_its_status(self):
        error = self.run_log("archive", "B").error
        self.assertEqual((error["code"], error["current"]), ("transition_refused", "open"))
        self.assertEqual(self.ok("archive", "a").doc["letters"], ["A"])
        self.assertEqual(self.ok("archive", "A").doc["letters"], [])

    def test_follow_up_sets_followed_up_at(self):
        self.tick(minutes=1)
        self.ok("follow-up", "A")
        self.assertEqual(self.card("A")["followed_up_at"], "2026-12-27T10:01:00-05:00")
        self.assertIsNone(self.card("A")["archived_at"])
        self.assertEqual(self.run_log("follow-up", "B").status, 10)

    def test_one_reading_of_open_and_resolved(self):
        for status, resolved in (("open", False), ("interim", False), ("deferred", False), ("answered", True),
                                 ("withdrawn", True), ("superseded", True), ("duplicate", True)):
            with self.subTest(status=status):
                self.assertEqual((states.is_open({"status": status}), states.is_resolved({"status": status})),
                                 (not resolved, resolved))
