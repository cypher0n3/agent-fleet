#!/usr/bin/env python3
"""Tests for dates, citations, references, and the Markdown export (R-WORKLOG-002, R-WORKLOG-005)."""

from __future__ import annotations

import unittest
from datetime import date

from agent_fleet_lib.errors import UsageError
from work_log_lib import days, entries, export
from work_log_lib.days import Citation, Day

TODAY = date(2026, 5, 4)


class DaysTest(unittest.TestCase):
    def test_dates(self) -> None:
        for text, expected in (("today", TODAY), (" Yesterday ", date(2026, 5, 3)), ("2026-01-02", date(2026, 1, 2))):
            with self.subTest(text=text):
                self.assertEqual(days.parse_date(text, TODAY), expected)
        for text in ("2026-02-30", "20260102", "soon", ""):
            with self.subTest(text=text), self.assertRaises(UsageError):
                days.parse_date(text, TODAY)

    def test_citations(self) -> None:
        other = Day(date(2026, 5, 1))
        for text, expected in (("3", Citation(Day(TODAY), 3)), ("2026-05-01:12", Citation(other, 12)),
                               ("2026-05-01@usnyc:3", Citation(Day(other.date, "usnyc"), 3))):
            with self.subTest(text=text):
                citation = days.parse_citation(text, Day(TODAY), TODAY)
                self.assertEqual(citation, expected)
                self.assertTrue(str(citation).endswith(text))
        for text in ("0", "x", "2026-05-01:", ":3"):
            with self.subTest(text=text), self.assertRaises(UsageError):
                days.parse_citation(text, Day(TODAY), TODAY)

    def test_references(self) -> None:
        kinds = {"task", "pr", "other"}
        for text, expected in (
                ("task:T-1", {"kind": "task", "id": "T-1"}), ("PR@github:a/b#1", {
                    "kind": "pr", "tracker": "github", "id": "a/b#1"}),
                ("abc1234", {"kind": "other", "id": "abc1234"}), ("card:AB", {"kind": "other", "id": "card:AB"}),
                ("https://example.com/a", {
                    "kind": "other", "id": "https://example.com/a", "url": "https://example.com/a"})):
            with self.subTest(text=text):
                self.assertEqual(entries.parse_ref(text, kinds), expected)

    def test_export(self) -> None:
        full = {"kind": "done", "title": "Built it", "created": "C", "historical": True, "recorded_at": "R",
                "agent": "alice@harbor", "task": "T-1", "repos": ["a", "b"], "body": "One. Two, v1.5.\nThree.",
                "refs": [{"kind": "pr", "tracker": "github", "id": "a/b#1"}, {"kind": "other", "id": "abc"}],
                "appends": [{"at": "A", "by": "bob@harbor", "kind": "landed", "text": "In. Done."},
                            {"at": "B", "by": "bob@harbor", "text": "Ok"}]}
        self.assertEqual(export.markdown([("d:1", full), ("d:2", {"kind": "note", "title": "T", "created": "C"})]),
                         """## Work Log

### d:1 Built it

- Kind: done
- Created: C
- Historical: recorded R
- Agent: alice@harbor
- Task: T-1
- Repos: a, b
- Refs: pr@github:a/b#1, abc

One.
Two, v1.5.
Three.

- A, bob@harbor, landed: In.
  Done.
- B, bob@harbor: Ok

### d:2 T

- Kind: note
- Created: C
""")


if __name__ == "__main__":
    unittest.main()
