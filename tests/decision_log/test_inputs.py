"""Tests of the input repair: times, options, letters, evidence places, and references.

Cites R-FMT-014, R-FLEET-081, R-FLEET-121, R-FLEET-240 (times), R-FLEET-086, R-FLEET-087 (options), R-FLEET-077,
R-FLEET-089, R-FLEET-085 (case and escaped breaks), R-FMT-029 (evidence places, typed references), R-FMT-018,
R-FMT-019 (addresses), OQ-05 (repair first, then a retryable refusal).
"""

import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from agent_fleet_lib.errors import FleetError

from .support import load

fixes, options, when = load("fixes"), load("options"), load("when")
Session = load("session").Session

ZONE = timezone(timedelta(hours=-5))
NOW = datetime(2026, 12, 27, 10, 0, 0, tzinfo=ZONE)


def session(env=None, log_id="alpha"):
    """Return a session with a fixed clock."""
    found = Session(Path("x.yaml"), {"FLEET_MONITOR_FLEET": "alpha"} if env is None else env, lambda: NOW)
    found.log_id = log_id
    return found


class WhenTests(unittest.TestCase):
    """Timestamps, dates, and durations."""

    def test_timestamp_forms(self):
        cases = {
            "2026-12-01": datetime(2026, 12, 1, 0, 0, 0, tzinfo=ZONE),
            "2026-12-01 09:30": datetime(2026, 12, 1, 9, 30, tzinfo=ZONE),
            "2026-12-01T09:30:15Z": datetime(2026, 12, 1, 9, 30, 15, tzinfo=timezone.utc),
            "2026-12-01t09:30:15.123456+0200": datetime(2026, 12, 1, 9, 30, 15, tzinfo=timezone(timedelta(hours=2))),
            "2026-12-01T09:30-05": datetime(2026, 12, 1, 9, 30, tzinfo=ZONE),
            "2026-12-01T09:30:00-05:30": datetime(2026, 12, 1, 9, 30,
                                                  tzinfo=timezone(timedelta(hours=-5, minutes=-30))),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(when.parse_past(text, NOW), expected)

    def test_durations(self):
        self.assertEqual(when.duration("90m"), timedelta(minutes=90))
        self.assertEqual(when.duration(" 2 D "), timedelta(days=2))
        self.assertIsNone(when.duration("soon"))
        self.assertEqual(when.parse("24h", NOW), NOW + timedelta(hours=24))
        self.assertEqual(when.parse("2026-12-28", NOW), datetime(2026, 12, 28, tzinfo=ZONE))
        self.assertEqual(when.parse_past("1h", NOW), NOW - timedelta(hours=1))

    def test_a_date_ends_its_day_for_an_upper_bound(self):
        self.assertEqual(when.parse_past("2026-12-01", NOW, end_of_day=True),
                         datetime(2026, 12, 1, 23, 59, 59, tzinfo=ZONE))
        self.assertEqual(when.parse_past("2026-12-01T10:00", NOW, end_of_day=True),
                         datetime(2026, 12, 1, 10, 0, tzinfo=ZONE))

    def test_bad_times_are_retryable_and_show_the_forms(self):
        for text in ("tomorrow", "2026-13-01", "2026-02-30"):
            with self.subTest(text=text), self.assertRaises(FleetError) as caught:
                when.parse_past(text, NOW)
            self.assertEqual(caught.exception.code, "time_invalid")
            self.assertTrue(caught.exception.retryable)
            self.assertIn("duration", caught.exception.message)

    def test_a_naive_clock_reads_a_zoneless_time_as_utc(self):
        self.assertEqual(when.parse("2026-12-01T09:00", datetime(2026, 1, 1)).tzinfo, timezone.utc)


class OptionTests(unittest.TestCase):
    """Option prefixes, collapsing, and references."""

    def setUp(self):
        self.session = session()
        self.options = options.lettered(["Postgres 15", "Use node", "B-tree"])

    def test_prefixes(self):
        cases = {"(b) x": ("B", "x"), "b) x": ("B", "x"), "B. x": ("B", "x"), "b: x": ("B", "x"),
                 "b- x": ("B", "x"), "option b": ("B", ""), "Option B) x": ("B", "x"), "b)": ("B", ""),
                 "(b)foo": ("B", "foo"), "B-tree": (None, "B-tree"), "A node": (None, "A node"),
                 "plain": (None, "plain")}
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(options.split_prefix(text), expected)

    def test_clean_texts_strips_prefixes_and_collapses_equals(self):
        cleaned = options.clean_texts(self.session, ["(a) One", "b) one ", "Two"])
        self.assertEqual(cleaned, ["One", "Two"])
        self.assertEqual([note["code"] for note in self.session.notes], ["normalized", "normalized", "dropped"])

    def test_too_many_options_are_refused(self):
        with self.assertRaises(FleetError) as caught:
            options.clean_texts(self.session, [f"item {n}" for n in range(27)])
        self.assertEqual(caught.exception.code, "input_invalid")

    def test_references(self):
        cases = {"B": "B", "b": "B", "(c)": "C", "option a": "A", "use node": "B", "  Postgres 15 ": "A",
                 "(b) Use node": "B"}
        for given, expected in cases.items():
            with self.subTest(given=given):
                self.assertEqual(options.resolve(self.session, self.options, given, "--option",
                                                 may_add=True).option, expected)

    def test_a_note_is_made_only_when_the_reference_is_not_the_id(self):
        options.resolve(self.session, self.options, "A", "--option", may_add=False)
        self.assertEqual(self.session.notes, [])
        options.resolve(self.session, self.options, "a", "--option", may_add=False)
        self.assertEqual(self.session.notes[0]["to"], "A")

    def test_near_misses_and_unknown_letters_name_no_option(self):
        for given in ("Postgres 16", "node", "no", "Z", "(z)"):
            with self.subTest(given=given), self.assertRaises(FleetError) as caught:
                options.resolve(self.session, self.options, given, "--option", may_add=False)
            self.assertEqual(caught.exception.code, "option_unknown")
            self.assertIn("A (Postgres 15)", caught.exception.message)

    def test_a_letter_never_adds_an_option_but_a_text_may(self):
        with self.assertRaises(FleetError):
            options.resolve(self.session, self.options, "Z", "--option", may_add=True)
        added = options.resolve(self.session, self.options, "Mongo", "--option", may_add=True)
        self.assertEqual((added.option, added.added_text), ("D", "Mongo"))
        self.assertEqual(self.session.notes[-1]["code"], "created")

    def test_an_empty_reference_names_nothing(self):
        with self.assertRaises(FleetError):
            options.resolve(self.session, self.options, "   ", "--option", may_add=True)

    def test_two_equal_options_make_a_reference_ambiguous(self):
        twin = [{"id": "A", "text": "x"}, {"id": "B", "text": "X"}]
        with self.assertRaises(FleetError) as caught:
            options.resolve(self.session, twin, "x", "--option", may_add=True)
        self.assertEqual(caught.exception.code, "option_ambiguous")
        self.assertEqual(caught.exception.candidates, ["A", "B"])

    def test_the_card_holding_26_options_takes_no_more(self):
        full = options.lettered([f"item {n}" for n in range(26)])
        with self.assertRaises(FleetError):
            options.add(self.session, full, "more")

    def test_listing_with_no_options_suggests_a(self):
        with self.assertRaises(FleetError) as caught:
            options.resolve(self.session, [], "Z", "--option", may_add=False)
        self.assertEqual(caught.exception.remedies[0]["command"], ["--option", "A"])


class FixTests(unittest.TestCase):
    """Escaped breaks, letters, choices, places, references, and addresses."""

    def setUp(self):
        self.session = session()

    def test_escaped_breaks(self):
        self.assertEqual(fixes.text(self.session, "--note", "a\\nb"), "a\nb")
        self.assertEqual(fixes.text(self.session, "--note", "a\\\\nb"), "a\\\\nb")
        self.assertEqual(len(self.session.notes), 1)

    def test_choices(self):
        self.assertEqual(fixes.choice(self.session, "--type", "decision", ("decision", "question")), "decision")
        self.assertEqual(fixes.choice(self.session, "--type", " QUESTION ", ("decision", "question")), "question")
        self.assertEqual(self.session.notes[0]["step"], "case_fold")
        with self.assertRaises(FleetError) as caught:
            fixes.choice(self.session, "--type", "other", ("decision", "question"))
        self.assertEqual(caught.exception.candidates, ["decision", "question"])

    def test_letters_and_citations(self):
        self.assertEqual(fixes.letter(self.session, "LETTER", "alpha:c"), "C")
        self.assertEqual(fixes.letter(self.session, "LETTER", "ab"), "AB")
        self.assertEqual(fixes.letter(self.session, "LETTER", "A"), "A")
        for bad in ("beta:A", "1", "a b"):
            with self.subTest(bad=bad), self.assertRaises(FleetError):
                fixes.letter(self.session, "LETTER", bad)
        with self.assertRaises(FleetError) as caught:
            fixes.letter(self.session, "LETTER", "beta:A")
        self.assertEqual(caught.exception.code, "log_mismatch")

    def test_rulings_and_citations(self):
        self.assertEqual(fixes.ruling(self.session, "12"), 12)
        self.assertEqual(fixes.ruling(self.session, "alpha:12"), 12)
        for bad in ("beta:12", "x", "alpha:x"):
            with self.subTest(bad=bad), self.assertRaises(FleetError):
                fixes.ruling(self.session, bad)

    def test_evidence_places(self):
        cases = {"pane:w1:p2": ("pane", "w1:p2"), "herdr pane w1:p2": ("pane", "w1:p2"),
                 "Session:grill 4": ("session", "grill 4"), "channel #ops": ("channel", "#ops"),
                 "https://example.com/x": ("url", "https://example.com/x"), "file:/a/b": ("file", "/a/b")}
        for given, (kind, ref) in cases.items():
            with self.subTest(given=given):
                self.assertEqual(fixes.evidence_where(self.session, given), {"type": kind, "ref": ref})
        with self.assertRaises(FleetError) as caught:
            fixes.evidence_where(self.session, "somewhere")
        self.assertEqual(caught.exception.candidates, ["channel", "file", "pane", "session", "url"])

    def test_references(self):
        self.assertEqual(fixes.reference(self.session, "T-1"), {"type": "task", "id": "T-1"})
        self.assertEqual(fixes.reference(self.session, "Card:B"), {"type": "card", "id": "B"})
        self.assertEqual(fixes.reference(self.session, "task:T-2"), {"type": "task", "id": "T-2"})
        self.assertEqual(fixes.reference(self.session, "x:y"), {"type": "task", "id": "x:y"})
        for bad in ("", "card:"):
            with self.subTest(bad=bad), self.assertRaises(FleetError):
                fixes.reference(self.session, bad)

    def test_require(self):
        fixes.require("x", "--reason", "TEXT")
        with self.assertRaises(FleetError) as caught:
            fixes.require(None, "--reason", "TEXT")
        self.assertEqual(caught.exception.remedies[0]["command"], ["--reason", "TEXT"])

    def test_addresses(self):
        self.assertEqual(self.session.address("Captain", "--owner"), "captain@alpha")
        self.assertEqual(self.session.address("lead@beta", "--owner"), "lead@beta")
        self.assertEqual(len(self.session.notes), 1)
        with self.assertRaises(FleetError) as caught:
            self.session.recorder(None)
        self.assertEqual(caught.exception.remedies[0]["command"], ["--by", "NAME@FLEET"])
        self.assertEqual(self.session.recorder("operator"), {"name": "operator", "fleet": "alpha", "type": "human"})
        for bad in ("bad name", "A@"):
            with self.subTest(bad=bad), self.assertRaises(FleetError) as caught:
                self.session.address(bad, "--owner")
            self.assertEqual(caught.exception.details["switch"], "--owner")

    def test_a_bare_name_needs_a_fleet(self):
        bare = session({}, log_id=None)
        with self.assertRaises(FleetError):
            bare.address("x", "--by")
        self.assertEqual(bare.address("x@y", "--by"), "x@y")
        self.assertIsNone(bare.fleet())
        self.assertEqual(session({}, log_id="quartermaster").fleet(), "quartermaster")
        self.assertIsNone(session({}, log_id="bad.id").fleet())

    def test_the_pane(self):
        self.assertIsNone(self.session.pane())
        self.assertEqual(session({"HERDR_PANE_ID": "w1:p1"}).pane(), "w1:p1")
