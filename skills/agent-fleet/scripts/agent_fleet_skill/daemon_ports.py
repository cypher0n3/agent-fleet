"""The narrow ports of the fleet-monitor daemon: what it asks of herdr, the board, the sender, and the clock.

Satisfies R-STATE-018 (the wake cycle's inputs are the captain's seat, input box and compacting state, the reasons
the board gives, and the send outcome) and the testability rule that the loop touches the outside world only
through these small interfaces. Each is defined where it is used, so the loop is tested with fakes and a real
adapter implements the same methods.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from . import hang_watch, seat_restore
from .duty_schedule import Duty
from .notifier_health import Found
from .wakes import Composed


class HerdrDown(Exception):
    """Herdr could not be reached on this tick."""


class BoardUnreadable(Exception):
    """The board could not be read on this tick."""


@dataclass(frozen=True)
class Holder:
    """The agent that holds a duty role: its name, the operator inbox its alerts go to, and its `urgent_push` argv."""

    name: str
    operator_inbox: str | None = None
    urgent_push: tuple[str, ...] = ()


@dataclass(frozen=True)
class Duties:
    """The routine-duties cadence (the seconds between a captain's wakes and the bound on delaying one for a working
    captain) and the duty wake instance's schedule, quiet hours, and role holders (`quartermaster`, `admiral`)."""

    seconds: int = 14400
    delay_bound_seconds: int | None = None
    schedule: tuple[Duty, ...] = ()
    quiet_hours: tuple[str, str] | None = None
    holders: Mapping[str, Holder] = field(default_factory=dict)


@dataclass(frozen=True)
class Pacing:
    """The wake pacing: the cooldown, the hourly cap, the ticks an unchanged draft is held before a card, and the
    seconds an unread wake file lives and the days a read one is kept, and the policy's `prompt.*` wake texts, by
    key, where a key not set uses the built-in text."""

    cooldown_seconds: int = 300
    max_prompts_per_hour: int = 6
    stuck_input_ticks: int = 5
    wake_file_ttl_seconds: int = 86400
    wake_file_retention_days: int = 7
    prompts: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class NoIdle:
    """The no-idle ladder's windows: the outcome window, the hours between missing-captain re-fires, and the admiral of
    each captain that has one (`admiral` and `admiral_inbox` both set)."""

    window_minutes: int = 10
    refire_hours: int = 4
    admirals: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Keeping:
    """What the daemon keeps: the entries of the wake log, and the unstarted pool units of the board."""

    max_log_entries: int = 2000
    evergreen_min_units: int = 3


class Roster(tuple):
    """The captains' names, each with its `work_area` when the policy gives one."""

    areas: Mapping[str, str]

    def __new__(cls, names: Iterable[str], areas: Mapping[str, str]) -> Roster:
        roster = super().__new__(cls, names)
        roster.areas = dict(areas)
        return roster


@dataclass(frozen=True)
class Policy:
    """The policy values the loop reads: the tick, the pacing limits, the duties cadence, and the captains."""

    tick_seconds: int = 60
    pacing: Pacing = Pacing()
    duties: Duties = Duties()
    keep: Keeping = Keeping()
    captains: tuple[str, ...] = ()
    hang: hang_watch.Settings = hang_watch.Settings()
    no_idle: NoIdle = NoIdle()


@dataclass(frozen=True)
class Observation:
    """What herdr shows of one captain: the seat state, the input box (`empty`, `draft`, `unverified`), and more."""

    state: str
    input: str = "empty"
    input_cause: str | None = None
    compacting: bool = False
    draft_hash: str = ""


@dataclass(frozen=True)
class Reasons:
    """The wake reasons the board gives a captain this tick, each a record of `code` and `subject`.

    `stale` is True when the board did not parse and the reasons come from its last good copy.
    """

    reasons: list[dict] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)
    stale: bool = False


@dataclass(frozen=True)
class Body:
    """What a wake says beyond its reasons: the draft text, the policy's header line, and how long a file lives."""

    text: str = ""
    ttl_seconds: int = 86400
    header: str = ""


@dataclass(frozen=True)
class SendReport:
    """What the sender reports: the outcome of the send and its fields, and the composed wake that was sent.

    A wake file the sender deleted, because nothing was delivered, is no longer in `composed.file`.
    """

    outcome: str
    composed: Composed | None = None
    reason: str | None = None
    retryable: bool = False
    stop: bool = False
    kept: bool = False
    exit_code: int = 0


class FleetReader(Protocol):
    """Reads the fleet from herdr; raises `HerdrDown` when herdr is unreachable."""

    def read(self, captains: tuple[str, ...]) -> dict[str, Observation | None]:
        """Return each captain's observation, or None for a captain with no seat."""


class Board(Protocol):
    """Gives the wake reasons for a captain; raises `BoardUnreadable` when the board cannot be read."""

    def reasons(self, captain: str, moment: datetime, working: bool) -> Reasons:
        """Return the reasons and warnings for the captain."""


class Sender(Protocol):
    """Sends one wake to a captain and drops saved messages."""

    def send(self, captain: str, reasons: list[dict], moment: datetime, retry_id: str | None = None,
             reminder: str = "", body: Body = Body()) -> SendReport:
        """Compose the wake for these reasons and send it, under `retry_id` when an uncertain send is retried.

        A non-empty `reminder` is added to the wake's text, and `body` is the rest of what the wake says.
        """

    def notify(self, admiral: str, text: str) -> str | None:
        """Send an admiral a note; return None when it was sent, else the error text."""

    def sweep(self, captain: str) -> None:
        """Drop the messages this daemon left saved for the captain."""


