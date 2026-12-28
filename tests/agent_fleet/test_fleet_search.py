"""Tests of `fleet_search.py` through its command line, and of the readers and the ranking behind it.

Cites R-FLEET-244 to R-FLEET-249 and docs/specs/fleet-search.md.
"""

import io
import os
import runpy
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agent_fleet_lib import yaml_subset

from .support import SCRIPTS_TOOL, FleetCase, inbox, load

cli = load("fleet_search_cli")
items = load("search_items")
places = load("search_places")
hits = load("search_hits")

LOG = """schema: 1
kind: agent-fleet-decision-log
meta:
  id: demo
  created: 2026-12-01T09:00:00-05:00
  updated: 2026-12-01T09:00:00-05:00
  last_ruling: 1
cards:
  - letter: A
    type: question
    key: gate-choice
    question: Which gate runs before merge?
    context: The gate is slow today.
    options:
      - id: A
        text: just ci
      - id: B
        text: make test
    status: answered
    created: 2026-12-01T09:00:00-05:00
    answer:
      option: A
      note: Run the gate first.
      at: 2026-12-02T09:00:00-05:00
  - letter: B
    type: question
    question: Who owns the gate budget?
    status: open
    created: 2026-12-03T09:00:00-05:00
  - letter: C
    type: question
    question: A closed gate card.
    status: withdrawn
    created: 2026-12-04T09:00:00-05:00
    closed:
      note: gone
      at: 2026-12-05T09:00:00-05:00
"""
DAY = """schema: 1
kind: agent-fleet-work-log-day
meta:
  created: 2026-12-10T09:00:00-05:00
  updated: 2026-12-10T10:00:00-05:00
  last_entry: 2
entries:
  - id: 1
    type: done
    title: Landed the gate change
    body: The gate now runs first.
    created: 2026-12-10T09:00:00-05:00
    appends:
      - at: 2026-12-10T10:00:00-05:00
        by: captain@demo
        text: Gate verified twice.
  - id: 2
    type: note
    title: Unrelated
    created: 2026-12-10T09:30:00-05:00
"""
BOARD = """schema: 1
kind: agent-fleet-todo
meta:
  created: 2026-12-01T09:00:00-05:00
  updated: 2026-12-01T09:00:00-05:00
todos:
  - id: fix-gate
    title: Fix the gate
    description: The gate times out.
    status: pending
    created: 2026-12-06T09:00:00-05:00
    refs:
      - type: issue
        id: GATE-7
    subtasks:
      - id: gate-docs
        title: Document the gate
        status: done
        created: 2026-12-07T09:00:00-05:00
        status_history:
          - status: done
            at: 2026-12-08T09:00:00-05:00
  - id: other
    title: Something else
    status: pending
"""


def hit_ids(run):
    """Return the `source:id` of each hit of a run, in order."""
    return [f"{hit['source']}:{hit['id']}" for hit in run.doc["hits"]]


class SearchCase(FleetCase):
    """A fleet with a decision log, a work log, a board, and an inbox."""

    def setUp(self):
        super().setUp()
        data = self.dir / "agents" / "_data"
        (data / "worklog" / "2026-12-usnyc").mkdir(parents=True)
        (data / "decisions.yaml").write_text(LOG, encoding="utf-8")
        (data / "worklog" / "2026-12-usnyc" / "2026-12-10.yaml").write_text(DAY, encoding="utf-8")
        (data / "todos.yaml").write_text(BOARD, encoding="utf-8")
        self.data = data
        self.send("worker1", "The gate is green.", ("--subject", "Gate status"))

    def search(self, *argv, **kwargs):
        """Run `fleet_search.py`."""
        return self.call(*argv, tool=cli, **kwargs)

    def found(self, *argv, **kwargs):
        """Run a search that must exit 0."""
        run = self.search(*argv, **kwargs)
        self.assertEqual(run.status, 0, run.out)
        return run


