"""The stuck-input card inside the daemon."""

from .daemon_support import READY, daemon_ports
from .test_daemon_ladder import LadderCase


def draft(text="a", state="ready"):
    """Return an observation of a captain holding a draft."""
    return daemon_ports.Observation(state, "draft", draft_hash=text * 20)


class StuckTests(LadderCase):
    """Counting, the card, and closing."""

    def setUp(self):
        super().setUp()
        self.policy = daemon_ports.Policy(
            tick_seconds=60, pacing=daemon_ports.Pacing(1, 100, 3), duties=daemon_ports.Duties(100000),
            captains=("captain",), no_idle=daemon_ports.NoIdle(10, 4))
        self.board.given = {}

    def watch(self, observation, minutes=1):
        """Run a tick with this observation of the captain."""
        self.reader.seen = {"captain": observation}
        self.go(minutes=minutes)

    def stuck(self):
        """Return the stored stuck record, or None."""
        return self.stored()["captains"].get("captain", {}).get("stuck")

    def test_a_draft_is_counted_and_its_card_opens_at_the_limit(self):
        self.watch(draft())
        self.assertEqual(self.stuck(), {"state": "counting", "draft_hash": "a" * 20, "ticks": 1, "card_key": None})
        self.watch(draft())
        self.assertEqual(self.cards.opened, [])
        self.watch(draft())
        self.assertEqual(self.stuck()["state"], "card_open")
        self.assertEqual(self.stuck()["card_key"], "stuck-input:captain:" + "a" * 12)
        self.assertIn("3 ticks", self.cards.opened[0][2])
        self.watch(draft())
        self.assertEqual(len(self.cards.opened), 1)

    def test_a_failed_card_is_retried_while_the_draft_stays(self):
        self.cards.open_error = "no log"
        for _ in range(3):
            self.watch(draft())
        self.assertEqual(self.stuck()["state"], "counting")
        self.cards.open_error = None
        self.watch(draft())
        self.assertEqual((self.stuck()["state"], self.stuck()["ticks"]), ("card_open", 4))

    def test_an_empty_box_clears_the_count_and_closes_the_card(self):
        self.watch(draft())
        self.watch(READY)
        self.assertEqual(self.stuck()["state"], "clear")
        for _ in range(3):
            self.watch(draft())
        self.cards.close_error = "no log"
        self.watch(READY)
        self.assertEqual(self.stuck()["state"], "card_open")
        self.cards.close_error = None
        self.watch(READY)
        self.assertEqual(self.cards.closed[-1], ("captain", "stuck-input:captain:" + "a" * 12, "box_empty"))
        self.assertEqual(self.stuck(), {"state": "clear", "draft_hash": None, "ticks": 0, "card_key": None})
        closes = len(self.cards.closed)
        self.watch(READY)
        self.assertEqual(len(self.cards.closed), closes)

    def test_a_changed_draft_restarts_the_count_and_closes_the_old_card_first(self):
        self.watch(draft())
        self.watch(draft("b"))
        self.assertEqual((self.stuck()["draft_hash"], self.stuck()["ticks"]), ("b" * 20, 1))
        for _ in range(2):
            self.watch(draft("b"))
        self.assertEqual(self.stuck()["state"], "card_open")
        self.cards.close_error = "no log"
        self.watch(draft("c"))
        self.assertEqual((self.stuck()["state"], self.stuck()["draft_hash"]), ("card_open", "b" * 20))
        self.cards.close_error = None
        self.watch(draft("c"))
        self.assertEqual(self.cards.closed[-1][2], "draft_changed")
        self.assertEqual((self.stuck()["state"], self.stuck()["draft_hash"], self.stuck()["ticks"]),
                         ("counting", "c" * 20, 1))

    def test_an_unverified_box_a_hung_pane_or_a_missing_captain_changes_nothing(self):
        for _ in range(3):
            self.watch(draft())
        for other in (daemon_ports.Observation("ready", "unverified", "no_frame"),
                      daemon_ports.Observation("blocked"), None):
            self.watch(other)
            self.assertEqual(self.stuck()["state"], "card_open")
        self.assertEqual(self.cards.closed, [])

    def test_without_escalation_nothing_is_counted(self):
        self.escalation = None
        self.watch(draft())
        self.assertIsNone(self.stuck())
