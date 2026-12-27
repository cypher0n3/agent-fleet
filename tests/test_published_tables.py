"""The published tables equal the code (R-STATE-007, R-OUT-015, R-FMT-026).

The specification publishes each state machine as lists in one fixed form (docs/specs/state-machines.md
"Published Tables and Their Test"), the exit-code table in docs/specs/output-contracts.md, and the file
kinds in docs/specs/file-formats.md. This test reads them and fails when they differ from the code.
Also cites R-STATE-001 to R-STATE-004, R-STATE-015, R-STATE-036.
"""

import os
import re
import unittest
from pathlib import Path

from agent_fleet_lib import exit_codes, file_kinds
from agent_fleet_lib import machine_tables as tables

SPECS = Path(os.environ.get("AGENT_FLEET_SPECS", Path(__file__).resolve().parents[1] / "docs" / "specs"))
NAME = re.compile(r"`([\w*]+)`")
GROUP = r"((?:`[\w*]+`(?: or )?)+)"
TRANSITION = re.compile(rf"^- {GROUP} to {GROUP} on {GROUP}")
STATE = re.compile(r"^- `(\w+)`:")


PENDING = {
    "agent_lifecycle.LIFECYCLE": "agent-fleet", "wake_cycle.WAKE_TICK": "agent-fleet",
    "reasons.ROUTINE_DUTIES": "agent-fleet", "mail.WAKE_FILE": "agent-fleet", "mail.INBOX_MESSAGE": "agent-fleet",
    "alerts.ALERT": "agent-fleet", "noidle.CHECK": "agent-fleet", "noidle.EPISODE": "agent-fleet",
    "captain_cards.STUCK_INPUT": "agent-fleet", "degraded.DAEMON": "agent-fleet", "watchlist.WATCH": "agent-fleet",
    "notify.NOTIFICATION": "agent-fleet", "board.POOL_UNIT": "agent-fleet", "trust.TRUST": "agent-fleet",
    "budget_watch_state.READING": "agent-fleet", "budget_watch_state.ALERT": "agent-fleet",
    "outcomes.SEND_OUTCOME": "herdr", "pending.SAVED_MESSAGE": "herdr", "handoff.DELIVERER": "herdr",
    "claims.CLAIM": "task-management",
}
"""Machines the specification publishes whose tables belong to a skill unit that is not built yet, each with its
owning skill. A machine is on this list or in `machine_tables.PUBLISHED`; moving one means editing both."""


def list_items(lines):
    """Return the list items of a section, each with its wrapped continuation lines joined on."""
    items = []
    for line in lines:
        if line.startswith("- "):
            items.append(line)
        elif items and line.startswith("  ") and line.strip():
            items[-1] += " " + line.strip()
    return items


def machine_sections(text):
    """Return `{module.NAME: lines}` for each `Machine:` line, up to the next heading."""
    found, current = {}, None
    for line in text.splitlines():
        match = re.match(r"^Machine: `([\w.]+)`", line)
        if match:
            current = found.setdefault(match.group(1), [])
        elif line.startswith("#"):
            current = None
        elif current is not None:
            current.append(line)
    return found


def parse_machine(lines):
    """Return the published states, finals, waiting states, transitions, and entries of one section."""
    states, final, waiting, transitions, entries = [], set(), set(), set(), set()
    pending = []
    for item in list_items(lines):
        move = TRANSITION.match(item)
        if move:
            pending.append(tuple(NAME.findall(part) for part in move.groups()))
            continue
        state = STATE.match(item)
        if state:
            name = state.group(1)
            if name in states:  # a later list of the section, such as the setters, names the states again
                continue
            states.append(name)
            if "Final." in item:
                final.add(name)
            if "Waits:" in item:
                waiting.add(name)
    for sources, targets, events in pending:
        for source in states if "*" in sources else sources:
            for target in states if "*" in targets else targets:
                for event in events:
                    if source in states:
                        transitions.add((source, target, event))
                    else:
                        entries.add((event, target))
    return tuple(states), final, waiting, transitions, entries


