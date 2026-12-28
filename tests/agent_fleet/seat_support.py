"""Fakes for the seat watcher's ports and a case that runs a watcher over a scratch state folder.

Each fake stands in for what a test cannot do against real herdr: fail on demand, hold a scripted listing, and fix
time. The real ports are tested apart (test_seat_ports) and against herdr itself by hand.
"""

import importlib
import shutil
import sys
import tempfile
from pathlib import Path

from .daemon_support import DaemonCase, FakeClock
from .event_support import EventCase, load, monitor_state

seat_watch, seat_ports, seat_watch_cli = load("seat_watch"), load("seat_ports"), load("seat_watch_cli")

FLEET = "demo"
WORKSPACE = "w1"
CAPTAIN = "captain"


def row(name, pane="w1:p2", workspace=WORKSPACE, status="idle", agent="claude", **more):
    """Return one `herdr agent list` row."""
    found = {"name": name, "pane_id": pane, "workspace_id": workspace, "agent": agent, "agent_status": status}
    found.update(more)
    return {key: value for key, value in found.items() if value is not None}


class FakeStream:
    """An event stream that serves what the test queued; once empty, it waits out each timeout."""

    def __init__(self, clock, items=()):
        self.clock, self.items, self.closed, self.waits = clock, list(items), False, []

    def next(self, timeout):
        """Return the next queued event, raise a queued failure, or wait the timeout and return None."""
        self.waits.append(timeout)
        if self.items:
            item = self.items.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        self.clock.sleep(timeout)
        return None

    def close(self):
        """Note the close."""
        self.closed = True


class FakeHerdr:
    """Serves the listings the test queued, the last one again and again; an exception in the queue is raised."""

    def __init__(self, listings, panes=(), streams=()):
        self.listings, self.pane_ids = list(listings), set(panes)
        self.streams, self.listed, self.subscribed = list(streams), 0, 0
        self.pane_error, self.screens = None, {}

    def screen(self, pane):
        """Return the screen the test set for the pane, or None."""
        return self.screens.get(pane)

    def agents(self):
        """Return the next listing, or raise it."""
        self.listed += 1
        item = self.listings.pop(0) if len(self.listings) > 1 else self.listings[0]
        if isinstance(item, Exception):
            raise item
        return item

    def panes(self):
        """Return the pane ids, or fail."""
        if self.pane_error:
            raise self.pane_error
        return set(self.pane_ids)

    def subscribe(self):
        """Return the next stream, or fail the way a refused subscription does; with none left, fail."""
        self.subscribed += 1
        item = self.streams.pop(0) if self.streams else seat_ports.StreamDown("no socket")
        if isinstance(item, Exception):
            raise item
        return item


class FakeLists:
    """The hang watch list of each captain, held in memory; an add or a removal can be made to fail."""

    def __init__(self, entries=None):
        self.entries = {name: list(items) for name, items in (entries or {}).items()}
        self.calls, self.add_error, self.remove_error = [], None, None

    def read(self, captain):
        """Return the captain's entries."""
        return list(self.entries.get(captain, []))

    def add(self, captain, entry):
        """Add an entry, or fail."""
        self.calls.append(("add", captain, entry))
        if self.add_error:
            return self.add_error
        self.entries.setdefault(captain, []).append(entry)
        return None

    def remove(self, captain, entry):
        """Remove an entry, or fail."""
        self.calls.append(("remove", captain, entry))
        if self.remove_error:
            return self.remove_error
        self.entries[captain].remove(entry)
        return None


class SeatCase(EventCase):
    """A watcher over a scratch state folder, fake herdr, a fake list, and a clock the test moves."""

    scope = seat_watch.Scope({WORKSPACE: CAPTAIN}, (CAPTAIN,), 3)
    timing = seat_watch.Timing(lease_seconds=300)
    event_error = None

    def setUp(self):
        super().setUp()
        self.clock = FakeClock(self)
        self.lists = FakeLists()
        self.herdr = FakeHerdr([[]])
        self.events_written, self.lines = [], []

    def emit(self, event, subject, data, detail):
        """Take an event the watcher writes, or fail."""
        if self.event_error:
            raise self.event_error
        self.events_written.append((event, subject, data, detail))

    kinds = staticmethod(seat_watch.no_kind)

    def watcher(self):
        """Return a watcher over the current fakes."""
        ports = seat_watch.Ports(self.herdr, self.lists, self.clock, self.kinds)
        return seat_watch.SeatWatcher(FLEET, self.state, self.scope, ports, self.emit, self.lines.append, self.timing)

    def run_lease(self, **timing):
        """Run one lease and return its counts; `timing` replaces fields of the timing."""
        if timing:
            self.timing = seat_watch.Timing(**{**self.timing.__dict__, **timing})
        return self.watcher().run()

    def stream(self, *items):
        """Queue a stream that serves the items, and return it."""
        stream = FakeStream(self.clock, items)
        self.herdr.streams.append(stream)
        return stream

    def seats(self):
        """Return the stored seat records."""
        return monitor_state.plain(self.stored())["seats"]

    def degraded(self):
        """Return the stored degraded records."""
        return monitor_state.plain(self.stored())["degraded"]

    def changes(self):
        """Return the events of seats, without the start and end of a degraded condition."""
        return [item for item in self.events_written if item[0] not in ("degraded", "recovered")]

    def names(self):
        """Return the names of the events of seats, in order."""
        return [item[0] for item in self.changes()]

    def seed_seat(self, key, **fields):
        """Store a seat record as the watcher would have, then let the daemon's fields be added by the caller."""
        record = {"state": "ready", "tui": "claude", **fields}
        monitor_state.update(self.state, "seat_watch", lambda body: body["seats"].update({key: record}), self.stamp())


class HerdrSkillCase(DaemonCase):
    """A scratch skills folder with a fake herdr skill beside the agent-fleet tools, and its removal afterwards."""

    runner = ""

    def setUp(self):
        super().setUp()
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        for skill in ("agent-fleet", "herdr"):
            (root / "skills" / skill / "scripts").mkdir(parents=True)
            (root / "skills" / skill / "SKILL.md").write_text("---\nname: x\n---\n", encoding="utf-8")
        library = root / "skills" / "herdr" / "scripts" / "herdr_lib"
        library.mkdir()
        for name in ("__init__", "detect", "profiles", "events"):
            (library / f"{name}.py").write_text("", encoding="utf-8")
        (library / "runner.py").write_text(self.runner, encoding="utf-8")
        self.tool = root / "skills" / "agent-fleet" / "scripts" / "seat_watch.py"
        self.herdr_scripts = root / "skills" / "herdr" / "scripts"
        self.addCleanup(self.forget)

    def forget(self):
        """Remove the fake herdr library from the interpreter."""
        for name in [name for name in sys.modules if name == "herdr_lib" or name.startswith("herdr_lib.")]:
            del sys.modules[name]
        sys.path[:] = [item for item in sys.path if item != str(self.herdr_scripts)]
        importlib.invalidate_caches()
