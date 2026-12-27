"""Tests of `init`, `add`, and `promote`.

Cites R-FLEET-011, R-FLEET-074 (types, kinds, sessions, asks, sub-questions, follow-ups, letters), R-FLEET-091
(retried adds), R-FLEET-240 (backdated cards), R-STATE-023 (a new card is open with one history entry),
R-STATE-050 (no silent default), R-FMT-008 (one list), R-FMT-029 (kinds, notes, typed blocks), R-FMT-025,
R-FLEET-087, R-OUT-003, R-OUT-011, OQ-05.
"""

from .support import LogCase


class InitTests(LogCase):
    """Creating the log."""

    def test_init_writes_the_header_and_meta(self):
        run = self.init()
        self.assertEqual(run.doc["log"], "alpha")
        self.assertEqual(run.doc["result"]["outcome"], "created")
        body = self.body()
        self.assertEqual(list(body)[:2], ["schema", "kind"])
        self.assertEqual(body["kind"], "agent-fleet-decision-log")
        self.assertEqual(body["meta"], {"id": "alpha", "title": "T", "created": "2026-12-27T10:00:00-05:00",
                                        "updated": "2026-12-27T10:00:00-05:00", "last_ruling": 0})
        self.assertEqual(body["cards"], [])

    def test_init_refuses_an_existing_file_and_makes_parents(self):
        self.init()
        self.assertEqual(self.run_log("init").error["code"], "file_exists")
        nested = self.dir / "a" / "b" / "d.yaml"
        self.assertEqual(self.run_log("init", "--file", str(nested), path=False).status, 0)
        self.assertTrue(nested.exists())

    def test_log_ids(self):
        self.assertEqual(self.ok("init", "--log-id", "mine.log").doc["log"], "mine.log")
        self.assertEqual(self.run_log("init", "--log-id", "Bad Id", path=False,
                                      env={}).error["code"], "input_invalid")

    def test_a_derived_log_id_is_cleaned(self):
        other = self.dir / "My Fleet!" / "d.yaml"
        run = self.run_log("init", "--file", str(other), path=False, env={})
        self.assertEqual(run.doc["log"], "my-fleet")
        punct = self.dir / "---" / "d.yaml"
        self.assertEqual(self.run_log("init", "--file", str(punct), path=False, env={}).error["code"],
                         "input_invalid")

    def test_a_missing_log_names_init(self):
        run = self.run_log("list")
        self.assertEqual(run.error["code"], "file_missing")
        self.assertIn("init", run.error["remedies"][0]["command"])