class SearchTests(SearchCase):
    """The default search over every source."""

    def test_every_source_is_searched_and_each_hit_carries_its_parts(self):
        run = self.found("gate")
        doc = run.doc
        self.assertEqual((doc["fleets"], doc["sources"], doc["patterns"]),
                         (["demo"], ["decision", "worklog", "todos", "mail"], ["gate"]))
        by_id = {f"{hit['source']}:{hit['id']}": hit for hit in doc["hits"]}
        mail_keys = [key for key in by_id if key.startswith("mail:worker1/")]
        self.assertEqual(len(mail_keys), 1)
        self.assertEqual(sorted(by_id), sorted([
            "decision:A", "decision:B", "decision:C", "worklog:2026-12-10@usnyc:1", "todos:fix-gate",
            "todos:gate-docs", *mail_keys]))
        card = by_id["decision:A"]
        self.assertEqual((card["fleet"], card["file"], card["matched_in"]),
                         ("demo", str(self.data / "decisions.yaml"), ["key", "question", "context", "answer.note"]))
        self.assertEqual((card["card"]["letter"], card["matches"]), ("A", 4))
        self.assertEqual(card["matched_lines"][0], "key:1: gate-choice")
        sub = by_id["todos:gate-docs"]
        self.assertEqual(sub["parent"], "fix-gate")
        self.assertNotIn("subtasks", by_id["todos:fix-gate"]["card"])
        mail = [hit for hit in doc["hits"] if hit["source"] == "mail"][0]
        self.assertEqual(mail["inbox"], "worker1")
        self.assertEqual(mail["card"]["text"], "The gate is green.")
        self.assertEqual(mail["card"]["state"], "unread")
        self.assertEqual(doc["summary"]["counts"], {"hits": 7})
        self.assertEqual(doc["summary"]["text"], "7 hits")
        self.assertEqual(list(doc)[-1], "summary")

    def test_hits_rank_by_best_tier_then_score_with_open_items_counting_more(self):
        run = self.found("gate", "--source", "decision,todos")
        self.assertEqual(hit_ids(run), ["todos:fix-gate", "decision:A", "todos:gate-docs", "decision:B", "decision:C"])

    def test_equal_tier_and_score_rank_newest_first_then_undated_last(self):
        header = "schema: 1\nkind: agent-fleet-decision-log\ncards:\n"
        cards = "".join(f"  - letter: {letter}\n    question: gate\n    status: answered\n{created}"
                        for letter, created in (("A", "    created: 2026-12-01T09:00:00-05:00\n"),
                                                ("B", "    created: 2026-12-02T09:00:00-05:00\n"),
                                                ("C", ""), ("D", "    created: junk\n")))
        (self.data / "decisions.yaml").write_text(header + cards, encoding="utf-8")
        self.assertEqual(hit_ids(self.found("gate", "--source", "decision")),
                         ["decision:B", "decision:A", "decision:C", "decision:D"])

    def test_source_narrows_folds_names_and_refuses_unknown_ones(self):
        run = self.found("gate", "--sources", "Mail, WorkLog")
        self.assertEqual(run.doc["sources"], ["worklog", "mail"])
        run = self.found("gate", "--source", "todos", "--source", "mail,todos")
        self.assertEqual(run.doc["sources"], ["todos", "mail"])
        run = self.search("gate", "--source", "cards")
        self.assertEqual((run.status, run.error["code"]), (2, "usage"))
        self.assertEqual(run.error["remedies"][0]["command"][0], "fleet_search.py")

    def test_list_and_count_cover_every_hit_and_cannot_be_combined(self):
        run = self.found("gate", "-l", "--limit", "1", "--source", "decision,todos")
        self.assertEqual(len(run.doc["hits"]), 5)
        self.assertTrue(all(isinstance(hit, str) for hit in run.doc["hits"]))
        run = self.found("gate", "-c", "--limit", "1")
        self.assertEqual(run.doc["counts"], {"decision": 3, "worklog": 1, "todos": 2, "mail": 1})
        self.assertNotIn("hits", run.doc)
        run = self.search("gate", "-l", "-c")
        self.assertEqual((run.status, run.error["code"]), (2, "usage"))

    def test_limit_cuts_hits_and_says_how_many_were_left_out(self):
        run = self.found("gate", "--limit", "2")
        doc = run.doc
        self.assertEqual((len(doc["hits"]), doc["omitted"]), (2, 5))
        self.assertIn("2 of 7 hits listed, 5 left out", doc["summary"]["text"])
        self.assertEqual(doc["summary"]["counts"], {"hits": 7, "listed": 2, "omitted": 5})
        self.assertIn("without --limit", doc["remedies"][0]["label"])
        self.assertNotIn("omitted", self.found("gate", "--limit", "50").doc)
        for bad in ("0", "many"):
            self.assertEqual(self.search("gate", "--limit", bad).status, 2)

    def test_context_lines_follow_the_matched_line(self):
        run = self.found("Gate verified", "-C", "0", "--source", "worklog")
        self.assertEqual(run.doc["hits"][0]["matched_lines"], ["appends.1.text:1: Gate verified twice."])
        self.assertEqual(self.search("gate", "-C", "-1").status, 2)

    def test_context_shows_neighbour_lines_of_a_multi_line_text(self):
        self.send("worker2", "one\ntwo needle\nthree", ("--subject", "Lines"))
        run = self.found("needle", "-C1", "--source", "mail")
        self.assertEqual(run.doc["hits"][0]["matched_lines"], ["text:1- one", "text:2: two needle", "text:3- three"])

    def test_invert_chooses_items_with_no_match_and_they_rank_last(self):
        run = self.found("Landed", "-v", "--source", "worklog")
        hit = run.doc["hits"][0]
        self.assertEqual((hit["id"], hit["matches"], hit["matched_in"], hit["matched_lines"]),
                         ("2026-12-10@usnyc:2", 0, [], []))
        self.assertEqual(len(run.doc["hits"]), 1)

    def test_switches_of_the_matcher(self):
        self.assertEqual(hit_ids(self.found("GATE-7", "--source", "todos")), ["todos:fix-gate"])
        self.assertEqual(hit_ids(self.found("GATE-7", "-s", "--source", "todos")), ["todos:fix-gate"])
        self.assertEqual(hit_ids(self.found("gate-7", "-s", "--source", "todos")), [])
        self.assertEqual(hit_ids(self.found("gate-7", "-s", "-i", "--source", "todos")), ["todos:fix-gate"])
        self.assertEqual(hit_ids(self.found("gate-7", "-is", "--source", "todos")), [])
        self.assertEqual(hit_ids(self.found("GATE-7", "-i", "-S", "--source", "todos")), ["todos:fix-gate"])
        self.assertEqual(hit_ids(self.found("a.e", "-F", "--source", "todos")), [])
        self.assertEqual(hit_ids(self.found("Fix the gate", "-x", "--source", "todos")), ["todos:fix-gate"])
        self.assertEqual(hit_ids(self.found("gat", "-w", "--source", "todos")), [])
        self.assertEqual(hit_ids(self.found("The gate\\nnow", "-U", "--source", "worklog")), [])

    def test_patterns_from_the_positional_and_from_each_synonym_make_one_alternation(self):
        for switch in ("--search", "--query", "--regexp", "-e"):
            run = self.found("Unrelated", switch, "Landed", "--source", "worklog")
            self.assertEqual(run.doc["patterns"], ["Unrelated", "Landed"])
            self.assertEqual(len(run.doc["hits"]), 2)
        self.assertEqual(self.found("--regexp=-docs", "--source", "todos").doc["patterns"], ["-docs"])
        self.assertEqual(self.found("--source", "todos", "--", "-docs").doc["patterns"], ["-docs"])

    def test_no_pattern_and_a_bad_pattern_are_usage_errors_with_an_example(self):
        for argv, subject in (((), "pattern"), (("(",), "(")):
            run = self.search(*argv)
            self.assertEqual((run.status, run.error["code"], run.error["subject"]), (2, "usage", subject))
            self.assertIn("PATTERN", run.error["remedies"][0]["command"])

    def test_an_unknown_switch_is_stripped_with_a_note(self):
        run = self.found("gate", "--source", "worklog", "--bogus", "x")
        self.assertEqual(run.notes[0]["step"], "unknown_key_stripped")


