"""A herdr socket API event subscription: one `events.subscribe` request, then one JSON event per line.

Satisfies R-FLEET-005 (a seat watcher learns of a pane or agent change from herdr's events, and falls back to
polling `herdr agent list` when this stream fails), R-STATE-016 (a failure is the error code `event_stream_error`,
a `FleetError` with a remedy), R-IMPL-005 (a test serves the protocol on a real Unix socket). The agent-fleet seat
watcher imports `socket_path`, `subscribe`, `EventStream`, `EventStreamError`, and `SEAT_EVENTS` from this module.
"""

from __future__ import annotations

import json
import socket
from collections.abc import Mapping
from pathlib import Path

from agent_fleet_lib.errors import FleetError, remedy

# The seat lifecycle events herdr offers; it has no agent_started, so pane.agent_detected stands in.
SEAT_EVENTS = ("pane.created", "pane.closed", "pane.exited", "pane.agent_detected", "workspace.closed")
REQUEST_ID = "seat-watch"
ACK_TIMEOUT = 5.0
# The longest event line read; a longer one is a broken stream, never an event to buffer without end.
MAX_EVENT_BYTES = 1 << 20


class EventStreamError(FleetError):
    """The herdr socket refused the subscription, failed, closed, or sent something that is not an event."""

    def __init__(self, message: str, subject: object = None) -> None:
        super().__init__("event_stream_error", message, subject=subject,
                         remedies=[remedy("poll herdr agent list instead, then retry the subscription")])


class EventStream:
    """Newline-delimited JSON events read from a subscribed socket."""

    def __init__(self, sock: socket.socket) -> None:
        self._sock = sock
        self._buffer = b""

    def next(self, timeout: float) -> dict | None:
        """Return the next event, or None when none arrives within `timeout` seconds; a dropped stream raises."""
        while b"\n" not in self._buffer:
            try:
                self._sock.settimeout(max(timeout, 0.001))
                chunk = self._sock.recv(65536)
            except TimeoutError:
                return None
            except OSError as error:
                raise EventStreamError(f"herdr event stream failed: {error}") from error
            if not chunk:
                raise EventStreamError("herdr closed the event stream")
            self._buffer += chunk
            if b"\n" not in self._buffer and len(self._buffer) > MAX_EVENT_BYTES:
                raise EventStreamError(f"herdr sent an event line longer than {MAX_EVENT_BYTES} bytes")
        line, self._buffer = self._buffer.split(b"\n", 1)
        try:
            event = json.loads(line)
        except ValueError as error:
            raise EventStreamError(f"herdr sent an invalid event: {error}") from error
        if not isinstance(event, dict):
            raise EventStreamError("herdr sent an event that is not an object")
        return event

    def close(self) -> None:
        """Close the socket."""
        self._sock.close()


def socket_path(env: Mapping[str, str], home: Path) -> Path:
    """Return `$HERDR_SOCKET_PATH`, else herdr's default socket under `$XDG_CONFIG_HOME`, else `~/.config`."""
    if env.get("HERDR_SOCKET_PATH"):
        return Path(env["HERDR_SOCKET_PATH"])
    base = env.get("XDG_CONFIG_HOME", "").strip()
    return (Path(base) if base else home / ".config") / "herdr" / "herdr.sock"


def subscribe(path: Path, kinds: tuple[str, ...] = SEAT_EVENTS) -> EventStream:
    """Connect to the herdr socket, subscribe to `kinds`, and return the stream once herdr acknowledges."""
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    request = {"id": REQUEST_ID, "method": "events.subscribe",
               "params": {"subscriptions": [{"type": kind} for kind in kinds]}}
    stream = EventStream(sock)
    try:
        sock.settimeout(ACK_TIMEOUT)
        sock.connect(str(path))
        sock.sendall(json.dumps(request).encode() + b"\n")
        ack = stream.next(ACK_TIMEOUT)
    except (OSError, EventStreamError) as error:
        stream.close()
        raise EventStreamError(f"cannot subscribe to herdr events at {path}: {error}", str(path)) from error
    if not ack or ack.get("id") != REQUEST_ID or (ack.get("result") or {}).get("type") != "subscription_started":
        stream.close()
        raise EventStreamError(f"herdr refused the event subscription: {ack}", str(path))
    return stream