class AddTests(LogCase):
    """Opening cards."""

    def setUp(self):
        super().setUp()
        self.init()

    def test_a_decision_holds_options_and_a_recommendation_and_no_default(self):
        run = self.decision()
        self.assertEqual(run.doc["letter"], "A")
        self.assertTrue(run.doc["created"])
        card = self.card("A")
        self.assertEqual(card["type"], "decision")
        self.assertIs(card["blocking"], False)
        self.assertNotIn("kind", card)
        self.assertEqual(card["options"], [{"id": "A", "text": "Postgres"}, {"id": "B", "text": "SQLite"}])
        self.assertEqual(card["recommendation"], {"option": "A", "reason": "fits"})
        self.assertEqual(card["status"], "open")
        self.assertEqual(card["history"], [{"status": "open", "at": "2026-12-27T10:00:00-05:00",
                                            "actor": {"name": "operator", "fleet": "alpha", "type": "human"}}])
        self.assertNotIn("silent_default", card)
        self.assertEqual(list(card)[:3], ["letter", "type", "blocking"])

    def test_decision_rules(self):
        cases = {
            "one option": ("--option", "x", "--recommend", "A", "--reason", "r"),
            "no recommendation": ("--option", "x", "--option", "y"),
            "recommend without reason": ("--option", "x", "--option", "y", "--recommend", "A"),
            "reason without recommend": ("--option", "x", "--option", "y", "--reason", "r"),
            "unknown recommendation": ("--option", "x", "--option", "y", "--recommend", "Q", "--reason", "r"),
        }
        for name, extra in cases.items():
            with self.subTest(name=name):
                run = self.run_log("add", "Q?", *extra)
                self.assertEqual((run.status, run.error["code"], run.error["retryable"]), (10, "input_invalid", True)
                                 if name != "unknown recommendation" else (10, "option_unknown", True))

    def test_recommend_without_options_on_a_question(self):
        run = self.run_log("add", "Q?", "--type", "question", "--owner", "o", "--context", "c", "--recommend", "A",
                           "--reason", "r")
        self.assertEqual(run.error["code"], "input_invalid")

    def test_question_rules(self):
        self.assertEqual(self.run_log("add", "Q?", "--type", "question", "--context", "c").error["subject"],
                         "--owner")
        self.assertEqual(self.run_log("add", "Q?", "--type", "question", "--owner", "o").error["subject"],
                         "--context")
        run = self.question("Why?", "--option", "x", "--option", "y", "--recommend", "b", "--reason", "r")
        card = self.card("A")
        self.assertEqual((card["owner"], card["context"], card["recommendation"]["option"]), ("operator@alpha", "ctx",
                                                                                              "B"))
        self.assertIn("operator@alpha", [note["to"] for note in run.notes])
        self.assertEqual(self.run_log("add", "Q?", "--type", "question", "--owner", "o", "--context", "c",
                                      "--option", "only").error["code"], "input_invalid")

    def test_a_one_letter_slip_in_a_closed_value_is_repaired_with_a_close_match_note(self):
        run = self.ok("add", "Q?", "--type", "questoin", "--owner", "operator", "--context", "c")
        self.assertEqual(self.card("A")["type"], "question")
        self.assertIn("close_match", [item.get("step") for item in run.notes])
        self.assertEqual(self.ok("list", "--type", "questoin").doc["items"][0]["letter"], "A")
        self.ok("answer", "A", "--evidence", "yes", "--note", "n", "--operator")
        self.assertEqual(self.ok("list", "--status", "answred").doc["items"][0]["letter"], "A")

    def test_type_is_case_folded_and_blocking_is_a_flag(self):
        run = self.ok("add", "Q?", "--type", "QUESTION", "--blocking", "--owner", "o", "--context", "c")
        self.assertEqual([note["step"] for note in run.notes if "step" in note], ["case_fold"])
        self.assertIs(self.card("A")["blocking"], True)
        self.assertEqual(self.run_log("add", "Q?", "--type", "odd").error["code"], "input_unrecognized")

    def test_letters_follow_the_highest_held_and_run_past_z(self):
        for _ in range(28):
            self.question("Q?", "--key", f"k{_}")
        self.assertEqual([card["letter"] for card in self.body()["cards"]][-3:], ["Z", "AA", "AB"])

    def test_sessions_asks_and_subquestions(self):
        self.question("One", "--session", "S")
        run = self.question("Two", "--session", "S")
        self.assertEqual(run.doc["ask"], "Q2")
        sub = self.question("Sub", "--parent", "B")
        self.assertEqual((sub.doc["ask"], self.card("C")["session"], self.card("C")["parent"]), ("Q2a", "S", "B"))
        self.assertEqual(self.question("Sub 2", "--parent", "b", "--session", "S").doc["ask"], "Q2b")
        follow = self.question("Follow", "--session", "S", "--follows", "alpha:a")
        self.assertEqual((follow.doc["ask"], self.card("E")["follows"]), ("Q3", "A"))
        self.assertEqual(self.run_log("add", "X", "--type", "question", "--owner", "o", "--context", "c",
                                      "--parent", "C").error["code"], "input_invalid")
        self.assertEqual(self.run_log("add", "X", "--type", "question", "--owner", "o", "--context", "c",
                                      "--parent", "B", "--session", "other").error["code"], "input_invalid")
        self.assertEqual(self.run_log("add", "X", "--type", "question", "--owner", "o", "--context", "c",
                                      "--follows", "Z").error["code"], "card_unknown")

    def test_a_parent_outside_a_session_is_refused(self):
        self.question("Plain")
        run = self.run_log("add", "X", "--type", "question", "--owner", "o", "--context", "c", "--parent", "A")
        self.assertEqual(run.error["code"], "input_invalid")

    def test_a_parent_holds_26_subquestions(self):
        self.question("Top", "--session", "S")
        for number in range(26):
            self.question(f"Sub {number}", "--parent", "A")
        run = self.run_log("add", "X", "--type", "question", "--owner", "o", "--context", "c", "--parent", "A")
        self.assertEqual(run.error["code"], "input_invalid")

    def test_requester_blocks_and_notes(self):
        self.decision("Q?", "--requester", "Fleet-Monitor@alpha", "--blocks", "T-1", "--blocks", "card:B",
                      "--blocks", "T-1")
        card = self.card("A")
        self.assertEqual(card["requester"], "fleet-monitor@alpha")
        self.assertEqual(card["blocks"], [{"type": "task", "id": "T-1"}, {"type": "card", "id": "B"}])
        run = self.ok("add", "Heads up", "--type", "note", "--note-level", "FYI",
                      "--note-link", "https://example.com", "--note-captain", "cap")
        self.assertEqual(self.card("B")["note"], {"level": "fyi", "link": "https://example.com",
                                                  "captain": "cap@alpha"})
        self.assertTrue(run.doc["created"])
        self.assertEqual(self.run_log("add", "x", "--type", "note").error["subject"], "--note-level")
        self.assertEqual(self.run_log("add", "x", "--type", "question", "--owner", "o", "--context", "c",
                                      "--note-level", "fyi").error["subject"], "--type")
        self.assertEqual(self.run_log("add", "x", "--type", "note", "--note-level", "fyi", "--option", "a",
                                      "--option", "b").error["subject"], "--option")
        self.assertEqual(self.ok("add", "n", "--type", "note", "--note-level", "urgent").status, 0)
        self.assertEqual(self.card("C")["note"], {"level": "urgent"})

    def test_options_are_cleaned_and_noted(self):
        run = self.ok("add", "Q?", "--option", "(a) One", "--option", "b) Two", "--option", "two",
                      "--recommend", "(b)", "--reason", "r")
        self.assertEqual([option["text"] for option in self.card("A")["options"]], ["One", "Two"])
        self.assertEqual({note["code"] for note in run.notes}, {"normalized", "dropped"})

    def test_a_decision_repeated_with_a_key_returns_the_open_card(self):
        self.decision("Q?", "--key", "k1")
        run = self.decision("Q?", "--key", "k1")
        self.assertEqual((run.doc["letter"], run.doc["created"], run.doc["result"]["outcome"]),
                         ("A", False, "unchanged"))
        self.assertEqual(len(self.body()["cards"]), 1)
        self.ok("close", "A", "--reason", "done")
        self.assertEqual(self.decision("Q?", "--key", "k1").doc["letter"], "B")

    def test_a_retried_add_without_a_key_returns_the_open_card(self):
        self.decision()
        self.assertFalse(self.decision().doc["created"])
        self.answer("A")
        self.assertTrue(self.decision().doc["created"])
        self.assertTrue(self.decision("Other?").doc["created"])

    def test_a_backdated_card(self):
        run = self.decision("Old?", "--at", "2026-12-01")
        card = self.card("A")
        self.assertEqual((card["created"], card["historical"], card["recorded_at"]),
                         ("2026-12-01T00:00:00-05:00", True, "2026-12-27T10:00:00-05:00"))
        self.assertTrue(run.doc["created"])
        self.assertFalse(self.decision("Old?", "--at", "2026-12-01").doc["created"])
        self.assertTrue(self.decision("Old?", "--at", "2026-12-02").doc["created"])
        self.assertEqual(self.run_log("add", "N", "--at", "2027-01-01", "--option", "a", "--option", "b",
                                      "--recommend", "a", "--reason", "r").error["subject"], "--at")
        self.assertEqual(self.run_log("add", "N", "--at", "nope").error["code"], "time_invalid")

    def test_escaped_breaks_in_text(self):
        self.ok("add", "a\\nb", "--type", "question", "--owner", "o", "--context", "c\\nd")
        self.assertEqual((self.card("A")["question"], self.card("A")["context"]), ("a\nb", "c\nd"))

    def test_a_card_holds_at_most_26_options(self):
        extra = []
        for number in range(27):
            extra += ["--option", f"item {number}"]
        self.assertEqual(self.run_log("add", "Q?", *extra, "--recommend", "A", "--reason", "r").status, 10)