class CaseModeTests(unittest.TestCase):
    """The last of -i, -s, and -S wins."""

    def test_the_last_switch_wins_and_a_document_uses_its_own_flags(self):
        self.assertEqual(cli.case_mode(["-i", "x", "-s"], {}), "sensitive")
        self.assertEqual(cli.case_mode(["--case-sensitive", "--ignore-case"], {}), "ignore")
        self.assertEqual(cli.case_mode(["-wS", "-e", "i"], {}), "smart")
        self.assertEqual(cli.case_mode(["-i", "--", "-s"], {}), "ignore")
        self.assertEqual(cli.case_mode(["--other", "-"], {}), "smart")
        self.assertEqual(cli.case_mode([], {"ignore_case": True}), "ignore")
        self.assertEqual(cli.case_mode([], {"case_sensitive": True}), "sensitive")
        self.assertEqual(cli.case_mode(["--input", "x"], {"smart_case": True}), "smart")
        self.assertEqual(cli.case_mode([], {}), "smart")


class ProblemTests(SearchCase):
    """A file that cannot be read is a problem, listed first, and the exit code is 1."""

    def test_an_old_format_file_is_a_problem_and_the_other_sources_still_answer(self):
        (self.data / "decisions.yaml").write_text("open: []\n", encoding="utf-8")
        run = self.search("gate")
        self.assertEqual(run.status, 1)
        self.assertEqual(list(run.doc)[0], "problems")
        problem = run.doc["problems"][0]
        self.assertEqual((problem["file"], problem["code"]), (str(self.data / "decisions.yaml"), "old_format"))
        self.assertTrue(any(hit["source"] == "todos" for hit in run.doc["hits"]))
        self.assertNotIn("error", run.doc)

    def test_a_file_that_does_not_parse_is_a_yaml_problem(self):
        header = "schema: 1\nkind: agent-fleet-decision-log\n"
        (self.data / "decisions.yaml").write_text(header + "cards: [\n", encoding="utf-8")
        self.assertEqual([item["code"] for item in self.search("gate").doc["problems"]], ["yaml_invalid"])

    def test_a_directory_where_a_file_belongs_is_unreadable(self):
        (self.data / "decisions.yaml").unlink()
        (self.data / "decisions.yaml").mkdir()
        self.assertEqual(self.search("gate").doc["problems"][0]["code"], "file_unreadable")

    def test_malformed_items_are_problems_and_the_good_ones_are_kept(self):
        header = "schema: 1\nkind: agent-fleet-decision-log\n"
        (self.data / "decisions.yaml").write_text(
            header + "cards:\n  - just text\n  - question: no letter\n  - letter: Z\n    question: gate\n",
            encoding="utf-8")
        (self.data / "todos.yaml").write_text(
            "schema: 1\nkind: agent-fleet-todo\ntodos:\n  - title: no id gate\n  - id: ok\n    title: gate\n"
            "    subtasks: nope\n", encoding="utf-8")
        day = self.data / "worklog" / "2026-12-usnyc" / "2026-12-10.yaml"
        day.write_text("schema: 1\nkind: agent-fleet-work-log-day\nentries:\n  - title: gate\n  - id: 4\n"
                       "    title: gate\n", encoding="utf-8")
        run = self.search("gate", "--source", "decision,worklog,todos")
        messages = sorted(item["message"].split(": ", 1)[1] for item in run.doc["problems"])
        self.assertEqual(messages, ["a card has no letter", "a task has no id", "an entry has no id",
                                    "item 1 of cards is not a mapping", "subtasks is not a list"])
        self.assertEqual(len(run.doc["problems"]), 5)
        self.assertEqual(sorted(hit_ids(run)), ["decision:Z", "todos:ok", "worklog:2026-12-10@usnyc:4"])

    def test_cards_that_are_not_a_list_and_a_bad_time_do_not_stop_the_search(self):
        header = "schema: 1\nkind: agent-fleet-decision-log\n"
        (self.data / "decisions.yaml").write_text(header + "cards: 3\n", encoding="utf-8")
        self.assertTrue(self.search("gate").doc["problems"][0]["message"].endswith("cards is not a list"))
        (self.data / "decisions.yaml").write_text(
            header + "cards:\n  - letter: A\n    question: gate\n    created: not a time\n"
            "  - letter: B\n    question: gate\n    created: 2026-12-01T09:00:00\n  - letter: C\n    question: gate\n"
            "    created: 2026-12-01T09:00:00-05:00\n", encoding="utf-8")
        run = self.found("gate", "--source", "decision")
        self.assertEqual(hit_ids(run), ["decision:C", "decision:A", "decision:B"])

    def test_a_bad_message_file_is_a_problem_beside_the_good_ones(self):
        folder = inbox.locate(self.config, "worker1").inbox
        (folder / "broken.md").write_text("no header\n", encoding="utf-8")
        run = self.search("gate", "--source", "mail")
        self.assertEqual((run.status, run.doc["problems"][0]["code"]), (1, "old_format"))
        self.assertEqual(len(run.doc["hits"]), 1)

    def test_duplicate_problems_are_listed_once(self):
        (self.data / "decisions.yaml").write_text("open: []\n", encoding="utf-8")
        run = self.search("gate", "--source", "decision")
        self.assertEqual(len(run.doc["problems"]), 1)


