"""Tests of `answer`: evidence, option resolution, rulings, interim results, and revisions.

Cites R-FLEET-086, R-FLEET-035, R-FMT-021 (ruling numbers), R-FMT-029 (evidence places), R-STATE-049 (an
answer confirms or overrides an interim ruling), R-STATE-023, R-FLEET-080 (derived evidence defaults),
R-FLEET-121 (answers are findable), OQ-05, R-OUT-011.
"""

from .support import LogCase


class AnswerTests(LogCase):
    """Recording answers."""

    def setUp(self):
        super().setUp()
        self.init()
        self.decision()

    def test_an_answer_to_a_decision_is_a_ruling_with_evidence_and_recorder(self):
        self.tick(minutes=1)
        run = self.ok("answer", "A", "--evidence", "Use Postgres.", "--option", "Postgres", "--by", "operator",
                      "--record", "rec-1", "--evidence-where", "session:grill 1", "--evidence-when",
                      "2026-12-27 09:50")
        self.assertEqual((run.doc["status"], run.doc["ruling"]), ("answered", 1))
        self.assertEqual(self.card("A")["answer"], {
            "option": "A", "by": "operator@alpha", "ruling": 1, "record": "rec-1",
            "evidence": {"quote": "Use Postgres.", "where": {"kind": "session", "ref": "grill 1"},
                         "when": "2026-12-27T09:50:00-05:00"},
            "recorded_by": {"agent": None, "pane": "w1:p1"}, "at": "2026-12-27T10:01:00-05:00"})
        self.assertEqual(self.body()["meta"]["last_ruling"], 1)

    def test_evidence_place_and_time_are_derived_and_noted(self):
        run = self.answer("A", "--option", "A")
        self.assertEqual([note["switch"] for note in run.notes if note["code"] == "defaulted"],
                         ["--evidence-where", "--evidence-when"])
        self.assertEqual(self.card("A")["answer"]["evidence"]["where"], {"kind": "pane", "ref": "w1:p1"})

    def test_outside_herdr_the_place_is_needed(self):
        self.env.pop("HERDR_PANE_ID")
        run = self.run_log("answer", "A", "--evidence", "q", "--option", "A")
        self.assertEqual((run.error["code"], run.error["subject"]), ("input_invalid", "--evidence-where"))
        self.assertEqual(self.run_log("answer", "A", "--evidence", "q", "--option", "A", "--evidence-where",
                                      "nowhere").error["code"], "input_invalid")

    def test_evidence_is_required_and_never_in_the_future(self):
        self.assertEqual(self.run_log("answer", "A", "--option", "A").error["subject"], "--evidence")
        self.assertEqual(self.run_log("answer", "A", "--evidence", "q", "--option", "A", "--evidence-when",
                                      "2026-12-27 10:10").error["switch"], "--evidence-when")
        self.assertEqual(self.ok("answer", "A", "--evidence", "q", "--option", "A", "--evidence-when",
                                 "2026-12-27 10:04").status, 0)

    def test_an_answer_needs_an_option_or_a_note(self):
        self.assertEqual(self.run_log("answer", "A", "--evidence", "q").error["code"], "input_invalid")
        self.answer("A")
        self.assertNotIn("option", self.card("A")["answer"])

    def test_a_question_answer_is_a_ruling_only_for_the_operator(self):
        self.question()
        self.answer("B")
        self.assertNotIn("ruling", self.card("B")["answer"])
        self.question("Again?")
        run = self.answer("C", "--operator")
        self.assertEqual(run.doc["ruling"], 1)
        self.assertEqual(self.body()["meta"]["last_ruling"], 1)

    def test_ruling_numbers_follow_the_order_and_are_never_reused(self):
        self.decision("Two?")
        self.answer("B", "--option", "A")
        self.answer("A", "--option", "A")
        self.assertEqual((self.card("B")["answer"]["ruling"], self.card("A")["answer"]["ruling"]), (1, 2))

    def test_an_answered_card_is_final_and_names_the_supersede_remedy(self):
        self.answer("A", "--option", "A")
        run = self.run_log("answer", "A", "--evidence", "q", "--option", "B")
        self.assertEqual((run.error["code"], run.error["remedies"][0]["command"]),
                         ("input_invalid", ["add", "QUESTION", "--supersedes", "A"]))
        self.assertEqual((self.card("A")["answer"]["option"], len(self.card("A")["history"])), ("A", 2))

    def test_a_closed_card_takes_no_answer(self):
        self.ok("close", "A", "--reason", "x")
        self.assertEqual(self.run_log("answer", "A", "--evidence", "q", "--note", "n").error["code"],
                         "transition_refused")

    def test_a_missing_card(self):
        self.assertEqual(self.run_log("answer", "Z", "--evidence", "q", "--note", "n").error["code"],
                         "card_unknown")


