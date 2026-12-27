"""Tests of where the log is, how it is read and repaired, and how it is checked.

Cites R-FLEET-074 (file, environment variable, work root, per-user log, strict mode), R-FLEET-094 to R-FLEET-096
(repair, copy first, ambiguity is never guessed), R-FMT-024 and R-FMT-025 (header and schema checked), R-COMPAT-001
to R-COMPAT-005 (an old file is refused, never touched), R-FMT-008 and R-FMT-021 and R-FMT-022 (one list, the
ruling counter, `updated`), R-STATE-023 (the status equals the last history entry), R-STATE-048 to R-STATE-052,
R-PKG-008 (no private names), OQ-05.
"""

import tempfile
import threading
from pathlib import Path
from unittest import mock

from agent_fleet_lib import yaml_subset

from .support import LogCase, load

checks, repair, store = load("checks"), load("repair"), load("store")


class LocateTests(LogCase):
    """Finding the file."""

    def test_file_beats_the_environment_variable_which_beats_a_work_root(self):
        root = self.dir / "work"
        (root / "agents").mkdir(parents=True)
        env = {"DECISION_LOG_FILE": str(self.dir / "env.yaml"), "AGENT_WORK_ROOT": str(root)}
        self.assertEqual(store.locate("/x/f.yaml", env, self.dir, False).path, Path("/x/f.yaml"))
        self.assertEqual(store.locate(None, env, self.dir, False).path, self.dir / "env.yaml")
        found = store.locate(None, {"AGENT_WORK_ROOT": str(root)}, self.dir, False)
        self.assertEqual((found.path, found.work_root), (root / "agents" / "_data" / "decisions.yaml", root))

    def test_a_work_root_is_found_upward_from_the_working_directory(self):
        (self.dir / "agents").mkdir()
        deep = self.dir / "a" / "b"
        deep.mkdir(parents=True)
        self.assertEqual(store.locate(None, {}, deep, False).work_root, self.dir)

    def test_a_named_work_root_without_the_folder_is_an_error(self):
        run = self.run_log("list", env={"AGENT_WORK_ROOT": str(self.dir)}, path=False)
        self.assertEqual(run.error["code"], "no_work_root")

    def test_the_per_user_log_and_the_strict_mode_that_refuses_it(self):
        with tempfile.TemporaryDirectory() as empty:
            found = store.locate(None, {"XDG_DATA_HOME": "/xdg"}, Path(empty), False)
            self.assertEqual((found.path, found.per_user), (Path("/xdg/decision-log/decisions.yaml"), True))
            with mock.patch.object(Path, "home", return_value=Path("/home/me/")):
                self.assertEqual(store.locate(None, {"XDG_DATA_HOME": ""}, Path(empty), False).path,
                                 Path("/home/me/.local/share/decision-log/decisions.yaml"))
            for argv, env in ((True, {}), (False, {"DECISION_LOG_STRICT": "1"})):
                with self.subTest(argv=argv):
                    with self.assertRaises(Exception) as caught:
                        store.locate(None, env, Path(empty), argv)
                    self.assertEqual(caught.exception.code, "no_work_root")
            self.assertEqual(store.locate("/x/f.yaml", {}, Path(empty), True).path, Path("/x/f.yaml"))
            self.assertEqual(store.derive_log_id(store.locate(None, {"XDG_DATA_HOME": "/x"}, Path(empty), False),
                                                 {}), "quartermaster")

    def test_strict_on_the_command_line_refuses_the_per_user_log_with_exit_1(self):
        run = self.run_log("list", "--strict", env={"HOME": str(self.dir)}, path=False, cwd=self.dir)
        self.assertEqual((run.status, run.error["code"]), (1, "no_work_root"))


