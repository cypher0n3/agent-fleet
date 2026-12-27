"""Tests of the herdr event stream, over a real Unix socket.

Cites R-FLEET-005 (a seat watcher learns of a change from herdr's events and falls back to polling when the stream
fails), R-STATE-016 (a failure is the error code `event_stream_error` with a remedy), R-IMPL-005 (the protocol is
served on a real socket).
"""

import contextlib
import json
import socket
import tempfile
import threading
import unittest
from pathlib import Path

from herdr_lib import events


class Server:
    """A one-connection herdr socket that answers the subscription and then plays a script of raw bytes."""

    def __init__(self, test: unittest.TestCase, first: bytes | None, script: list[bytes]) -> None:
        stack = contextlib.ExitStack()
        test.addCleanup(stack.close)
        self.path = Path(stack.enter_context(tempfile.TemporaryDirectory())) / "h.sock"
        self.received = b""
        self.listener = stack.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
        self.listener.bind(str(self.path))
        self.listener.listen(1)
        self.thread = threading.Thread(target=self.serve, args=(first, script), daemon=True)
        self.thread.start()

    def serve(self, first: bytes | None, script: list[bytes]) -> None:
        """Accept one client, read its request, send the ack and the script, then close."""
        connection, _ = self.listener.accept()
        with connection:
            while not self.received.endswith(b"\n"):
                self.received += connection.recv(4096)
            for chunk in ([first] if first is not None else []) + script:
                connection.sendall(chunk)
            if script and script[-1] == b"HOLD":
                threading.Event().wait(0.3)


def ack_line(**changes) -> bytes:
    """Return the line that acknowledges a subscription."""
    body = {"id": events.REQUEST_ID, "result": {"type": "subscription_started"}}
    body.update(changes)
    return json.dumps(body).encode() + b"\n"


class SocketPathTests(unittest.TestCase):
    """socket_path."""

    def test_the_variable_wins_then_xdg_then_the_home_folder(self):
        home = Path("/h")
        self.assertEqual(events.socket_path({"HERDR_SOCKET_PATH": "/x/s.sock"}, home), Path("/x/s.sock"))
        self.assertEqual(events.socket_path({"XDG_CONFIG_HOME": "/cfg"}, home), Path("/cfg/herdr/herdr.sock"))
        self.assertEqual(events.socket_path({"XDG_CONFIG_HOME": " "}, home), home / ".config" / "herdr" / "herdr.sock")


class StreamTests(unittest.TestCase):
    """subscribe and EventStream."""

    def test_subscribing_sends_one_request_for_the_seat_events_and_reads_events(self):
        event = {"type": "pane.created", "pane_id": "w1:p2"}
        server = Server(self, ack_line(), [json.dumps(event).encode() + b"\n"])
        stream = events.subscribe(server.path)
        self.addCleanup(stream.close)
        self.assertEqual(stream.next(2), event)
        request = json.loads(server.received)
        self.assertEqual(request["method"], "events.subscribe")
        self.assertEqual([item["type"] for item in request["params"]["subscriptions"]], list(events.SEAT_EVENTS))

    def test_an_event_in_pieces_is_read_whole_and_no_event_in_time_is_none(self):
        server = Server(self, ack_line(), [b'{"type": "pane.', b'closed"}\n', b"HOLD"])
        stream = events.subscribe(server.path, ("pane.closed",))
        self.addCleanup(stream.close)
        self.assertEqual(stream.next(2), {"type": "pane.closed"})
        self.assertIsNone(stream.next(0.05))

    def test_a_dropped_stream_raises_the_event_stream_error(self):
        server = Server(self, ack_line(), [])
        stream = events.subscribe(server.path)
        self.addCleanup(stream.close)
        with self.assertRaises(events.EventStreamError) as caught:
            stream.next(2)
        self.assertEqual((caught.exception.code, caught.exception.retryable), ("event_stream_error", True))
        self.assertIn("poll herdr agent list", caught.exception.record()["remedies"][0]["label"])

    def test_a_line_that_is_not_json_or_not_an_object_raises(self):
        for line in (b"not json\n", b"[1]\n"):
            server = Server(self, ack_line(), [line])
            stream = events.subscribe(server.path)
            self.addCleanup(stream.close)
            with self.assertRaises(events.EventStreamError):
                stream.next(2)

    def test_an_endless_line_raises_instead_of_filling_memory(self):
        class Endless:
            """A socket that never ends a line."""

            def settimeout(self, _):
                """Ignore the timeout."""

            def recv(self, _):
                """Return more of the same line."""
                return b"x" * (events.MAX_EVENT_BYTES + 1)

        with self.assertRaises(events.EventStreamError):
            events.EventStream(Endless()).next(1)

    def test_a_socket_error_while_reading_raises_the_event_stream_error(self):
        class Broken:
            """A socket that fails as a reset connection does."""

            def settimeout(self, _):
                """Ignore the timeout."""

            def recv(self, _):
                """Fail as a reset connection does."""
                raise ConnectionResetError("reset")

        with self.assertRaises(events.EventStreamError):
            events.EventStream(Broken()).next(1)

    def test_a_refused_or_unanswered_subscription_raises(self):
        for answer in (ack_line(id="other"), ack_line(result={"type": "error"}), b'{"id": "seat-watch"}\n'):
            server = Server(self, answer, [])
            with self.assertRaises(events.EventStreamError):
                events.subscribe(server.path)

    def test_no_socket_raises(self):
        with self.assertRaises(events.EventStreamError):
            events.subscribe(Path(tempfile.gettempdir()) / "no-such-herdr.sock")


if __name__ == "__main__":
    unittest.main()