class MailTests(SearchCase):
    """Inboxes: unread and read messages, discovered agents, and never the dead folder."""

    def test_read_and_unread_are_searched_and_dead_is_not(self):
        home = inbox.locate(self.config, "worker1")
        (home.inbox / "dead").mkdir()
        (home.inbox / "dead" / "x.md").write_text("gate gate gate", encoding="utf-8")
        self.send("worker1", "gate read me", ("--subject", "Older",))
        first = sorted(path.stem for path in home.inbox.glob("*.md"))[0]
        os.rename(home.inbox / f"{first}.md", home.read / f"{first}.md")
        run = self.found("gate", "--source", "mail")
        states = sorted(hit["card"]["state"] for hit in run.doc["hits"])
        self.assertEqual(states, ["read", "unread"])
        self.assertFalse(any("dead" in hit["file"] for hit in run.doc["hits"]))

    def test_an_agent_folder_with_no_entry_is_discovered(self):
        (self.dir / "agents" / "stray" / "_inbox").mkdir(parents=True)
        (self.dir / "agents" / "stray" / "_inbox" / "m.md").write_text(
            "---\nschema: 1\nkind: agent-fleet-message\nmessage_kind: message\nid: m\nfrom: captain@demo\n"
            "to: stray@demo\nsent: 2026-12-27T10:00:00-05:00\n---\nstray gate note\n", encoding="utf-8")
        run = self.found("stray gate", "--source", "mail")
        self.assertEqual([hit["inbox"] for hit in run.doc["hits"]], ["stray"])

    def test_an_inbox_outside_the_work_root_is_a_problem(self):
        outside = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, outside)
        os.symlink(outside, self.dir / "agents" / "linked")
        run = self.search("gate", "--source", "mail")
        self.assertEqual(run.status, 1)
        self.assertEqual(run.doc["problems"][0]["code"], "config_invalid")
        self.assertEqual(len(run.doc["hits"]), 1)