class PromoteTests(LogCase):
    """Turning a question into a decision."""

    def setUp(self):
        super().setUp()
        self.init()
        self.question("Q?", "--session", "S")

    def test_promote_keeps_the_card_and_needs_options_and_a_recommendation(self):
        self.assertEqual(self.run_log("promote", "A").error["code"], "input_invalid")
        run = self.ok("promote", "a", "--option", "x", "--option", "y", "--recommend", "B", "--reason", "r")
        card = self.card("A")
        self.assertEqual((card["type"], card["session"], card["ask"], card["owner"]),
                         ("decision", "S", "Q1", "operator@alpha"))
        self.assertEqual(run.doc["result"]["changes"][0]["new"], "decision")

    def test_promote_with_a_recommendation_but_no_new_options(self):
        self.ok("add", "R?", "--type", "question", "--owner", "o", "--context", "c", "--option", "x",
                "--option", "y")
        self.ok("promote", "B", "--recommend", "x", "--reason", "r")
        self.assertEqual(self.card("B")["recommendation"], {"option": "A", "reason": "r"})

    def test_new_options_drop_the_old_recommendation(self):
        self.ok("add", "R?", "--type", "question", "--owner", "o", "--context", "c", "--option", "x",
                "--option", "y", "--recommend", "A", "--reason", "r")
        self.assertEqual(self.run_log("promote", "B", "--option", "p", "--option", "q").error["code"],
                         "input_invalid")
        self.assertEqual(self.card("B")["recommendation"]["option"], "A")

    def test_promote_refuses_a_decision_a_resolved_card_and_one_option(self):
        self.decision()
        self.assertEqual(self.run_log("promote", "B").error["code"], "input_invalid")
        self.ok("close", "A", "--reason", "x")
        self.assertEqual(self.run_log("promote", "A", "--option", "x", "--option", "y", "--recommend", "A",
                                      "--reason", "r").error["code"], "input_invalid")
        self.question("Again?")
        self.assertEqual(self.run_log("promote", "C", "--option", "only").error["code"], "input_invalid")