def exit_code_rows(text):
    """Return `(code, name, meaning)` rows of the published exit-code section."""
    section = text[text.index("## Exit Codes"):text.index("## Kickoff Document")]
    rows = []
    for line in section.splitlines():
        match = re.match(r"- `(\d+)`, `(\w+)`: (.*)\.$", line)
        if match:
            rows.append((int(match.group(1)), match.group(2), match.group(3)))
    return sorted(rows)


def lower_first(text):
    """Return text with its first letter in lowercase, the way the specification writes a sentence part."""
    return text[0].lower() + text[1:]


FIXTURE = """# Doc

Machine: `m.TABLE`.

- `a`: first.
  Waits: someone.
- `b`: second.
  Final.
- `c`: third.

The transitions are:

- `absent` to `a` on `create`: start.
- `a` or `c` to `b` on `end` or `stop`: finish.
- `*` to `c` on `reset`.

## Next

- `z`: not part of the machine.
"""


class ParserTests(unittest.TestCase):
    """The parser reads the published form."""

    def test_fixture(self):
        sections = machine_sections(FIXTURE)
        self.assertEqual(list(sections), ["m.TABLE"])
        states, final, waiting, transitions, entries = parse_machine(sections["m.TABLE"])
        self.assertEqual(states, ("a", "b", "c"))
        self.assertEqual((final, waiting), ({"b"}, {"a"}))
        self.assertEqual(entries, {("create", "a")})
        self.assertEqual(transitions, {("a", "b", "end"), ("a", "b", "stop"), ("c", "b", "end"), ("c", "b", "stop"),
                                       ("a", "c", "reset"), ("b", "c", "reset"), ("c", "c", "reset")})

    def test_the_comparison_can_fail(self):
        machine = tables.TASK
        wrong = FIXTURE.replace("m.TABLE", "models.TASK")
        states = parse_machine(machine_sections(wrong)["models.TASK"])[0]
        self.assertNotEqual(states, machine.states)


class PublishedTableTests(unittest.TestCase):
    """The real specification against the code."""

    @classmethod
    def setUpClass(cls):
        cls.sections = {}
        for path in sorted(SPECS.glob("state-machines*.md")):
            cls.sections.update(machine_sections(path.read_text(encoding="utf-8")))

    def test_every_table_is_published(self):
        self.assertFalse(set(tables.PUBLISHED) - set(self.sections),
                         f"not published in {SPECS}: {sorted(set(tables.PUBLISHED) - set(self.sections))}")

    def test_every_published_machine_is_built_or_pending_with_its_owner(self):
        found = set(self.sections)
        unplaced = found - set(tables.PUBLISHED) - set(PENDING)
        self.assertFalse(unplaced, f"published but neither built nor pending: {sorted(unplaced)}")
        self.assertFalse(set(PENDING) & set(tables.PUBLISHED), "a machine is both built and pending")
        self.assertFalse(set(PENDING) - found, f"pending but not published: {sorted(set(PENDING) - found)}")
        self.assertTrue(all(PENDING.values()))

    def test_each_published_machine_equals_its_table(self):
        for key, machine in tables.PUBLISHED.items():
            with self.subTest(machine=key):
                states, final, waiting, transitions, entries = parse_machine(self.sections[key])
                self.assertEqual(states, machine.states)
                self.assertEqual(final, set(machine.final))
                self.assertEqual(waiting, set(machine.waiting))
                self.assertEqual(transitions, {(t.source, t.target, t.event) for t in machine.transitions})
                self.assertEqual(entries, set(machine.entries))

    def test_exit_code_table_equals_the_published_one(self):
        text = (SPECS / "output-contracts.md").read_text(encoding="utf-8")
        code_rows = sorted((row["code"], row["name"], lower_first(row["meaning"]))
                           for row in exit_codes.TABLE["codes"])
        self.assertEqual(exit_code_rows(text), code_rows)

    def test_file_kinds_equal_the_published_list(self):
        text = (SPECS / "file-formats.md").read_text(encoding="utf-8")
        section = text[text.index("### File Kinds"):text.index("## Closed Lists")]
        published = re.findall(r"^- `(agent-fleet-[\w-]+)`:", section, re.MULTILINE)
        self.assertEqual(sorted(published), sorted(file_kinds.KINDS))
