"""Fakes for the daemon's ports and a case that runs a daemon over a scratch state folder."""


from agent_fleet_lib import yaml_subset

from .event_support import EventCase, load

daemon_loop, daemon_ports, daemon_health = load("daemon_loop"), load("daemon_ports"), load("daemon_health")
wake_log, wakes, daemon_policy = load("wake_log"), load("wakes"), load("daemon_policy")
fleet_monitor_cli, notifier_health = load("fleet_monitor_cli"), load("notifier_health")
hang_watch = load("hang_watch")


class FakeClock:
    """A clock that a test moves; sleeping records the wait and moves it on."""

    def __init__(self, case):
        self.case, self.slept = case, []

    def now(self):
        """Return the case's time."""
        return self.case.now

    def sleep(self, seconds):
        """Record the wait and move on."""
        self.slept.append(seconds)
        self.case.tick(seconds=seconds)


class FakeReader:
    """Reads the fleet from a table the test sets; an exception in the table is raised instead."""

    def __init__(self, seen, on_read=None):
        self.seen, self.on_read = seen, on_read
        self.calls = 0

    def read(self, captains):
        """Return the table, or raise it when it is an exception."""
        self.calls += 1
        if self.on_read:
            self.on_read()
        if isinstance(self.seen, Exception):
            raise self.seen
        return {name: self.seen.get(name) for name in captains}


class FakeBoard:
    """Gives the reasons a test sets for each captain."""

    def __init__(self, reasons=None, error=None):
        self.given, self.error = reasons or {}, error

    def reasons(self, captain, moment, working):
        """Return the captain's reasons, or raise the error."""
        del moment, working
        if self.error:
            raise self.error
        return daemon_ports.Reasons(**self.given.get(captain, {}))


class FakeSender:
    """Sends nothing: it answers each send with the next report the test queued, and records what it was asked."""

    def __init__(self, reports=()):
        self.reports, self.sent, self.swept, self.bodies = list(reports), [], [], []
        self.reminders, self.notes, self.note_error = [], [], None

    def send(self, captain, reasons, moment, retry_id=None, reminder="", body=None):
        """Record the send and return the next report."""
        self.sent.append((captain, reasons, retry_id, moment))
        self.bodies.append(body)
        self.reminders.append(reminder)
        return self.reports.pop(0)

    def notify(self, admiral, text):
        """Record the note and return the queued error, if any."""
        self.notes.append((admiral, text))
        return self.note_error

    def sweep(self, captain):
        """Record the sweep."""
        self.swept.append(captain)


def composed(wake_id="w1", code="work_pending"):
    """Return a composed wake as the sender would."""
    return wakes.Composed(wake_id, "inline", None, "WAKE", [{"code": code, "subject": "t1"}])


def sent(wake_id="w1", code="work_pending"):
    """Return a report of a delivered wake."""
    return daemon_ports.SendReport("sent", composed(wake_id, code))


READY = daemon_ports.Observation("ready")
WORK = {"captain": {"reasons": [{"code": "work_pending", "subject": "t1"}]}}


class FakeWatcher:
    """Gives the hang watch a list, a scan and kinds, and takes the drops."""

    def __init__(self, names, scan, kind=None):
        self.names, self.scanned, self.kind_of = names, scan, kind or hang_watch.Kind()
        self.drop_error, self.dropped, self.asked = None, [], []

    def listed(self, captain):
        """Return the listed names."""
        del captain
        return list(self.names)

    def scan(self, captain, listed, panes):
        """Return the scan, or fail the way herdr does."""
        self.asked.append((captain, listed, panes))
        if isinstance(self.scanned, Exception):
            raise self.scanned
        return self.scanned

    def kind(self, tui):
        """Return the kind."""
        del tui
        return self.kind_of

    def drop(self, captain, name):
        """Take a name off the list, or fail."""
        self.dropped.append((captain, name))
        return self.drop_error


class FakeCapacity:
    """The fleet's capacity: full or not, counting the questions."""

    def __init__(self, full, level=None, lines=None):
        self.full_now, self.asked, self.lines, self.at = full, 0, lines, level

    def level(self, captain):
        """Return the fleet's level: `full` when full, else the one the test set, else `below`."""
        del captain
        self.asked += 1
        return "full" if self.full_now else self.at or "below"

    def section(self):
        """Return the lines of the `Backends:` section the test set."""
        return self.lines


