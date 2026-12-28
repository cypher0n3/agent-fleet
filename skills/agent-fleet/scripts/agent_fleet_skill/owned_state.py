"""The monitor state keys the budget and the notifier write, and the one way to update them.

Satisfies R-STATE-039 and R-STATE-040 (each key has one owning module and only it writes it: `readings` by
`meter_reader`, `notional` by `fleet_monitor_policy`, `notes` and `notifications` by `fleet_notify`, `grants` by
`fleet_backends`), R-STATE-026 (every counter a rule needs is stored, and no rule reads the event log), R-FMT-024
(the state module's schema is checked on load and before every write), R-STATE-001 to R-STATE-004 (every write is
under the file's lock).

`StateAccess.update(key, change)` hands `change` the value of one key and writes through the state module as that
key's owner; `update_keys` does the same for several keys of one owner.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from agent_fleet_lib import time_forms

from . import monitor_state

READING_SLOTS = ("latest", "latest_ok", "latest_live", "latest_settled", "last_no_drift", "day_start")


def empty_pool_readings() -> dict:
    """Return the readings of a pool that has none yet."""
    return {**dict.fromkeys(READING_SLOTS), "recent": []}


def empty_pool_notional() -> dict:
    """Return the notional gate's record of a pool that has none yet."""
    return {"seats": {}, "burn_check": None, "burn": {}}


@dataclass(frozen=True)
class StateAccess:
    """One monitor state file and the clock that stamps its `meta.updated`."""

    path: Path
    clock: Callable[[], datetime] = field(default=time_forms.now_datetime)

    def read(self) -> dict:
        """Return the file's body, or an empty one when the file does not exist yet."""
        return monitor_state.load(self.path) if self.path.exists() else {}

    def update(self, key: str, change: Callable[[dict], None]) -> dict:
        """Change one key under the file's lock as its owner and write the file; return the key's new value."""
        return self.update_keys(lambda values: change(values[key]), key)[key]

    def update_keys(self, change: Callable[[dict], None], *keys: str) -> dict:
        """Change several keys of one owner in one write under the file's lock; return their new values.

        The state module starts a missing file and refuses a write of a key the owner does not own.
        """
        owners = {monitor_state.WHOLE[key] for key in keys}
        if len(owners) != 1:
            raise ValueError(f"{keys} do not share one owner")

        def apply(body: dict) -> None:
            change({key: body[key] for key in keys})

        body = monitor_state.update(self.path, owners.pop(), apply, time_forms.format_instant(self.clock()))
        return {key: body[key] for key in keys}