class ParseTests(LogCase):
    """Reading, repairing, and refusing."""

    def setUp(self):
        super().setUp()
        self.init()
        self.decision()
        self.answer("A", "--option", "A")

    def edit(self, change):
        """Change the stored body with `change` and write it back as YAML, header included."""
        body = self.body()
        change(body)
        self.path.write_text(yaml_subset.dumps(body), encoding="utf-8")

    def test_an_old_file_is_refused_and_left_alone(self):
        text = "meta:\n  id: x\nopen: []\nanswered: []\n"
        self.path.write_text(text, encoding="utf-8")
        run = self.run_log("add", "Q?")
        self.assertEqual(run.error["code"], "old_format")
        self.assertEqual(self.path.read_text(encoding="utf-8"), text)

    def test_a_file_that_does_not_parse(self):
        self.path.write_text("schema: 1\nkind: agent-fleet-decision-log\nmeta: [1\n", encoding="utf-8")
        self.assertEqual(self.run_log("list").error["code"], "yaml_invalid")

    def test_a_broken_file_is_refused_with_its_problems(self):
        self.edit(lambda body: body["cards"][0].update(status="bogus"))
        run = self.run_log("list")
        self.assertEqual(run.error["code"], "file_invalid")
        self.assertFalse(run.error["retryable"])

    def test_a_hand_edited_file_is_repaired_on_a_change_with_a_copy_and_notes(self):
        def drift(body):
            card = body["cards"][0]
            card["status"] = "ANSWERED"
            card["type"] = "Decision"
            card.pop("blocking")
            card["created"] = "2026-12-27 10:00"
            card["answer"]["evidence"]["when"] = "2026-12-27T15:00:00Z"
            card["history"][-1]["at"] = "2026-12-27T10:00:00"
            body["cards"][0] = dict(reversed(list(card.items())))
            body["meta"]["last_ruling"] = 0
        self.edit(drift)
        original = self.path.read_text(encoding="utf-8")
        view = self.ok("list", "--status", "all")
        self.assertEqual(view.doc["items"][0]["status"], "answered")
        self.assertEqual(self.path.read_text(encoding="utf-8"), original)
        self.assertEqual(view.notes, [])
        with mock.patch("tempfile.gettempdir", return_value=str(self.dir)):
            run = self.ok("add", "Next?", "--option", "a", "--option", "b", "--recommend", "A", "--reason", "r")
        repaired = [note for note in run.notes if note["code"] == "repaired"]
        self.assertGreaterEqual(len(repaired), 6)
        copies = [note for note in run.notes if note["code"] == "created"]
        copy = Path(copies[-1]["file"])
        self.assertEqual(copy.read_text(encoding="utf-8"), original)
        self.assertEqual(oct(copy.stat().st_mode & 0o777), "0o600")
        card = self.card("A")
        self.assertEqual((card["status"], card["blocking"], card["created"]),
                         ("answered", False, "2026-12-27T10:00:00-05:00"))
        self.assertIn("default_filled", [item.get("step") for item in run.notes])
        self.assertIn("case_fold", [item.get("step") for item in run.notes])
        self.assertEqual(list(card)[:3], ["letter", "type", "blocking"])
        self.assertEqual(self.body()["meta"]["last_ruling"], 1)
        self.assertNotIn("Z\"", self.path.read_text(encoding="utf-8").split("evidence")[1].split("recorded_by")[0])

    def test_a_humans_comments_survive_a_change_and_a_key_move(self):
        text = self.path.read_text(encoding="utf-8")
        text = text.replace("cards:\n", "# kept: top\ncards:\n", 1)
        text = text.replace("  - letter: A\n", "  # kept: card\n  - letter: A\n", 1)
        text = text.replace("    status: answered\n", "    status: answered  # kept: inline\n", 1)
        self.path.write_text(text, encoding="utf-8")
        self.ok("add", "Next?", "--option", "a", "--option", "b", "--recommend", "A", "--reason", "r")
        self.ok("add", "Third?", "--type", "question", "--owner", "operator", "--context", "c")
        after = self.path.read_text(encoding="utf-8")
        for comment in ("# kept: top", "# kept: card", "# kept: inline"):
            self.assertIn(comment, after)
        self.assertEqual([card["letter"] for card in self.body()["cards"]], ["A", "B", "C"])

    def test_a_key_that_is_out_of_order_is_moved_with_its_comment(self):
        text = self.path.read_text(encoding="utf-8")
        lines = text.split("\n")
        at = next(i for i, line in enumerate(lines) if line.startswith("    type:"))
        self.assertTrue(lines[at + 1].startswith("    blocking:"))
        lines[at], lines[at + 1] = lines[at + 1], lines[at] + "  # kept: moved"
        self.path.write_text("\n".join(lines), encoding="utf-8")
        with mock.patch("tempfile.gettempdir", return_value=str(self.dir)):
            self.ok("add", "Next?", "--option", "a", "--option", "b", "--recommend", "A", "--reason", "r")
        self.assertIn("# kept: moved", self.path.read_text(encoding="utf-8"))
        self.assertEqual(list(self.card("A"))[:3], ["letter", "type", "blocking"])

    def test_a_stored_kind_in_an_identity_record_is_read_as_tui(self):
        def drift(body):
            body["cards"][0]["history"][-1]["actor"] = {"name": "ada", "fleet": "alpha", "type": "coder",
                                                        "kind": "claude"}
        self.edit(drift)
        with mock.patch("tempfile.gettempdir", return_value=str(self.dir)):
            run = self.ok("add", "Next?", "--option", "a", "--option", "b", "--recommend", "A", "--reason", "r")
        self.assertEqual(self.card("A")["history"][-1]["actor"],
                         {"name": "ada", "fleet": "alpha", "type": "coder", "tui": "claude"})
        self.assertTrue(any("renamed kind to tui" in (item.get("to") or "") for item in run.notes), run.notes)

    def test_a_stored_kind_in_evidence_and_blocks_is_read_as_type(self):
        def drift(body):
            body["cards"][0]["answer"]["evidence"]["where"] = {"kind": "session", "ref": "s 1"}
            body["cards"][0]["blocks"] = [{"kind": "task", "id": "T-1"}]
        self.edit(drift)
        with mock.patch("tempfile.gettempdir", return_value=str(self.dir)):
            run = self.ok("add", "Next?", "--option", "a", "--option", "b", "--recommend", "A", "--reason", "r")
        card = self.card("A")
        self.assertEqual(card["answer"]["evidence"]["where"], {"type": "session", "ref": "s 1"})
        self.assertEqual(card["blocks"], [{"type": "task", "id": "T-1"}])
        self.assertIn("key_synonym", [item.get("step") for item in run.notes])

    def test_a_missing_history_is_derived_from_the_status(self):
        self.edit(lambda body: body["cards"][0].pop("history"))
        run = self.ok("add", "Next?", "--option", "a", "--option", "b", "--recommend", "A", "--reason", "r")
        self.assertIn("added the history from the status in card A", [note["to"] for note in run.notes
                                                                      if note["code"] == "repaired"])
        self.assertEqual(self.card("A")["history"], [{"status": "answered", "at": "2026-12-27T10:00:00-05:00",
                                                      "actor": None}])

    def test_a_value_that_cannot_be_repaired_is_not_guessed(self):
        self.edit(lambda body: body["cards"][0].update(status="maybe", created="soon"))
        self.assertEqual(self.run_log("add", "Q?").error["code"], "file_invalid")

    def test_the_copy_failure_leaves_the_file_unchanged(self):
        self.edit(lambda body: body["cards"].__setitem__(0, dict(reversed(list(body["cards"][0].items())))))
        original = self.path.read_text(encoding="utf-8")
        blocker = self.dir / "blocked"
        blocker.write_text("x", encoding="utf-8")
        with mock.patch("tempfile.gettempdir", return_value=str(blocker)):
            run = self.run_log("add", "Q?", "--option", "a", "--option", "b", "--recommend", "A", "--reason", "r")
        self.assertEqual(run.error["code"], "file_unreadable")
        self.assertEqual(self.path.read_text(encoding="utf-8"), original)

    def test_copies_of_one_second_do_not_overwrite_each_other(self):
        with mock.patch("tempfile.gettempdir", return_value=str(self.dir)):
            first = repair.save_copy("a", "d.yaml", self.now)
            second = repair.save_copy("b", "d.yaml", self.now)
        self.assertNotEqual(first, second)
        self.assertEqual((first.read_text(encoding="utf-8"), second.read_text(encoding="utf-8")), ("a", "b"))

    def test_odd_shapes_pass_through_to_the_schema(self):
        self.assertEqual(repair.repair("text"), ("text", []))
        self.assertEqual(repair.repair({"meta": [], "cards": []}), ({"meta": [], "cards": []}, []))
        body, found = repair.repair({"meta": {"id": "x", "created": "bad"}, "cards": ["x", {"letter": "A"}]})
        self.assertEqual(body["cards"][0], "x")
        self.assertIn("set last_ruling to 0 in meta", found)

    def test_updated_is_rewritten_on_every_write(self):
        self.tick(hours=1)
        self.question()
        self.assertEqual(self.body()["meta"]["updated"], "2026-12-27T11:00:00-05:00")
        self.assertEqual(self.body()["meta"]["created"], "2026-12-27T10:00:00-05:00")


