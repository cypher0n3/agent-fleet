"""The narrow ports of the fleet-monitor daemon: what it asks of herdr, the board, the sender, and the clock.

Satisfies R-STATE-018 (the wake cycle's inputs are the captain's seat, input box and compacting state, the reasons
the board gives, and the send outcome) and the testability rule that the loop touches the outside world only
through these small interfaces. Each is defined where it is used, so the loop is tested with fakes and a real
adapter implements the same methods.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from . import hang_watch, seat_restore
from .notifier_health import Found
from .wakes import Composed


class HerdrDown(Exception):
    """Herdr could not be reached on this tick."""


class BoardUnreadable(Exception):
    """The board could not be read on this tick."""


@dataclass(frozen=True)
class Duties:
    """The routine-duties cadence: the seconds between wakes and the bound on delaying one for a working captain."""

    seconds: int = 14400
    delay_bound_seconds: int | None = None


@dataclass(frozen=True)
class Pacing:
    """The wake pacing: the cooldown, the hourly cap, the ticks an unchanged draft is held before a card, and the
    seconds an unread wake file lives and the days a read one is kept."""

    cooldown_seconds: int = 300
    max_prompts_per_hour: int = 6
    stuck_input_ticks: int = 5
    wake_file_ttl_seconds: int = 86400
    wake_file_retention_days: int = 7


@dataclass(frozen=True)
class NoIdle:
    """The no-idle ladder's windows: the outcome window and the hours between missing-captain re-fires."""

    window_minutes: int = 10
    refire_hours: int = 4


@dataclass(frozen=True)
class Policy:
    """The policy values the loop reads: the tick, the pacing limits, the duties cadence, and the captains."""

    tick_seconds: int = 60
    pacing: Pacing = Pacing()
    duties: Duties = Duties()
    max_log_entries: int = 2000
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
    """What a wake says beyond its reasons: the draft text, and how long an unread wake file lives."""

    text: str = ""
    ttl_seconds: int = 86400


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

        `reminder` is text that rides on this wake, and `body` is the rest of what the wake says.
        """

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


class Clock(Protocol):
    """Time and sleeping, so a test runs the loop without waiting."""

    def now(self) -> datetime:
        """Return the current instant."""

    def sleep(self, seconds: float) -> None:
        """Wait."""


@dataclass(frozen=True)
class Upkeep:
    """The ports of the daemon's housekeeping: the wake file tidy and the seat name restore."""

    tidier: Tidier | None = None
    restorer: Restorer | None = None


@dataclass(frozen=True)
class Ports:
    """Everything the daemon reaches outside itself: herdr, the board, the sender, the clock, and the notifier."""

    reader: FleetReader
    board: Board
    sender: Sender
    clock: Clock
    notifier: Callable[[], Found] | None = None
    watcher: Watcher | None = None
    upkeep: Upkeep = Upkeep()
