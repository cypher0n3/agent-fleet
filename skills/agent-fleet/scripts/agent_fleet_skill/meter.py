"""The meter reader: run a pool's meter command and turn what it prints into one reading.

Satisfies R-FLEET-059 (one reader, argv without a shell, the command and everything it started killed at
`meter.timeout_seconds`), R-FLEET-105 (`used_percent` up to 1000), R-FLEET-113 (an amount pool prints
`used_amount` or `balance_amount`; the reading's `type` is the key the meter printed), R-FLEET-196 (the optional
`resets_available`, `resets_applicable`, and `resets_expire_at`; a value of the wrong type makes the reading
unreadable), R-FLEET-107 (a failed read is an unreadable reading with a code from the closed list
`command_failed`, `command_timeout`, `invalid_output`), R-FMT-014 (every stored time in the host's local offset).

`read` never raises for a bad meter: it returns an `unreadable` reading and the text for the event's `detail`.
"""

from __future__ import annotations

import contextlib
import math
import os
import signal
import subprocess
from collections.abc import Callable
from datetime import datetime

from agent_fleet_lib import time_forms, yaml_subset
from agent_fleet_lib.errors import FleetError

from . import budget_readings
from .budget_policy import Pool
from .owned_state import StateAccess

TYPES = {"used_percent": 1000, "used_amount": None, "balance_amount": None}
Run = Callable[[list[str], float], tuple[int, str]]


class Timeout(Exception):
    """The meter command did not finish in time."""


def run_command(argv: list[str], timeout: float) -> tuple[int, str]:
    """Run argv without a shell; return its exit status and standard output, and kill its process group on timeout."""
    with subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                          start_new_session=True) as process:
        try:
            out, _ = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired as error:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            raise Timeout(f"the meter command did not finish in {timeout} seconds") from error
        return process.returncode, out


def _number(value: object, name: str, top: float | None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    if not math.isfinite(value) or value < 0 or top is not None and value > top:
        raise ValueError(f"{name} is out of range")
    return value


def _instant(value: object, name: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a time with an offset")
    try:
        return time_forms.parse(value)
    except FleetError as error:
        raise ValueError(f"{name}: {error.message}") from error


def _free(printed: dict) -> dict:
    found: dict = {}
    if "resets_available" in printed:
        count = printed["resets_available"]
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise ValueError("resets_available must be a whole number of at least 0")
        found["free_resets"] = count
    if "resets_applicable" in printed:
        flag = printed["resets_applicable"]
        if isinstance(flag, bool):
            found["applicable"] = flag
        elif isinstance(flag, int) and flag >= 0:
            found["applicable"] = flag > 0
        else:
            raise ValueError("resets_applicable must be a boolean or a whole number of at least 0")
    if "resets_expire_at" in printed:
        found["free_expires"] = time_forms.format_instant(_instant(printed["resets_expire_at"], "resets_expire_at"))
    return found


def parse(text: str) -> dict:
    """Return the readable fields of a meter's output: `type`, `used`, `start`, `resets`, and any free-reset values.

    Raises ValueError, naming the problem, for output that is not a mapping, omits a key, holds two value keys,
    or holds a value out of range or of the wrong type.
    """
    try:
        printed = yaml_subset.loads(text)
    except yaml_subset.YamlError as error:
        raise ValueError(f"the output is not YAML: {error}") from error
    if not isinstance(printed, dict):
        raise ValueError("the output is not a mapping")
    given = [name for name in TYPES if name in printed]
    if len(given) != 1:
        raise ValueError(f"the output must hold exactly one of {', '.join(TYPES)}")
    for name in ("window_start", "resets_at"):
        if name not in printed:
            raise ValueError(f"the output omits {name}")
    start, resets = _instant(printed["window_start"], "window_start"), _instant(printed["resets_at"], "resets_at")
    if resets <= start:
        raise ValueError("resets_at must be later than window_start")
    return {"type": given[0], "used": _number(printed[given[0]], given[0], TYPES[given[0]]),
            "start": time_forms.format_instant(start), "resets": time_forms.format_instant(resets),
            **_free(printed)}


def read(argv: list[str], timeout: float, now: datetime, dry_run: bool = False,
         run: Run = run_command) -> tuple[dict, str | None]:
    """Run the meter command once; return the reading and, for an unreadable one, the text for `detail`.

    `now` is read from the clock by the caller before the call, and is the reading's `read_at`.
    """
    base = {"read_at": time_forms.format_instant(now), "dry_run": dry_run}
    try:
        status, out = run(argv, timeout)
    except Timeout as error:
        return {**base, "result": "unreadable", "error": "command_timeout"}, str(error)
    except OSError as error:
        return {**base, "result": "unreadable", "error": "command_failed"}, f"the meter command did not start: {error}"
    if status:
        return {**base, "result": "unreadable", "error": "command_failed"}, f"the meter command exited {status}"
    try:
        fields = parse(out)
    except ValueError as error:
        return {**base, "result": "unreadable", "error": "invalid_output"}, str(error)
    return {**base, "result": "ok", **fields, "drift": "none", "early_reset": False}, None


def event_data(pool: str, reading: dict, detail: str | None) -> dict:
    """Return the `data` of the `meter` event, the audit copy of a stored reading (R-FLEET-037).

    It holds `pool`, `read_at`, `result`, and for an ok reading `used`, `start`, `resets`, and the free-reset
    values the meter printed; for an unreadable one `error`, with the text as `detail`.
    """
    data = {"pool": pool, "read_at": reading["read_at"], "result": reading["result"]}
    if reading["result"] == "unreadable":
        return {**data, "error": reading["error"], "detail": detail}
    fields = ("used", "start", "resets", "free_resets", "applicable", "free_expires")
    return {**data, **{name: reading[name] for name in fields if name in reading}}


def observe(pool: Pool, state: StateAccess, audit: Callable[[str, dict], None], now: datetime, *,
            run: Run = run_command, dry_run: bool = False, force: bool = False) -> tuple[dict, str | None]:
    """Read the pool's meter once, store the reading in the `readings` map, and write the `meter` event.

    The reading is stored, and the event written, only when `force` is set, the value differs from the stored
    `latest`, or it is the first readable one of the local day. Return the reading as stored, with its window's
    `drift` and `early_reset`, and the text of a failure.
    """
    reading, detail = read(list(pool.meter.command), pool.meter.timeout_seconds, now, dry_run, run)
    found: list = []

    def change(readings: dict) -> None:
        found.extend(budget_readings.store(readings, pool.name, reading, pool.window_hours, force))

    state.update("readings", change)
    if found[1]:
        audit("meter", event_data(pool.name, found[0], detail))
    return found[0], detail
