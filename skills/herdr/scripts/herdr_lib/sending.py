"""The `prompt` command: save the message, wait for the target to be ready, send, steer, and report.

Satisfies R-SEND-001 (a send passes only after every check), R-SEND-009 (a send that failed after typing may have
begun is never sent again), R-SEND-014 and R-SEND-015 (a header-less slash command and a long message through the
inbox), R-SEND-016 (an identical prompt within 60 seconds returns the existing message, `--again` sends a new copy,
a short message is never a repeat, and the fleet monitor's sends are never repeats), R-STATE-014 and R-STATE-016
(a message is saved before it is sent, and the outcome of the attempt is one of the closed list), R-STATE-018 and
R-STATE-019 (the report carries `outcome`, `reason`, `retryable`, `stop`, and `exit_code`, so a caller never reads
wording), R-FLEET-016 (older saved messages go first), R-OUT-001 (one YAML document, with the notes in it).
"""

from __future__ import annotations

import argparse
import math
import re
from collections.abc import Callable
from dataclasses import dataclass

from agent_fleet_lib import identity
from agent_fleet_lib.errors import FleetError, UsageError
from agent_fleet_lib.fileio import read_text
from agent_fleet_lib.records import note

from . import handoff, long_message, message, outcomes, senders, steer, target as target_mod, waiting
from .context import Context
from .outcomes import is_refusal, refuse
from .pending import MIN_REPEAT_LENGTH, MIN_TTL, Store, digest_of, summarize
from .stamps import instant
from .targets import PANE_ID
from .waiting import DEFAULT_INTERVAL, DEFAULT_PROMPT_WAIT, WaitTimeout, Waiter

Report = dict
LINE_ESCAPE = re.compile(r"(?<!\\)\\n")
START_WAIT = 2.0
START_POLL = 0.1


def number(args: argparse.Namespace, name: str, default: float) -> float:
    """Return a numeric switch, or `default` when it is not given; a negative or non-number is a usage error."""
    value = getattr(args, name, None)
    if value is None:
        return default
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        parsed = -1.0
    if parsed < 0 or math.isnan(parsed) or math.isinf(parsed):
        raise UsageError(f"--{name} takes a number of seconds, 0 or more, not {value!r}", subject=name)
    return parsed


def check_herdr_env(ctx: Context, external: bool = False) -> None:
    """Refuse a caller that is not inside a herdr pane, unless it is an external caller."""
    if not external and ctx.environ.get("HERDR_ENV") != "1":
        raise refuse("not_in_herdr", "not running inside herdr (HERDR_ENV is not 1)")


def read_message(ctx: Context, args: argparse.Namespace) -> str:
    """Return the message text from `--text`, `--file`, or standard input (`-`); `\\n` in `--text` is a line break."""
    if args.text is not None:
        text = LINE_ESCAPE.sub("\n", args.text)
        if text != args.text:
            ctx.notes.append(_note("normalized", "text", "\\n", "line break"))
        return text
    if args.file:
        try:
            return read_text(ctx.cwd / args.file).strip()
        except FleetError as error:
            raise refuse("unreadable_file", f"cannot read the message file: {error.message}",
                         subject=str(args.file)) from error
    if args.stdin == "-":
        return ctx.stdin.read().strip()
    raise refuse("invalid_input", "no message text: pass --text, --file, or - to read standard input")


def _note(code: str, switch: str, old: object, new: object) -> dict:
    return note(code, switch=switch, old=old, new=new)


def refusal_block(error: FleetError | None) -> dict | None:
    """Return the `last_refusal` block of a report: the reason and its detail."""
    return None if error is None else {"reason": error.code, "detail": error.message}


def failure_fields(error: FleetError) -> dict:
    """Return the report fields of a failure: its outcome, reason, retryable, stop, exit code, and error record."""
    return {**outcomes.fields_of(error.code), "error": error.record()}


def failure_report(command: str, error: FleetError) -> tuple[Report, int]:
    """Return the report of a failure that came before any target or message existed."""
    return {"command": command, **failure_fields(error)}, error.exit_code


def address_of(ctx: Context, requested: str, found: target_mod.Found) -> str:
    """Return the target's `name@fleet`, else the best name there is."""
    if "@" in requested:
        return requested
    name = found.name or found.pane
    fleet = senders.fleet_name(ctx)
    return f"{name}@{fleet}" if fleet and found.name else name


@dataclass
class Prepared:
    """The text to send, its digest, and the earlier message that already holds this request, if any."""

    text: str
    digest: str
    existing: dict | None = None