class OptionAnswerTests(LogCase):
    """Answers that add an option."""

    def setUp(self):
        super().setUp()
        self.init()
        self.decision()

    def test_an_unmatched_text_adds_the_next_option_and_keeps_the_old_list(self):
        self.tick(minutes=2)
        run = self.answer("A", "--option", "Mongo")
        card = self.card("A")
        self.assertEqual(card["options"][-1], {"id": "C", "text": "Mongo"})
        self.assertEqual(card["option_history"], [{"at": "2026-12-27T10:02:00-05:00", "given": "Mongo", "options": [
            {"id": "A", "text": "Postgres"}, {"id": "B", "text": "SQLite"}]}])
        self.assertEqual(card["answer"]["option"], "C")
        self.assertIn("created", [note["code"] for note in run.notes])

    def test_option_text_alone_adds_an_option(self):
        self.answer("A", "--option-text", "Mongo")
        self.assertEqual((self.card("A")["answer"]["option"], self.card("A")["option_history"][0]["given"]),
                         ("C", "Mongo"))

    def test_option_text_overrides_the_text_of_an_added_option(self):
        self.answer("A", "--option", "mongo db", "--option-text", "MongoDB")
        self.assertEqual(self.card("A")["options"][-1]["text"], "MongoDB")

    def test_option_text_beside_an_existing_option(self):
        self.answer("A", "--option", "A", "--option-text", " postgres ")
        self.assertEqual(self.card("A")["answer"]["option"], "A")
        self.ok("add", "Again?", "--option", "x", "--option", "y", "--recommend", "A", "--reason", "r")
        run = self.run_log("answer", "B", "--evidence", "q", "--option", "A", "--option-text", "Other")
        commands = [item["command"] for item in run.error["remedies"]]
        self.assertEqual(commands, [["--option", "A"], ["--option-text", "Other"]])

    def test_a_letter_that_names_no_option_lists_the_options(self):
        run = self.run_log("answer", "A", "--evidence", "q", "--option", "Z")
        self.assertEqual(run.error["code"], "option_unknown")
        self.assertIn("A (Postgres), B (SQLite)", run.error["message"])

    def test_a_card_with_26_options_takes_no_more(self):
        extra = []
        for number in range(26):
            extra += ["--option", f"item {number}"]
        self.ok("add", "Big?", *extra, "--recommend", "A", "--reason", "r")
        self.assertEqual(self.run_log("answer", "B", "--evidence", "q", "--option", "new text").error["code"],
                         "input_invalid")
        self.assertEqual(self.run_log("answer", "B", "--evidence", "q", "--option-text", "new text").status, 10)


class InterimAnswerTests(LogCase):
    """An answer to a card that holds an interim ruling."""

    def setUp(self):
        super().setUp()
        self.init()
        self.decision()
        self.ok("interim", "A", "--option", "A", "--reason", "r")

    def test_the_answer_confirms_or_overrides_by_its_option(self):
        run = self.answer("A", "--option", "A")
        self.assertEqual(self.card("A")["answer"]["interim_result"], "confirms")
        self.assertIn("--interim-result", [note["switch"] for note in run.notes])

    def test_an_override(self):
        self.answer("A", "--option", "B")
        self.assertEqual(self.card("A")["answer"]["interim_result"], "overrides")

    def test_a_note_only_answer_must_say_which(self):
        run = self.run_log("answer", "A", "--evidence", "q", "--note", "n")
        self.assertEqual((run.error["code"], run.error["candidates"]), ("input_invalid", ["confirms", "overrides"]))
        self.answer("A", "--interim-result", "OVERRIDES")
        self.assertEqual(self.card("A")["answer"]["interim_result"], "overrides")

    def test_a_card_without_an_interim_ruling_has_no_result(self):
        self.decision("Plain?")
        self.answer("B", "--option", "A")
        self.assertNotIn("interim_result", self.card("B")["answer"])
