"""Waiting for a target: retry one check with doubling delays and jitter until it passes or the wait runs out.

Satisfies R-SEND-001 (a send waits for a ready target), R-SEND-009 (an uncertain send is never retried), R-SEND-016
(the delay starts at `--interval`, 2 seconds, doubles to 30 seconds, with jitter; `--wait 0` is one attempt), R-OUT-013
(a refusal is told apart by its reason and outcome, never by its message), R-STATE-016 (a reason that waiting cannot
clear stops the wait at once, and is never queued).
"""

from __future__ import annotations

import random
from collections.abc import Callable, Iterator

from agent_fleet_lib.errors import FleetError

from .context import Context
from .outcomes import REASONS, is_refusal

DEFAULT_PROMPT_WAIT = 10.0
DEFAULT_INTERVAL = 2.0
MAX_DELAY = 30.0
JITTER = 0.2
# Internal: a send just happened, so check again at once instead of backing off.
RECHECK = "recheck"
# Outcomes that waiting cannot clear, apart from the reasons marked `stop`.
HARD_OUTCOMES = frozenset({"target_missing", "herdr_error", "uncertain"})


def delays(first: float, rng: random.Random, max_delay: float = MAX_DELAY, jitter: float = JITTER) -> Iterator[float]:
    """Yield doubling delays from `first`, held at `max_delay`, each scaled by up to plus or minus `jitter`."""
    base = max(first, 0.0)
    while True:
        yield base * rng.uniform(1 - jitter, 1 + jitter)
        base = min(base * 2, max_delay) if base else 0.0


def is_hard(error: FleetError) -> bool:
    """Return whether waiting cannot clear the error: not a send reason, a stop reason, or a hard outcome."""
    if not is_refusal(error):
        return True
    outcome, stop = REASONS[error.code]
    return stop or outcome in HARD_OUTCOMES


class WaitTimeout(Exception):
    """The wait ran out while the target kept refusing; `last` is the latest refusal."""

    def __init__(self, last: FleetError) -> None:
        super().__init__(last.message)
        self.last = last


class Waiter:
    """Retry one check with escalating delays until it passes or the deadline passes."""

    def __init__(self, ctx: Context, wait: float, interval: float,
                 on_refusal: Callable[[FleetError, int], None] | None = None) -> None:
        self.ctx = ctx
        self.start = ctx.clock()
        self.deadline = self.start + max(wait, 0.0)
        self.delays = delays(interval, ctx.rng)
        self.attempts = 0
        self.last: FleetError | None = None
        self.on_refusal = on_refusal

    def waited(self) -> float:
        """Return the seconds since the wait started."""
        return round(self.ctx.clock() - self.start, 1)

    def until_ready(self, attempt: Callable[[], None]) -> None:
        """Run `attempt` until it passes; raise the hard error, or `WaitTimeout` once the wait is over."""
        while True:
            self.attempts += 1
            try:
                attempt()
                return
            except FleetError as error:
                if is_hard(error):
                    raise
                if error.code == RECHECK:
                    continue
                self.last = error
                if self.on_refusal:
                    self.on_refusal(error, self.attempts)
                remaining = self.deadline - self.ctx.clock()
                if remaining <= 0:
                    raise WaitTimeout(error) from error
                self.ctx.sleep(min(next(self.delays), remaining))