class Watcher(Protocol):
    """The hang watch's view of herdr and of the watch list."""

    def listed(self, captain: str) -> list[str]:
        """Return the names on the captain's hang watch list."""

    def scan(self, captain: str, listed: list[str], panes: list[str]) -> hang_watch.Scan:
        """Return what herdr shows of the captain's watched seats; raise `HerdrDown` when it cannot be read."""

    def kind(self, tui: str | None) -> hang_watch.Kind:
        """Return the stall settings of a TUI kind."""

    def drop(self, captain: str, name: str) -> str | None:
        """Remove a name from the watch list; return None when done, else the error text."""


class Tidier(Protocol):
    """Tidies a captain's inbox of the wake files this daemon wrote."""

    def tidy(self, captain: str, moment: datetime, wakes: dict, delivered_at: str | None,
             retention_days: int) -> list[tuple[str, str]]:
        """Move the expired and superseded unread wake files to `read/` and delete the read ones past retention.

        A file a record of `wakes` protects stays. Return `(wake id, reason)` for each file moved.
        """


class Restorer(Protocol):
    """Gives a seat back the herdr name it lost."""

    def restore(self, captain: str, listed: list[str], anchors: dict) -> seat_restore.Restoration:
        """Anchor the captain's seats in `anchors`, rename the unnamed seat of each lost name, and say what was done.

        Raise `HerdrDown` when herdr cannot be read.
        """


class Evidence(Protocol):
    """What the no-idle check reads live: the fleet's level, the board's digest, and the visible outcomes."""

    def level(self, captain: str) -> str:
        """Return `below` (under the minimum working), `minimum` (reached it), or `full`."""

    def digest(self, captain: str) -> str:
        """Return the digest of the board's task ids, statuses, and assignees."""

    def outcome(self, captain: str, check: dict) -> str | None:
        """Return the visible outcome since the check's wake (`board`, `notional`, `blocked_card`, `motion`), if any."""


class Cards(Protocol):
    """The operator decision log: open a card by key, close it by key. Each returns None, or the error text."""

    def open(self, captain: str, key: str, question: str, options: tuple[str, str] | tuple = ()) -> str | None:
        """Open the card with its two options (the default pair when none), or find it open already."""

    def close(self, captain: str, key: str, reason: str) -> str | None:
        """Close the open card with this key."""

    def pushes(self) -> list[tuple[str, str, str | None, str | None]]:
        """Return and forget the desktop notes shown for new cards, each as `(key, result, cause, detail)`."""


class Alerts(Protocol):
    """The operator alert files of the duty ladder: write one by key, close it by key, and report the pushes made."""

    def open(self, holder: Holder, key: str, text: str, kind: str) -> str | None:
        """Write the alert of `key` (class `kind`) to the holder's operator inbox and run its `urgent_push`.

        Return None when the file exists afterwards, else the error text. An alert already open under the key is
        left as it is.
        """

    def close(self, holder: Holder, key: str, moment: datetime) -> str | None:
        """Close the open alert of `key`; return None, or the error text. A key with no open alert is a no-op."""

    def pushes(self) -> list[tuple[str, str, str | None]]:
        """Return and forget the pushes made since the last call, each as `(key, sent|failed|skipped, cause)`."""


@dataclass(frozen=True)
class Escalation:
    """What the no-idle ladder reaches outside the daemon for: its evidence, the operator's cards, and alert files."""

    evidence: Evidence
    cards: Cards
    alerts: Alerts | None = None


class Pool(Protocol):
    """Counts the evergreen pool units of the board; raises `BoardUnreadable` when the board cannot be read."""

    def unstarted(self) -> int:
        """Return the number of open pool tasks that have no assignee."""


class Clock(Protocol):
    """Time and sleeping, so a test runs the loop without waiting."""

    def now(self) -> datetime:
        """Return the current instant."""

    def sleep(self, seconds: float) -> None:
        """Wait."""


class Capacity(Protocol):
    """The fleet's capacity, as the daemon holds `work_pending` and builds the wake's `Backends:` section."""

    def level(self, captain: str) -> str:
        """Return `full`, `minimum` (the floor of working agents is reached), or `below`; `below` when unreadable."""

    def section(self) -> list[str] | None:
        """Return the lines of the `Backends:` section; None when the registry or herdr cannot be read."""


@dataclass(frozen=True)
class Upkeep:
    """The daemon's housekeeping ports: the notifier's findings, the wake file tidy, the seat name restore, the
    evergreen pool count, and the fleet's capacity."""

    notifier: Callable[[], Found] | None = None
    tidier: Tidier | None = None
    restorer: Restorer | None = None
    pool: Pool | None = None
    capacity: Capacity | None = None
    renew: Callable[[], Ports | None] = lambda: None
    detector: Callable[[], Mapping[str, str]] | None = None


@dataclass(frozen=True)
class Ports:
    """Everything the daemon reaches outside itself: herdr, the board, the sender, the clock, and the housekeeping."""

    reader: FleetReader
    board: Board
    sender: Sender
    clock: Clock
    watcher: Watcher | None = None
    escalation: Escalation | None = None
    upkeep: Upkeep = Upkeep()
