"""The no-idle ladder, missing-captain and board episodes inside the daemon."""

from .daemon_support import READY, DaemonCase, FakeAlerts, FakeCards, FakeEvidence, daemon_ports, sent

WORK = {"captain": {"reasons": [{"code": "work_pending", "subject": "t1"}]}}


class LadderCase(DaemonCase):
    """A daemon with an evidence port and a card port, and a ten minute window."""

    def setUp(self):
        super().setUp()
        self.evidence, self.cards = FakeEvidence(), FakeCards()
        self.alerts = FakeAlerts()
        self.escalation = daemon_ports.Escalation(self.evidence, self.cards, self.alerts)
        self.policy = daemon_ports.Policy(
            tick_seconds=60, pacing=daemon_ports.Pacing(1, 100), duties=daemon_ports.Duties(100000),
            captains=("captain",), no_idle=daemon_ports.NoIdle(10, 4, {"captain": "admiral"}))
        self.events = []
        self.daemon_ = None

    def emit(self, event, subject, data, detail):
        """Record the event the daemon writes."""
        del subject, detail
        self.events.append((event, data))

    def go(self, *reports, minutes=0):
        """Run a tick `minutes` after the last, starting the daemon on the first."""
        self.tick(minutes=minutes)
        self.sender.reports.extend(reports)
        if self.daemon_ is None:
            self.daemon_ = self.started()
        self.daemon_.tick()

    def names(self):
        """Return the names of the events written."""
        return [name for name, _ in self.events]

    def stored_check(self):
        """Return the stored check, or None."""
        return self.stored()["checks"].get("captain:captain")


class OpenTests(LadderCase):
    """Opening and clearing."""

    def test_a_delivered_wake_opens_a_check_and_writes_its_event(self):
        self.go(sent("w1"))
        self.assertEqual(self.names(), ["review_wake"])
        self.assertEqual(self.events[0][1], {"captain": "captain", "reason": "work_pending", "wake_id": "w1"})
        self.assertEqual((self.stored_check()["state"], self.stored_check()["digest"]), ("window_open", "d1"))

    def test_a_retried_wake_writes_a_retry_event(self):
        self.go(sent("w1"))
        self.assertEqual(self.stored_check()["wake_ids"], ["w1"])
        self.tick(minutes=1)
        self.seed(lambda body: body["wakes"].update({"w1": {"actor": "captain", "role": "captain", "reasons": [
            {"code": "work_pending", "subject": "t1"}], "form": "inline", "file": None,
            "first_attempt_at": self.stamp(), "state": "ambiguous"}}))
        self.go(sent("w1"), minutes=1)
        self.assertIn("review_retry", self.names())

    def test_a_fleet_at_its_minimum_or_full_opens_no_check(self):
        for level in ("minimum", "full"):
            with self.subTest(level=level):
                self.evidence.fleet_level = level
                self.daemon_ = None
                self.go(sent("w1"))
                self.assertIsNone(self.stored_check())

    def test_a_daemon_without_escalation_opens_nothing(self):
        self.escalation = None
        self.go(sent("w1"))
        self.assertEqual(self.names(), ["review_wake"])
        self.assertIsNone(self.stored_check())


class WindowTests(LadderCase):
    """Windows and outcomes."""

    def test_a_visible_outcome_resets_the_check(self):
        self.go(sent("w1"))
        self.evidence.seen = "board"
        self.board.given = {}
        self.go(minutes=2)
        self.assertEqual(self.names()[-1], "checked")
        self.assertEqual(self.stored_check()["state"], "reset")
        self.go(minutes=1)
        self.assertIsNone(self.stored_check())

    def test_a_window_with_no_outcome_is_a_miss_and_the_reminder_rides_the_next_wake(self):
        self.go(sent("w1"))
        self.board.given = {}
        self.go(minutes=11)
        self.assertEqual((self.names()[-1], self.stored_check()["state"]), ("miss", "reprompt_owed"))
        self.board.given = WORK
        self.go(sent("w2"), minutes=1)
        self.assertEqual(self.sender.reminders[-1][:13], "No idleness (")
        self.assertEqual((self.stored_check()["state"], self.stored_check()["wake_ids"]), ("window_open", ["w1", "w2"]))

    def test_the_policys_header_and_violation_text_ride_the_wake(self):
        self.policy = daemon_ports.Policy(tick_seconds=60, pacing=daemon_ports.Pacing(
            300, 2, prompts={"header": "Ahoy", "no_idle_violation": "Work."}),
                                          duties=daemon_ports.Duties(100000), captains=("captain",))
        self.go(sent("w1"))
        self.assertEqual(self.sender.bodies[-1].header, "Ahoy")
        self.board.given = {}
        self.go(minutes=11)
        self.board.given = WORK
        self.go(sent("w2"), minutes=1)
        self.assertEqual(self.sender.reminders[-1], "Work.")

    def test_miss_two_notifies_the_admiral_and_retries_a_failed_note(self):
        self.go(sent("w1"))
        self.board.given = {}
        self.go(minutes=11)
        self.board.given = WORK
        self.go(sent("w2"), minutes=1)
        self.board.given = {}
        self.sender.note_error = "refused"
        self.go(minutes=11)
        self.assertEqual((self.stored_check()["state"], len(self.sender.notes)), ("admiral_notified", 1))
        self.assertIn("missed 2 outcome windows", self.sender.notes[0][1])
        self.sender.note_error = None
        self.go(minutes=1)
        self.assertEqual(len(self.sender.notes), 2)
        self.go(minutes=1)
        self.assertEqual(len(self.sender.notes), 2)

    def test_miss_three_opens_the_operator_card_and_a_failed_card_is_retried_until_it_opens(self):
        self.cards.open_error = "no log"
        self.go(sent("w1"))
        self.board.given = {}
        self.go(minutes=11)
        self.board.given = WORK
        self.go(sent("w2"), minutes=1)
        self.board.given = {}
        self.sender.note_error = None
        self.go(minutes=11)
        self.go(minutes=11)
        self.assertEqual((self.stored_check()["state"], self.stored_check()["card"]), ("operator_card_open", "pending"))
        self.assertTrue(len(self.cards.opened) >= 1)
        self.cards.open_error = None
        self.go(minutes=1)
        self.assertEqual(self.stored_check()["card"], "open")
        self.assertEqual(self.cards.opened[-1][1], "no-idle:captain")
        self.evidence.seen = "motion"
        self.cards.close_error = "no log"
        self.go(minutes=1)
        self.assertEqual((self.stored_check()["state"], self.stored_check()["card"]), ("reset", "open"))
        self.cards.close_error = None
        self.go(minutes=1)
        self.assertEqual(self.cards.closed[-1], ("captain", "no-idle:captain", "closed_by_outcome"))
        self.assertEqual(self.stored_check()["card"], "none")
        self.go(minutes=1)
        self.assertIsNone(self.stored_check())


