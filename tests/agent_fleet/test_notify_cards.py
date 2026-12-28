"""Tests of a note's card: key, content checks, context, the notification body, writing, and reading back.

Cites R-FLEET-162, R-FLEET-167, docs/specs/fleet-notifications.md#sending-a-note and #note-content.
"""

import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from agent_fleet_lib.errors import FleetError, UsageError

from .support import load

cards = load("notify_cards")
notes_mod = load("notify_notes")
CONFIG = notes_mod.Config()
MOMENT = datetime(2026, 12, 27, 15, 4, 5, 123456, tzinfo=timezone(timedelta(hours=-5)))


def exists(text):
    """A fake file system with one file."""
    return text == "/tmp/ci.log"


class KeyTests(unittest.TestCase):
    """The key."""

    def test_the_key_has_a_slugged_sender_and_a_stamp_with_microseconds_and_offset(self):
        self.assertEqual(cards.sender_slug("my agent!!1"), "my-agent-1")
        self.assertEqual(cards.stamp(MOMENT.astimezone(timezone(timedelta(hours=-5)))).count("T"), 1)
        key = cards.note_key("alpha", "Cap tain", MOMENT)
        self.assertRegex(key, r"^note:alpha:Cap-tain:\d{8}T\d{12}[+-]\d{4}$")


class ContentTests(unittest.TestCase):
    """The content checks."""

    def fields(self, **change):
        """Return valid fields with changes."""
        return {"title": "alpha: push blocked", "body": "CI fails.\nNeed approval.", "link": None, **change}

    def test_clean_text_and_a_local_link(self):
        found = cards.check_content(CONFIG, self.fields(title="a\tb\x07c ", body=" x\x07y\r\nz ", link="/tmp/ci.log"),
                                    exists)
        self.assertEqual(found, {"title": "a b c", "body": "xy\nz", "link": "file:///tmp/ci.log"})
        self.assertIsNone(cards.check_content(CONFIG, self.fields(link=""), exists)["link"])

    def test_https_links_pass_and_anything_else_is_refused(self):
        self.assertEqual(cards.link_url("https://x.example/a", exists), "https://x.example/a")
        for link in ("http://x", "https://", "/nowhere", "", "x" * 1001):
            with self.subTest(link=link), self.assertRaises(UsageError) as caught:
                cards.link_url(link, exists)
            self.assertEqual(caught.exception.subject, "link")

    def test_empty_and_long_text_is_refused_with_the_limit(self):
        for change, subject in (({"title": " \t"}, "title"), ({"body": ""}, "body"), ({"title": "t" * 61}, "title"),
                                ({"body": "b" * 301}, "body"), ({"title": None}, "title")):
            with self.subTest(change=change), self.assertRaises(UsageError) as caught:
                cards.check_content(CONFIG, self.fields(**change), exists)
            self.assertEqual(caught.exception.subject, subject)
        with self.assertRaises(UsageError) as caught:
            cards.check_content(CONFIG, self.fields(title="t" * 61), exists)
        self.assertIn("limit is 60", caught.exception.message)

    def test_text_of_another_type_is_read_as_its_text(self):
        self.assertEqual(cards.check_content(CONFIG, self.fields(title=42), exists)["title"], "42")


class TextTests(unittest.TestCase):
    """The card context and the notification body."""

    def test_context_and_body(self):
        self.assertEqual(cards.context("B", "urgent", "https://x", "Captain: c is hung"),
                         "B\n\nLevel: urgent\nLink: https://x\nCaptain: c is hung")
        self.assertEqual(cards.context("B", "fyi", None, None), "B\n\nLevel: fyi")
        self.assertEqual(cards.notice_body("B", "Captain: c is hung", "+1 more since 10:00; see the decision log",
                                           "file:///x"),
                         "B\nCaptain: c is hung\n+1 more since 10:00; see the decision log\nfile:///x")
        self.assertEqual(cards.notice_body("B", None, None, None), "B")


class WriteTests(unittest.TestCase):
    """Writing through the decision log."""

    CARD = cards.Card("alpha", "note:alpha:c:1", "Q", "C", "c@alpha")

    def writer(self, statuses):
        """Return a writer whose runs answer the statuses in order, and the argv list it ran."""
        ran, answers = [], list(statuses)

        def run(argv):
            ran.append(argv)
            return answers.pop(0), "text"

        return cards.DecisionLog(run), ran

    def test_the_card_is_added_with_its_fields(self):
        log, ran = self.writer([0])
        log.write(self.CARD)
        self.assertEqual(ran[0][:3], ["decision_log.py", "add", "Q"])
        self.assertEqual(ran[0][ran[0].index("--owner") + 1], "operator")
        self.assertEqual(ran[0][ran[0].index("--type") + 1], "question")
        self.assertEqual(ran[0][ran[0].index("--key") + 1], "note:alpha:c:1")

    def test_a_missing_log_is_created_and_the_add_repeated(self):
        log, ran = self.writer([1, 0, 0])
        log.write(self.CARD)
        self.assertEqual([item[1] for item in ran], ["add", "init", "add"])
        self.assertEqual(ran[1], ["decision_log.py", "init", "--fleet", "alpha"])

    def test_a_card_that_cannot_be_written_is_card_failed(self):
        for statuses in ([1, 1], [1, 0, 1]):
            log, _ = self.writer(statuses)
            with self.assertRaises(FleetError) as caught:
                log.write(self.CARD)
            self.assertEqual(caught.exception.code, "card_failed")


class FactsTests(unittest.TestCase):
    """Reading a card back as a note."""

    def card(self, **change):
        """Return a stored card."""
        return {"key": "note:alpha:w-1:20261227T150405123456-0500", "level": "fyi",
                "created": "2026-12-27T15:04:05-05:00", **change}

    def test_a_note_card(self):
        found = cards.facts_of(self.card())
        self.assertEqual((found.key, found.level, found.sender), (self.card()["key"], "fyi", "w-1"))
        self.assertEqual(cards.facts_of(self.card(sender="Bond")).sender, "Bond")

    def test_a_damaged_card_is_not_a_note(self):
        for change in ({"key": "note:alpha:w:1"}, {"level": "loud"}, {"created": "soon"}, {"created": "2026-12-27"},
                       {"key": None}):
            self.assertIsNone(cards.facts_of(self.card(**change)))
        self.assertIsNone(cards.facts_of({}))
        self.assertIsInstance(Path("/"), Path)


if __name__ == "__main__":
    unittest.main()
