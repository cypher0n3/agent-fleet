"""The background deliverer: send one pane's saved messages, oldest first, until none wait.

Satisfies R-STATE-014 (the deliverer machine and the saved message machine), R-STATE-021 (a message still refused at
its expiry dies as `expired`, a pane herdr no longer lists kills its messages as `target_gone`, and any other hard
refusal kills it as `failed` with the refusal's reason), R-SEND-009 (a claim a crashed caller left is retired as
`interrupted_during_send` by the sweep before every attempt, and its message is never sent again), R-SEND-010 (the
steer method runs here as in `prompt`), R-OUT-018 (every event is a record of the deliverer log), R-IMPL-003 (a
herdr failure is retried after a pause; nothing else keeps a message waiting).
"""

from __future__ import annotations

import argparse

from agent_fleet_lib.errors import FleetError

from . import handoff, target as target_mod
from .context import Context
from .outcomes import is_refusal
from .pending import Store
from .stamps import seconds_of
from .sending import Delivery, number
from .waiting import DEFAULT_INTERVAL, WaitTimeout, Waiter

DELIVERER = "deliverer"


def _options(record: dict) -> target_mod.Options:
    """Return the send options the caller saved with the message."""
    return target_mod.Options(tui=record.get("tui"), disable_working=bool(record.get("disable_working")),
                              raw_fallback=bool(record.get("raw_fallback")))


def deliver_one(ctx: Context, store: Store, record: dict, interval: float) -> tuple[str, dict]:
    """Deliver the oldest waiting record, retrying until it lands or expires; return the event and its detail."""
    message_id = record["id"]
    try:
        target = target_mod.build(ctx, store.pane, _options(record), external=True)
    except FleetError as error:
        if error.code in ("target_missing", "no_agents_found"):
            for waiting in store.waiting():
                store.kill(waiting["id"], ctx.clock(), "target_gone")
            return "target_gone", {"message_id": message_id, "reason": error.code}
        raise

    def on_claim(claimed: str) -> None:
        handoff.log(ctx, store, "claimed", message_id=claimed)

    delivery = Delivery(ctx, target, store, message_id, on_claim)

    def attempt() -> None:
        # Sweep first, so a claim left by a crashed caller is retired instead of refusing until expiry.
        store.sweep(ctx.clock())
        delivery.attempt()

    waiter = Waiter(ctx, seconds_of(record["expires_at"]) - ctx.clock(), interval, delivery.note_refusal)
    try:
        waiter.until_ready(attempt)
    except WaitTimeout as timeout:
        if store.kill(message_id, ctx.clock(), "expired") is None:
            return "skipped_other_sender", {"message_id": message_id, "reason": timeout.last.code}
        return "expired", {"message_id": message_id, "reason": timeout.last.code}
    outcome = delivery.outcome or {}
    if outcome.get("result") == "dead":
        event = "expired" if outcome.get("dead_reason") == "expired" else "killed"
        return event, {"message_id": message_id, "dead_reason": outcome.get("dead_reason")}
    if not outcome.get("by_me"):
        return "skipped_other_sender", {"message_id": message_id}
    steered = outcome.get("steer") or {}
    return "sent", {"message_id": message_id, "steer": f"{steered.get('method')}:{steered.get('result')}"}


def _failed(ctx: Context, store: Store, record: dict, error: FleetError, interval: float) -> tuple[str, dict]:
    """Handle a hard error: a herdr failure is retried after a pause; any other kills the message as `failed`."""
    detail = {"message_id": record["id"], "reason": error.code, "message": error.message}
    if error.code == "herdr_error":
        ctx.sleep(interval)
        return "error", detail
    if not is_refusal(error):
        raise error
    store.kill(record["id"], ctx.clock(), "failed", refusal_reason=error.code)
    return "killed", detail


def drain(ctx: Context, store: Store, interval: float) -> list[str]:
    """Deliver until nothing waits; return the events logged."""
    events: list[str] = []
    while True:
        store.sweep(ctx.clock())
        waiting = store.waiting()
        if not waiting:
            return events
        try:
            event, detail = deliver_one(ctx, store, waiting[0], interval)
        except FleetError as error:
            event, detail = _failed(ctx, store, waiting[0], error, interval)
        handoff.log(ctx, store, event, **detail)
        events.append(event)


def run_deliver(ctx: Context, args: argparse.Namespace) -> tuple[dict, int]:
    """Run as the pane's only deliverer; exit at once when another holds the lock."""
    store = Store(ctx.state_dir, args.pane)
    lock = handoff.PaneLock(store)
    events: list[str] = []
    interval = number(args, "interval", DEFAULT_INTERVAL)
    # Check again after releasing: a caller that saw the lock held relies on this run to send its message.
    while store.waiting() and lock.acquire():
        try:
            events += drain(ctx, store, interval)
        finally:
            lock.release()
    return {"command": "deliver", "result": "done", "pane": store.pane, "events": events}, 0
