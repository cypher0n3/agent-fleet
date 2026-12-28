"""The seat watcher's real ports over a fake herdr skill: the listings, the stream, and the skill lookup."""

import unittest
from pathlib import Path
from types import SimpleNamespace

from agent_fleet_lib.errors import FleetError

from .daemon_support import daemon_ports
from .seat_support import HerdrSkillCase, seat_ports


def fault(message="refused"):
    """Return an error of the herdr skill."""
    return FleetError("internal_error", message)


class FakeStream:
    """Stands in for the herdr skill's `EventStream`."""

    def __init__(self, error=None):
        self.error, self.closed = error, False

    def next(self, timeout):
        """Return an event, or fail."""
        if self.error:
            raise self.error
        return {"event": "pane_created", "timeout": timeout}

    def close(self):
        """Note the close."""
        self.closed = True


class FakeKit:
    """Stands in for the herdr skill's runner and its events module."""

    def __init__(self, rows=None, panes=None, stream=None):
        self.rows, self.panes, self.stream, self.asked = rows, panes, stream, []
        self.runner = SimpleNamespace(HerdrRunner=self.herdr_runner, list_agents=self.list_agents)
        self.text = "screen"
        self.events = SimpleNamespace(socket_path=self.socket_path, subscribe=self.subscribe)

    def herdr_runner(self, environ):
        """Return the runner."""
        return SimpleNamespace(environ=environ, run=self.run, read_text=self.read_text)

    def read_text(self, argv):
        """Answer `pane read`, or fail."""
        self.asked.append(argv)
        if isinstance(self.text, Exception):
            raise self.text
        return self.text

    def run(self, argv):
        """Answer `pane list`."""
        self.asked.append(argv)
        if isinstance(self.panes, Exception):
            raise self.panes
        return self.panes

    def list_agents(self, _runner):
        """Return the rows, or fail."""
        if isinstance(self.rows, Exception):
            raise self.rows
        return self.rows

    def socket_path(self, environ, home):
        """Return where the socket would be."""
        self.asked.append((dict(environ), home))
        return home / "herdr.sock"

    def subscribe(self, path):
        """Return the stream, or fail."""
        self.asked.append(path)
        if isinstance(self.stream, Exception):
            raise self.stream
        return self.stream


class PortTests(unittest.TestCase):
    """HerdrSeats over a fake kit."""

    def seats(self, kit, environ=None):
        """Return the port over `kit`."""
        return seat_ports.HerdrSeats(kit, kit.events, {"HOME": "/home/me/"} if environ is None else environ)

    def test_the_agent_listing_is_the_runners(self):
        self.assertEqual(self.seats(FakeKit(rows=[{"name": "a"}])).agents(), [{"name": "a"}])

    def test_a_failed_listing_is_herdr_down(self):
        with self.assertRaises(daemon_ports.HerdrDown):
            self.seats(FakeKit(rows=fault())).agents()

    def test_the_panes_are_the_ids_of_the_pane_list(self):
        kit = FakeKit(panes={"result": {"panes": [{"pane_id": "w1:p1"}, {"pane_id": "w1:p2"}]}})
        self.assertEqual(self.seats(kit).panes(), {"w1:p1", "w1:p2"})
        self.assertEqual(kit.asked, [["pane", "list"]])

    def test_a_pane_list_that_fails_or_has_another_shape_is_herdr_down(self):
        for panes in (fault("no herdr"), {}, {"result": {"panes": [{}]}}, {"result": {"panes": 3}}):
            with self.subTest(panes=panes):
                with self.assertRaises(daemon_ports.HerdrDown):
                    self.seats(FakeKit(panes=panes)).panes()

    def test_the_screen_is_the_visible_text_of_the_pane_and_none_when_unreadable(self):
        kit = FakeKit()
        self.assertEqual(self.seats(kit).screen("w1:p1"), "screen")
        self.assertEqual(kit.asked, [["pane", "read", "w1:p1", "--source", "visible"]])
        kit.text = fault()
        self.assertIsNone(self.seats(kit).screen("w1:p1"))

    def test_a_subscription_goes_to_the_socket_under_the_home_folder(self):
        stream = FakeStream()
        kit = FakeKit(stream=stream)
        port = self.seats(kit).subscribe()
        self.assertEqual(kit.asked[-1], Path("/home/me/herdr.sock"))
        self.assertEqual(port.next(5), {"event": "pane_created", "timeout": 5})
        port.close()
        self.assertTrue(stream.closed)

    def test_a_blank_home_falls_back_to_the_users_home(self):
        kit = FakeKit(stream=FakeStream())
        self.seats(kit, {"HOME": " "}).subscribe()
        self.assertEqual(kit.asked[-1], Path.home() / "herdr.sock")

    def test_a_refused_subscription_and_a_failed_stream_are_stream_down(self):
        with self.assertRaises(seat_ports.StreamDown):
            self.seats(FakeKit(stream=fault("no socket"))).subscribe()
        port = self.seats(FakeKit(stream=FakeStream(fault("dropped")))).subscribe()
        with self.assertRaises(seat_ports.StreamDown) as caught:
            port.next(1)
        self.assertEqual(str(caught.exception), "dropped")


class LoadTests(HerdrSkillCase):
    """The lookup of the herdr skill."""

    def test_the_kit_and_the_events_module_come_from_the_herdr_skill_next_to_the_tool(self):
        kit, events = seat_ports.load_events(self.tool)
        self.assertEqual(events.__name__, "herdr_lib.events")
        self.assertEqual(kit.runner.__name__, "herdr_lib.runner")

    def test_a_missing_herdr_skill_is_named(self):
        with self.assertRaises(FleetError) as caught:
            seat_ports.load_events(self.dir / "a" / "b" / "c" / "seat_watch.py")
        self.assertEqual((caught.exception.code, caught.exception.subject), ("skill_missing", "herdr"))