def _exempt(args: argparse.Namespace, sender: str | None) -> bool:
    """Whether a repeat is always saved: `--again`, and the fleet monitor's sends."""
    monitor = bool(sender) and identity.is_reserved(sender.partition("@")[0]) and not sender.startswith("operator")
    return bool(args.again) or bool(args.external_caller) and monitor


def prepare(ctx: Context, args: argparse.Namespace, target: target_mod.Target, store: Store,
            sender: senders.Sender | None, validated: str, own: str | None) -> Prepared:
    """Fit the text to its path, place it in the inbox when long, add the header, and find a repeat."""
    origin = message.EXTERNAL_ORIGIN if args.external_caller else own
    unified = message.unify(validated, ctx.notes)
    on_path = unified if target.keeps_line_breaks else message.fold_breaks(unified)
    address = sender.address if sender else (args.from_ or "")
    role = sender.role if sender else None
    exempt = _exempt(args, address)
    if long_message.is_long(on_path):
        if args.no_header:
            message.headerless("REPORT:")
        message.format_message("REPORT:", sender.address if sender else None, role, origin, bool(args.reply))
        digest = digest_of(unified)
        earlier = None if exempt or args.dry_run else store.recent(digest, address, ctx.clock())
        if earlier is not None:
            return Prepared(earlier["text"], digest, earlier)
        recipient = long_message.recipient_of(ctx, args.target, target.found, senders.fleet_name(ctx))
        body = long_message.store(ctx, recipient, address or None, unified, bool(args.dry_run))
        long_digest = digest
    else:
        body, long_digest = message.fit_line_breaks(unified, target.keeps_line_breaks, ctx.notes), None
    text = message.headerless(body) if args.no_header else message.format_message(
        body, sender.address if sender else None, role, origin, bool(args.reply))
    digest = long_digest or digest_of(text)
    existing = None
    if long_digest is None and not exempt and len(body) >= MIN_REPEAT_LENGTH and not args.dry_run:
        existing = store.recent(digest, address, ctx.clock())
    return Prepared(text, digest, existing)


class Delivery:
    """Deliver a pane's saved messages oldest first, ending with this caller's own."""

    def __init__(self, ctx: Context, target: target_mod.Target, store: Store, own_id: str,
                 on_claim: Callable[[str], None] | None = None) -> None:
        self.on_claim = on_claim
        self.ctx = ctx
        self.target = target
        self.store = store
        self.own_id = own_id
        self.delivered_first: list[str] = []
        self.outcome: dict | None = None

    def _saved_target(self, record: dict) -> target_mod.Target:
        """Return the target of an older saved message, built with the options that message was saved with."""
        return target_mod.build(self.ctx, self.store.pane, saved_options(record), external=True)

    def _settled_elsewhere(self) -> dict | None:
        """Return the final state of this caller's message when another sender settled it."""
        record = self.store.get(self.own_id)
        if record is None or record["state"] in ("waiting", "claimed"):
            return None
        if record["state"] == "sent":
            return {"result": "sent", "by_me": False, "steer": None}
        if record["state"] == "dropped":
            return {"result": "dropped"}
        return {"result": "dead", "dead_reason": record.get("dead_reason", record["state"])}

    def attempt(self) -> None:
        """Check the target, then send the oldest waiting message; succeed once this caller's is sent."""
        self.outcome = self._settled_elsewhere()
        if self.outcome is not None:
            return
        self.target.check_ready()
        queue = self.store.waiting()
        if not queue:
            raise refuse("claimed_elsewhere", "another caller is sending this message now")
        # A saved message keeps the options of the call that saved it, so an older one is checked and sent with its own.
        target = self.target if queue[0]["id"] == self.own_id else self._saved_target(queue[0])
        if target is not self.target:
            target.check_ready()
        record = self.store.claim(queue[0]["id"], self.ctx.clock())
        if record is None:
            raise refuse("recheck", "another caller claimed the next message first")
        if self.on_claim:
            self.on_claim(record["id"])
        try:
            self.ctx.runner.send([*target.send_argv(), record["text"]])
        except FleetError as error:
            # herdr may have typed the text before failing, so a resend could deliver it twice (R-SEND-009).
            self.store.kill(record["id"], self.ctx.clock(), "send_failed")
            raise refuse("send_failed_after_typing", f"herdr failed after the text may have been typed: "
                                                     f"{error.message}", message_id=record["id"]) from error
        self.store.mark_sent(record["id"], self.ctx.clock(), tier=target.tier)
        block = steer.after_send(self.ctx, target.pane, target.profile, record["text"],
                                 target.observed.get("agent_status"), target.screen_before)
        if record["id"] != self.own_id:
            self.delivered_first.append(record["id"])
            raise refuse("recheck", "delivered an older saved message first")
        self.outcome = {"result": "sent", "by_me": True, "steer": block}

    def note_refusal(self, error: FleetError, attempts: int) -> None:
        """Record the latest refusal on the saved message."""
        self.store.note_refusal(self.own_id, attempts, {
            "at": instant(self.ctx.clock()), "status": str(self.target.observed.get("agent_status") or "unknown"),
            "reason": error.code, "detail": error.message})