class HungTests(LadderCase):
    """A pane that is blocked or unknown."""

    def test_a_pane_hung_for_a_window_before_any_wake_opens_a_card(self):
        self.reader.seen = {"captain": daemon_ports.Observation("blocked")}
        self.board.given = {}
        self.go()
        self.assertIsNone(self.stored_check())
        self.go(minutes=10)
        self.assertEqual(self.names()[-1], "miss")
        check = self.stored_check()
        self.assertEqual((check["state"], check["card"], check["trigger_reason"]),
                         ("operator_card_open", "open", "hung_unwoken"))
        self.assertIn("before any delivered wake", self.cards.opened[0][2])

    def test_a_pane_that_recovers_forgets_its_hang(self):
        self.reader.seen = {"captain": daemon_ports.Observation("unknown")}
        self.board.given = {}
        self.go()
        self.reader.seen = {"captain": READY}
        self.go(minutes=9)
        self.reader.seen = {"captain": daemon_ports.Observation("unknown")}
        self.go(minutes=2)
        self.assertIsNone(self.stored_check())


class EpisodeTests(LadderCase):
    """The missing-captain and board-unparsable episodes."""

    def episode(self, group, name):
        """Return a stored episode, or None."""
        return self.stored()["episodes"][group].get(name)

    def test_a_captain_missing_for_a_window_opens_one_card_that_refires_and_closes_when_found(self):
        self.reader.seen = {"captain": None}
        self.board.given = {}
        self.go()
        self.assertIsNone(self.episode("missing_captain", "captain"))
        self.go(minutes=10)
        episode = self.episode("missing_captain", "captain")
        self.assertEqual((episode["state"], episode["cards"]), ("missing", ["captain-missing:captain"]))
        self.assertIn("herdr agent rename", self.cards.opened[0][2])
        self.go(minutes=200)
        self.assertEqual(self.episode("missing_captain", "captain")["cards"], ["captain-missing:captain"])
        self.go(minutes=60)
        self.assertEqual(self.episode("missing_captain", "captain")["cards"],
                         ["captain-missing:captain", "captain-missing:captain:1"])
        self.reader.seen = {"captain": READY}
        self.cards.close_error = "no log"
        self.go(minutes=1)
        self.assertEqual(self.episode("missing_captain", "captain")["state"], "found_closing")
        self.cards.close_error = None
        self.go(minutes=1)
        self.assertIsNone(self.episode("missing_captain", "captain"))
        self.assertEqual([item[1] for item in self.cards.closed[-2:]],
                         ["captain-missing:captain", "captain-missing:captain:1"])

    def test_a_failed_card_is_retried_and_an_episode_that_ended_at_once_needs_no_card(self):
        self.reader.seen = {"captain": None}
        self.cards.open_error = "no log"
        self.board.given = {}
        self.go()
        self.go(minutes=10)
        self.go(minutes=1)
        self.assertEqual(len(self.cards.opened), 2)
        self.assertEqual(self.episode("missing_captain", "captain")["cards"], [])

    def test_an_unparsable_board_opens_one_card_and_closes_it_when_the_board_parses_again(self):
        self.board.error = daemon_ports.BoardUnreadable("/b.yaml")
        self.go()
        self.assertEqual(self.cards.opened[0][1], "board-unparsable:captain")
        self.assertIn("last good copy", self.cards.opened[0][2])
        first, second = self.cards.options[0]
        self.assertTrue(first.startswith("Inspect it") and second.startswith("Leave it"))
        self.go(minutes=1)
        self.assertEqual(len(self.cards.opened), 1)
        self.board.error = None
        self.board.given = {}
        self.go(minutes=1)
        self.assertEqual(self.cards.closed[-1][1], "board-unparsable:captain")
        self.assertEqual(self.episode("board_unparsable", "captain"), None)

    def test_the_stale_copy_counts_as_an_unparsable_board(self):
        self.board.given = {"captain": {"reasons": [], "stale": True}}
        self.go()
        self.assertEqual(self.cards.opened[0][1], "board-unparsable:captain")

    def test_without_escalation_there_are_no_episodes(self):
        self.escalation = None
        self.board.error = daemon_ports.BoardUnreadable("/b.yaml")
        self.go()
        self.assertEqual(self.stored()["episodes"], {"hung_pane": {}, "missing_captain": {}, "board_unparsable": {}})
