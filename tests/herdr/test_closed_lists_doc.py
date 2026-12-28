"""Tests that the published herdr closed lists equal the lists in the specification.

Cites R-STATE-007 and R-STATE-016 (the closed lists of outcomes, reasons, and states are the specification's, and a
report's `reason` is always one of them), R-STATE-021 (the dead reasons are closed lists, one for each dead state),
R-IMPL-005 (a list in code and the list in `state-machines-herdr.md` are checked against each other).
"""

import re
import unittest
from pathlib import Path

from agent_fleet_lib.closed_lists import ALL

DOC = Path(__file__).resolve().parents[2] / "docs" / "specs" / "state-machines-herdr.md"
NAME = re.compile(r"`([a-z_]+)`")


def section(text: str, heading: str) -> str:
    """Return the text under a heading, up to the next heading of the same or a higher level."""
    level = len(heading) - len(heading.lstrip("#"))
    start = text.index(heading + "\n")
    rest = text[start + len(heading):]
    end = re.search(rf"^#{{1,{level}}} ", rest, re.M)
    return rest[:end.start()] if end else rest


def bullet_heads(text: str) -> list[str]:
    """Return the backticked names before the first colon of each top-level bullet that has a colon."""
    names = []
    for line in text.splitlines():
        if line.startswith("- ") and ": " in line and " to `" not in line:
            names.extend(NAME.findall(line.partition(": ")[0]))
    return names


class DocListTests(unittest.TestCase):
    """Each published list against the document."""

    @classmethod
    def setUpClass(cls):
        cls.text = DOC.read_text(encoding="utf-8")

    def test_the_outcomes_are_the_documents_states_of_the_send_machine(self):
        found = [name for name in bullet_heads(section(self.text, "## Send Outcomes").partition("### Reasons")[0])
                 if name != "attempt"]
        self.assertEqual(sorted(found), sorted(ALL["send_outcomes"]))

    def test_the_reasons_are_the_documents_reasons(self):
        found = bullet_heads(section(self.text, "### Reasons"))
        self.assertEqual(sorted(set(found)), sorted(ALL["send_reasons"]))

    def test_the_saved_message_states_are_the_documents(self):
        found = bullet_heads(section(self.text, "## Saved Message").partition("The transitions are:")[0])
        self.assertEqual(sorted(found), sorted(ALL["saved_message_states"]))

    def test_the_dead_reasons_are_the_documents_for_each_dead_state(self):
        text = section(self.text, "## Saved Message")
        unsent = re.search(r"For `dead_unsent` they are (.*)\.", text).group(1)
        possibly = re.search(r"For `dead_possibly_delivered` they are (.*)\.", text).group(1)
        self.assertEqual(sorted(NAME.findall(unsent.partition("(")[0] + unsent.partition(")")[2])),
                         sorted(ALL["dead_unsent_reasons"]))
        self.assertEqual(sorted(NAME.findall(possibly)), sorted(ALL["dead_possibly_delivered_reasons"]))

    def test_the_steering_and_event_lists_are_the_documents(self):
        text = section(self.text, "### Closed Lists")
        lines = {key: NAME.findall(line) for line in text.splitlines()
                 for key in ("steering method", "steering result", "queued row", "log events") if key in line}
        self.assertEqual(sorted(lines["steering method"]), sorted(ALL["steer_methods"]))
        self.assertEqual(sorted(lines["steering result"]), sorted(ALL["steer_results"]))
        self.assertEqual(sorted(lines["queued row"]), sorted(ALL["queued_row_states"]))
        self.assertEqual(sorted(lines["log events"]), sorted(ALL["deliverer_events"]))


if __name__ == "__main__":
    unittest.main()