class RuleTests(LogCase):
    """The rules the schema cannot express."""

    def setUp(self):
        super().setUp()
        self.init()
        self.decision()
        self.question("Open?", "--key", "k")
        self.answer("A", "--option", "A")

    def broken(self, change):
        """Return the problem codes of the stored body after `change`."""
        body = self.body()
        change(body)
        body.pop("schema")
        body.pop("kind")
        return {problem["problem"] for problem in checks.problems(body)}

    def test_the_stored_log_is_clean(self):
        self.assertEqual(self.broken(lambda body: None), set())

    def test_each_rule(self):
        cases = {
            "letters_repeat": lambda b: b["cards"][1].update(letter="A"),
            "rulings_repeat_or_exceed_the_counter": lambda b: b["meta"].update(last_ruling=0),
            "two_open_cards_hold_one_key": lambda b: b["cards"].append({**b["cards"][1], "letter": "C"}),
            "decision_needs_options": lambda b: b["cards"][0].pop("options"),
            "decision_needs_recommendation": lambda b: b["cards"][0].pop("recommendation"),
            "decision_has_no_ruling": lambda b: b["cards"][0]["answer"].pop("ruling"),
            "question_needs_owner": lambda b: b["cards"][1].pop("owner"),
            "question_needs_context": lambda b: b["cards"][1].pop("context"),
            "too_many_options": lambda b: b["cards"][0]["options"].extend(
                {"id": f"X{n}", "text": "t"} for n in range(26)),
            "session_and_ask_go_together": lambda b: b["cards"][0].update(ask="Q1"),
            "historical_and_recorded_at_go_together": lambda b: b["cards"][0].update(historical=True),
            "note_goes_with_type_note": lambda b: b["cards"][0].update(note={"level": "fyi"}),
            "supersedes_names_no_other_card": lambda b: b["cards"][0].update(supersedes="A"),
            "answer_does_not_fit_status": lambda b: b["cards"][1].update(answer=b["cards"][0]["answer"]),
            "closed_does_not_fit_status": lambda b: b["cards"][1].update(closed={"note": "n", "at": "x"}),
            "revisit_at_does_not_fit_status": lambda b: b["cards"][1].update(revisit_at="x"),
            "interim_missing": lambda b: b["cards"][1].update(status="interim"),
            "interim_result_goes_with_interim": lambda b: b["cards"][0]["answer"].update(interim_result="confirms"),
            "status_differs_from_history": lambda b: b["cards"][0]["history"].pop(),
            "option_not_on_card": lambda b: b["cards"][0]["answer"].update(option="Q"),
            "option_history_not_a_prefix": lambda b: b["cards"][0].update(option_history=[{
                "at": "x", "given": "g", "options": [{"id": "Z", "text": "t"}]}]),
            "superseded_by_does_not_fit_status": lambda b: b["cards"][0].update(
                closed={"note": "n", "at": "x", "superseded_by": "B"}),
            "superseded_by_names_no_other_card": lambda b: b["cards"][1].update(
                status="superseded", closed={"note": "n", "at": "x", "superseded_by": "B"}),
            "duplicate_of_names_no_other_card": lambda b: b["cards"][1].update(
                status="duplicate", closed={"note": "n", "at": "x", "duplicate_of": "Q"}),
            "follows_names_no_card": lambda b: b["cards"][0].update(follows="Q"),
            "parent_is_not_a_top_level_card_of_the_session": lambda b: b["cards"][1].update(
                session="s", ask="Q1", parent="A"),
        }
        for code, change in cases.items():
            with self.subTest(code=code):
                self.assertIn(code, self.broken(change))

    def test_a_write_that_breaks_a_rule_is_refused_and_changes_nothing(self):
        before = self.path.read_text(encoding="utf-8")
        with self.assertRaises(Exception) as caught:
            store.mutate(self.session(), lambda body: body["cards"][0].update(follows="Q"))
        self.assertEqual(caught.exception.code, "validation_failed")
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)

    def session(self):
        """Return a session on the scratch log."""
        return load("session").Session(self.path, self.env, lambda: self.now)

    def test_concurrent_writers_keep_every_card_and_unique_letters(self):
        cards = load("cards")

        def add(number):
            def change(body):
                body["cards"].append({"letter": cards.next_letter(body["cards"]), "type": "note", "blocking": False,
                                      "question": f"Race {number}", "status": "open",
                                      "created": "2026-12-27T10:00:00-05:00",
                                      "history": [{"status": "open", "at": "2026-12-27T10:00:00-05:00", "actor": None}],
                                      "note": {"level": "fyi"}, "archived_at": None, "followed_up_at": None})
            store.mutate(self.session(), change)
        threads = [threading.Thread(target=add, args=(number,)) for number in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        letters = [card["letter"] for card in self.body()["cards"]]
        self.assertEqual((len(letters), len(set(letters))), (8, 8))