class PlaceTests(SearchCase):
    """Where a search looks."""

    def policy(self, fleet, captains, board=None, header=None):
        """Write a fleet's policy and return its folder."""
        folder = self.dir / "xdg" / "agent-fleet" / "fleets" / fleet
        folder.mkdir(parents=True)
        body = {"captains": captains, **({"work": {"todos": board}} if board else {})}
        text = (header or "schema: 1\nkind: agent-fleet-policy\n") + yaml_subset.dumps(body)
        (folder / "policy.yaml").write_text(text, encoding="utf-8")
        return folder

    def other_root(self, name="other"):
        """Write a second work root with a decision card and return it."""
        root = self.dir / name
        (root / "agents" / "_data").mkdir(parents=True)
        (root / "agents" / "_data" / "decisions.yaml").write_text(
            LOG.replace("gate", "valve").replace("letter: B", "letter: Q"), encoding="utf-8")
        return root

    def test_the_policy_board_replaces_the_default_board_for_its_captains_work_root(self):
        self.policy("demo", [{"name": "captain", "work_area": str(self.dir)}], "boards/main.yaml")
        (self.dir / "boards").mkdir()
        (self.dir / "boards" / "main.yaml").write_text(BOARD.replace("fix-gate", "policy-gate"), encoding="utf-8")
        run = self.found("gate", "--source", "todos")
        self.assertEqual(hit_ids(run), ["todos:policy-gate", "todos:gate-docs"])

    def test_a_policy_with_another_work_area_or_no_board_keeps_the_default_board(self):
        self.policy("demo", [{"name": "captain", "work_area": str(self.dir / "elsewhere")}, "x",
                             {"name": "no-area"}, {"work_area": 3}], "boards/main.yaml")
        self.assertEqual(hit_ids(self.found("gate", "--source", "todos"))[0], "todos:fix-gate")

    def test_a_bad_policy_is_a_problem_and_the_defaults_apply(self):
        self.policy("demo", [], header="schema: 1\nkind: agent-fleet-policy\nwork: 3\n")
        (self.dir / "xdg" / "agent-fleet" / "fleets" / "demo" / "policy.yaml").write_text("x: 1\n", encoding="utf-8")
        run = self.search("gate", "--source", "todos")
        self.assertEqual((run.status, run.doc["problems"][0]["code"]), (1, "old_format"))
        self.assertEqual(hit_ids(run)[0], "todos:fix-gate")

    def test_a_named_fleet_is_searched_by_its_captains_work_areas_instead_of_the_current_one(self):
        other = self.other_root()
        self.policy("sea", [{"name": "c", "work_area": str(other)}, {"name": "d", "work_area": str(other)}])
        run = self.found("valve", "--fleet", "sea", "--fleet-name", "SEA")
        self.assertEqual((run.doc["fleets"], len(run.doc["hits"])), (["sea"], 3))
        self.assertTrue(all(hit["fleet"] == "sea" and "other" in hit["file"] for hit in run.doc["hits"]))
        self.assertEqual(self.found("gate", "--fleet", "demo").doc["fleets"], ["demo"])

    def test_the_caller_environment_does_not_leak_into_a_named_fleet(self):
        other = self.other_root()
        self.policy("sea", [{"name": "c", "work_area": str(other)}])
        env = {**self.env, "AGENT_FLEET_CONFIG": str(self.dir / "agents" / "fleet-config.yaml"),
               "FLEET_MONITOR_FLEET": "demo"}
        run = self.found("valve", "--fleet", "sea", env=env)
        self.assertEqual({hit["fleet"] for hit in run.doc["hits"]}, {"sea"})

    def test_an_unknown_fleet_is_an_error_listing_the_known_ones(self):
        self.policy("sea", [{"name": "c", "work_area": str(self.other_root())}])
        run = self.search("gate", "--fleet", "nope")
        self.assertEqual((run.status, run.error["code"]), (1, "invalid_input"))
        self.assertEqual(run.error["candidates"], ["demo", "sea"])

    def test_a_named_fleet_with_no_work_area_is_a_problem_and_a_broken_area_too(self):
        self.policy("empty", [])
        run = self.search("gate", "--fleet", "empty")
        self.assertEqual((run.status, run.doc["problems"][0]["code"]), (1, "config_invalid"))
        self.assertEqual(run.doc["hits"], [])
        self.policy("sea", [{"name": "c", "work_area": str(self.dir / "broken")}])
        (self.dir / "broken" / "agents").mkdir(parents=True)
        (self.dir / "broken" / "agents" / "fleet-config.yaml").write_text(
            "schema: 1\nkind: agent-fleet-config\nroot: 3\n", encoding="utf-8")
        run = self.search("gate", "--fleet", "sea")
        self.assertEqual((run.status, run.doc["problems"][0]["file"]), (1, str(self.dir / "broken")))

    def test_all_fleets_searches_the_current_one_and_each_policy_fleet_once(self):
        other = self.other_root()
        self.policy("sea", [{"name": "c", "work_area": str(other)}])
        self.policy("empty", [])
        self.policy("demo", [{"name": "captain", "work_area": str(self.dir)}])
        run = self.found("gate|valve", "--all-fleets", "-l")
        self.assertEqual(run.doc["fleets"], ["demo", "sea"])
        self.assertTrue(all("/" in hit.split(":")[0] for hit in run.doc["hits"]))
        self.assertTrue(any(hit.startswith("sea/") for hit in run.doc["hits"]))
        run = self.found("gate|valve", "--all-fleets", "-c")
        self.assertEqual(run.doc["counts"]["decision"], 6)

    def test_outside_a_fleet_the_per_user_files_are_searched_under_the_name_user(self):
        work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, work)
        share = work / "share"
        (share / "decision-log").mkdir(parents=True)
        (share / "decision-log" / "decisions.yaml").write_text(LOG, encoding="utf-8")
        (share / "work-log" / "2026-12-usnyc").mkdir(parents=True)
        (share / "work-log" / "2026-12-usnyc" / "2026-12-10.yaml").write_text(DAY, encoding="utf-8")
        (work / "todos.yaml").write_text(BOARD, encoding="utf-8")
        env = {"HOME": str(work), "XDG_CONFIG_HOME": str(work / "xdg"), "XDG_DATA_HOME": str(share)}
        run = self.found("gate", "-c", env=env, cwd=work)
        self.assertEqual((run.doc["fleets"], run.doc["counts"]),
                         (["user"], {"decision": 3, "worklog": 1, "todos": 2, "mail": 0}))
        shown = self.found("gate", env={**env, "XDG_DATA_HOME": ""}, cwd=work)
        self.assertEqual(shown.doc["hits"][0]["fleet"], "user")
        named = {"DECISION_LOG_FILE": str(share / "decision-log" / "decisions.yaml"),
                 "WORK_LOG_ROOT": str(share / "work-log"), "TODOS_FILE": str(work / "todos.yaml"), "HOME": str(work),
                 "XDG_CONFIG_HOME": str(work / "xdg"), "XDG_DATA_HOME": str(work / "none")}
        self.assertEqual(self.found("gate", "-c", env=named, cwd=work).doc["counts"]["decision"], 3)
        self.policy("sea", [{"name": "c", "work_area": str(self.other_root())}])
        env["XDG_CONFIG_HOME"] = str(self.dir / "xdg")
        run = self.found("gate|valve", "--all-fleets", "-c", env=env, cwd=work)
        self.assertEqual(run.doc["fleets"], ["user", "sea"])

    def test_a_missing_named_configuration_is_an_error_and_not_a_user_search(self):
        run = self.search("gate", "--config", str(self.dir / "nope.yaml"))
        self.assertEqual(run.error["code"], "config_missing")

    def test_work_log_root_of_the_configuration_is_used(self):
        elsewhere = self.dir / "elsewhere"
        shutil.move(self.data / "worklog", elsewhere)
        config = self.dir / "agents" / "fleet-config.yaml"
        config.write_text(config.read_text(encoding="utf-8") + f"work_log:\n  root: {elsewhere}\n", encoding="utf-8")
        self.assertEqual(len(self.found("Landed", "--source", "worklog").doc["hits"]), 1)

    def test_old_and_folder_noise_in_the_work_log_is_skipped(self):
        root = self.data / "worklog"
        (root / "notes").mkdir()
        (root / "README.md").write_text("gate", encoding="utf-8")
        (root / "2026-11-usnyc").write_text("gate", encoding="utf-8")
        (root / "2026-12-usnyc" / "notes.txt").write_text("gate", encoding="utf-8")
        self.assertEqual(len(self.found("Landed", "--source", "worklog").doc["hits"]), 1)