def _record(ctx: Context, args: argparse.Namespace, target: target_mod.Target, store: Store, prepared: Prepared,
            sender: tuple[str, str | None], wait: float) -> dict:
    address, own = sender
    now = ctx.clock()
    return {"id": store.new_id(now), "target": address_of(ctx, args.target, target.found), "pane": target.pane,
            "from": address, "from_pane": own, "text": prepared.text, "digest": prepared.digest,
            "created_at": instant(now), "expires_at": instant(now + max(MIN_TTL, wait)), "claimed_at": None,
            "sent_at": None, "attempts": 0, "last_refusal": None, "reported_at": None, "ended_at": None,
            "tier": target.tier, "tui": target.options.tui, "disable_working": bool(args.disable_working),
            "raw_fallback": bool(args.raw_fallback)}


def saved_options(record: dict) -> target_mod.Options:
    """Return the send options a saved message was saved with."""
    return target_mod.Options(tui=record.get("tui"), disable_working=bool(record.get("disable_working")),
                              raw_fallback=bool(record.get("raw_fallback")))


def options_of(args: argparse.Namespace) -> target_mod.Options:
    """Return the send options a saved message keeps for the background deliverer."""
    return target_mod.Options(tui=args.tui, disable_working=bool(args.disable_working),
                              raw_fallback=bool(args.raw_fallback), expect_tui=args.expect_tui)


def poll(waiter: Waiter, target: target_mod.Target) -> FleetError | None:
    """Check the target until it is ready or the wait runs out; return the last refusal, or None when ready."""
    try:
        waiter.until_ready(target.check_ready)
    except WaitTimeout as timeout:
        return timeout.last
    except FleetError as refused:
        return refused
    return None


def base_report(command: str, target: target_mod.Target, waiter: Waiter) -> Report:
    """Return the fields every attempt's report has."""
    return {"command": command, "target": target.describe(), "waited_seconds": waiter.waited(),
            "attempts": waiter.attempts, "last_refusal": refusal_block(waiter.last),
            "status_at_return": target.observed, **target.tier_fields()}


def dry_run_report(ctx: Context, args: argparse.Namespace, target: target_mod.Target, text: str,
                   store: Store) -> tuple[Report, int]:
    """Check the target and say what would be sent; nothing is sent or saved."""
    waiter = Waiter(ctx, number(args, "wait", 0.0), number(args, "interval", DEFAULT_INTERVAL))
    error = poll(waiter, target)
    report = base_report("prompt", target, waiter)
    profile = target.profile
    report.update(text=text, argv=["herdr", *target.send_argv(), text],
                  steer_method=profile.steer if profile else "none_verified", **_saved_view(store))
    if error is not None:
        report.update(failure_fields(error))
        return report, error.exit_code
    report.update(result="dry_run")
    return report, 0


def _saved_view(store: Store) -> dict:
    """Return the pane's waiting and dead messages, read without changing anything."""
    return {"pending_for_target": [summarize(r) for r in store.waiting()],
            "dead_for_target": [summarize(r) for r in store.in_state(*("dead_unsent", "dead_possibly_delivered"))]}


def run_prompt(ctx: Context, args: argparse.Namespace) -> tuple[Report, int]:
    """Save the message, then deliver this target's saved messages oldest first, retrying until sent."""
    try:
        return _prompt(ctx, args)
    except FleetError as error:
        if not is_refusal(error):
            raise
        return failure_report("prompt", error)