class FakeEvidence:
    """Gives the no-idle check a fleet level, a digest, and a visible outcome."""

    def __init__(self):
        self.fleet_level, self.board_digest, self.seen = "below", "d1", None

    def level(self, captain):
        """Return the fleet's level."""
        del captain
        return self.fleet_level

    def digest(self, captain):
        """Return the board's digest."""
        del captain
        return self.board_digest

    def outcome(self, captain, check):
        """Return the visible outcome."""
        del captain, check
        return self.seen


class FakeCards:
    """Records the cards the daemon opens and closes, and fails on demand."""

    def __init__(self):
        self.opened, self.closed, self.open_error, self.close_error = [], [], None, None
        self.options, self.notes = [], []

    def open(self, captain, key, question, options=()):
        """Record the card, or fail."""
        self.opened.append((captain, key, question))
        self.options.append(options)
        return self.open_error

    def close(self, captain, key, reason):
        """Record the close, or fail."""
        self.closed.append((captain, key, reason))
        return self.close_error

    def pushes(self):
        """Return and forget the notes the test queued."""
        made, self.notes = self.notes, []
        return made


class FakeAlerts:
    """Records the alert files the daemon writes and closes, and fails on demand."""

    def __init__(self):
        self.opened, self.closed, self.open_error, self.close_error = [], [], None, None
        self.made = []

    def open(self, holder, key, text, kind):
        """Record the alert, or fail."""
        self.opened.append((holder.name, key, text, kind))
        self.made.append((key, "sent", None))
        return self.open_error

    def close(self, holder, key, moment):
        """Record the close, or fail."""
        self.closed.append((holder.name, key, moment))
        return self.close_error

    def pushes(self):
        """Return and forget the pushes made."""
        made, self.made = self.made, []
        return made


class DaemonCase(EventCase):
    """A daemon over the scratch state folder with fake ports and a policy for one captain."""

    stop = False
    found = None
    tidier = None
    restorer = None
    pool = None
    watcher = None
    escalation = None
    capacity = None
    duties_due = False

    @property
    def folder(self):
        """The daemon's state folder."""
        return self.state.parent

    def setUp(self):
        super().setUp()
        self.policy = daemon_ports.Policy(tick_seconds=60, pacing=daemon_ports.Pacing(300, 2),
                                          duties=daemon_ports.Duties(100000), captains=("captain",))
        self.events_written = []
        self.clock = FakeClock(self)
        self.reader = FakeReader({"captain": READY})
        self.board = FakeBoard(WORK)
        self.sender = FakeSender()

    def emit(self, event, subject, data, detail):
        """Take an event the daemon writes."""
        self.events_written.append((event, subject, data, detail))

    def daemon(self):
        """Return a daemon over the current fakes."""
        upkeep = daemon_ports.Upkeep(self.found, self.tidier, self.restorer, self.pool, self.capacity)
        ports = daemon_ports.Ports(self.reader, self.board, self.sender, self.clock, self.watcher, self.escalation,
                                   upkeep)
        return daemon_loop.Daemon(self.folder, lambda: self.policy, ports, self.emit, lambda: self.stop)

    def entries(self):
        """Return the wake log's entries."""
        path = wake_log.log_file(self.folder)
        return yaml_subset.loads(path.read_text(encoding="utf-8"))["entries"] if path.exists() else []

    def captain(self):
        """Return the captain's stored record."""
        return self.stored()["captains"]["captain"]

    def started(self):
        """Return a started daemon whose captain has had its routine duties, unless the test wants them due."""
        daemon = self.daemon()
        daemon.start()
        if not self.duties_due:
            self.seed(lambda body: body["captains"].update({"captain": {"state": "skipped", "routine_duties": {
                "state": "idle", "last_wake_at": self.stamp()}}}))
        return daemon

    def run_tick(self, *reports):
        """Queue the reports, run one tick on a started daemon, and return the daemon."""
        self.sender.reports.extend(reports)
        daemon = self.started()
        daemon.tick()
        return daemon