class ItemTests(unittest.TestCase):
    """The pure parts of an item."""

    def test_text_and_time_helpers(self):
        self.assertEqual([items.card_item(Path("x"), {"letter": value}) is None for value in ("A", 3, True, None)],
                         [False, False, True, True])
        self.assertIsNone(items.latest())
        self.assertIsNone(items.moment(3))


class EntryScriptTests(SearchCase):
    """The script file runs the same command line."""

    def test_the_script_prints_the_document_and_exits_with_its_status(self):
        out = io.StringIO()
        env = {**os.environ, **self.env}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(sys, "argv", ["fleet_search.py", "gate", "-c"]), \
                mock.patch.object(sys, "stdout", out), mock.patch.object(os, "getcwd", return_value=str(self.dir)), \
                self.assertRaises(SystemExit) as stop:
            runpy.run_path(str(SCRIPTS_TOOL / "fleet_search.py"), run_name="__main__")
        self.assertEqual(stop.exception.code, 0)
        self.assertEqual(yaml_subset.loads(out.getvalue())["counts"]["decision"], 3)

    def test_importing_the_script_runs_nothing(self):
        found = runpy.run_path(str(SCRIPTS_TOOL / "fleet_search.py"), run_name="fleet_search")
        self.assertTrue(callable(found["main"]))

    def test_main_reads_the_process_arguments_when_given_none(self):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["fleet_search.py", "gate", "-c"]):
            status = cli.main(None, out, io.StringIO(), self.process())
        self.assertEqual(status, 0)

    def process(self):
        """Return a process that reads the scratch fleet."""
        return load("mail_cli").Process(self.env, self.dir)


if __name__ == "__main__":
    unittest.main()