def _prompt(ctx: Context, args: argparse.Namespace) -> tuple[Report, int]:
    external = bool(args.external_caller)
    check_herdr_env(ctx, external)
    senders.check_flags(ctx, args.from_, external)
    validated = message.validate(read_message(ctx, args))
    options = options_of(args)
    try:
        target = target_mod.build(ctx, args.target, options, external)
    except FleetError as error:
        if error.code == "target_missing" and PANE_ID.match(args.target or "") and not args.dry_run:
            _target_gone(ctx, Store(ctx.state_dir, args.target))
        raise
    own = None if external else ctx.own_pane
    sender = None if args.no_header else senders.resolve(ctx, args.from_)
    store = Store(ctx.state_dir, target.pane)
    prepared = prepare(ctx, args, target, store, sender, validated, own)
    if args.dry_run:
        return dry_run_report(ctx, args, target, prepared.text, store)
    wait = number(args, "wait", DEFAULT_PROMPT_WAIT)
    store.sweep(ctx.clock())
    existing = prepared.existing
    if existing is None:
        existing = _record(ctx, args, target, store, prepared,
                           (sender.address if sender else (args.from_ or ""), own), wait)
        store.save(existing)
    else:
        ctx.notes.append(_note("defaulted", "text", None, "the existing message, which already holds this request"))
    if prepared.existing is not None:
        # A reused message keeps the options it was saved with, so a call that asked for `--raw-fallback` cannot send
        # a message saved without it unverified, and a saved `--tui` still applies.
        target = target_mod.build(ctx, store.pane, saved_options(existing), external=True)
    delivery = Delivery(ctx, target, store, existing["id"])
    waiter = Waiter(ctx, wait, number(args, "interval", DEFAULT_INTERVAL), delivery.note_refusal)
    error, timed_out = None, False
    try:
        waiter.until_ready(delivery.attempt)
    except WaitTimeout as timeout:
        error, timed_out = timeout.last, True
    except FleetError as refused:
        error = refused
    if error is not None and not is_refusal(error):
        raise error
    report, code = _prompt_report(ctx, target, waiter, store, delivery, error)
    if timed_out and report["kept"] and args.wait is None and not args.no_handoff:
        code = _hand_off(ctx, report, store)
    return report, code


def _target_gone(ctx: Context, store: Store) -> None:
    """Kill the waiting messages of a pane that herdr no longer lists: they can never go."""
    for record in store.waiting():
        store.kill(record["id"], ctx.clock(), "target_gone")


def _hand_off(ctx: Context, report: Report, store: Store) -> int:
    """Leave a kept message to the pane's background deliverer and report it queued."""
    try:
        state = handoff.start(ctx, store)
        if state == "started":
            state = _started_or_failed(ctx, store)
    except OSError as error:
        report.update(deliverer="start_failed", handoff_error=str(error))
        return report["exit_code"]
    if state == "start_failed":
        report.update(deliverer=state, handoff_error="the deliverer did not take its lock within the start wait")
        return report["exit_code"]
    report.update(outcomes.settled_fields("queued"), deliverer=state, deliverer_log=str(handoff.log_path(store)))
    report.pop("reason", None)
    report.pop("error", None)
    return 0


def _started_or_failed(ctx: Context, store: Store) -> str:
    """Return `started` once the new deliverer holds the pane's lock within the start wait, else `start_failed`."""
    waited = 0.0
    while waited <= START_WAIT:
        if handoff.running(store):
            return "started"
        ctx.sleep(START_POLL)
        waited += START_POLL
    return "start_failed"


def _prompt_report(ctx: Context, target: target_mod.Target, waiter: Waiter, store: Store, delivery: Delivery,
                   error: FleetError | None) -> tuple[Report, int]:
    result = delivery.outcome or {}
    if result.get("result") == "sent":
        target.refresh()
    report = base_report("prompt", target, waiter)
    kept = any(r["id"] == delivery.own_id for r in store.waiting())
    report.update(message_id=delivery.own_id, delivered_first=delivery.delivered_first,
                  steer=result.get("steer"), kept=kept)
    if error is not None:
        if kept and waiting.is_hard(error):
            # Waiting cannot clear it, so the message is not left to go out later on its own.
            store.drop(delivery.own_id, ctx.clock())
            report["kept"] = kept = False
        report.update(failure_fields(error))
        code = error.exit_code
    elif result.get("result") == "sent":
        report.update(outcomes.settled_fields("sent"))
        code = 0
    else:
        dropped = result.get("result") == "dropped"
        words = "was dropped by another caller" if dropped else f"died: {result.get('dead_reason')}"
        dead = FleetError("message_dead", f"the message {words}", subject=delivery.own_id)
        report.update(outcomes.settled_fields("message_dead", "message_dead"), error=dead.record())
        report.update({"dropped": True} if dropped else {"dead_reason": result.get("dead_reason")})
        code = dead.exit_code
    report.update(pending_for_target=len(store.waiting()), dead_reported=store.unreported_dead(ctx.clock()))
    ctx.notes.extend(item for item in store.notes if item not in ctx.notes)
    if store.warnings:
        report["warnings"] = store.warnings
    return report, code
