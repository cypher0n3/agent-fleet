"""The commands other than `prompt`: `check`, `run`, `pending list`, and `pending drop`.

Satisfies R-SEND-001 (`check` runs every check and sends nothing), R-FLEET-016 (`run` sends a command line to a
shell pane and refuses a pane an agent owns), R-SEND-016 (`pending list` and `pending drop` take `--target`, `--from`
and `--all`; a drop claims each message under its lock, so one that another caller is sending is skipped; the
commands never check that the caller is inside herdr), R-STATE-014 (a dropped message is never sent), R-OUT-004 (a
long list is capped, with what was left out in `truncated`), R-OUT-005 (the summary is a field).
"""

from __future__ import annotations

import argparse

from agent_fleet_lib import records
from agent_fleet_lib.errors import FleetError, remedy

from . import detect, message, target as target_mod
from .context import Context
from .outcomes import is_refusal, refuse
from .pending import Store, all_stores, summarize
from .runner import list_agents
from .sending import (Report, base_report, check_herdr_env, failure_fields, failure_report, number, options_of, poll,
                      read_message)
from .targets import PANE_ID, resolve
from .waiting import DEFAULT_INTERVAL, Waiter

LIST_LIMIT = 50


def _guard(command: str, run) -> tuple[Report, int]:
    """Run a command body; a send refusal becomes the report of a failure, any other error is raised."""
    try:
        return run()
    except FleetError as error:
        if not is_refusal(error):
            raise
        return failure_report(command, error)


def run_check(ctx: Context, args: argparse.Namespace) -> tuple[Report, int]:
    """Run every check, retrying until ready or the wait runs out; never send or change a saved message."""
    return _guard("check", lambda: _check(ctx, args))


def _check(ctx: Context, args: argparse.Namespace) -> tuple[Report, int]:
    check_herdr_env(ctx)
    target = target_mod.build(ctx, args.target, options_of(args))
    waiter = Waiter(ctx, number(args, "wait", 0.0), number(args, "interval", DEFAULT_INTERVAL))
    error = poll(waiter, target)
    report = base_report("check", target, waiter)
    store = Store(ctx.state_dir, target.pane)
    report.update(pending_for_target=[summarize(r) for r in store.waiting()],
                  dead_for_target=[summarize(r) for r in store.in_state("dead_unsent", "dead_possibly_delivered")])
    if error is not None:
        if not is_refusal(error):
            raise error
        report.update(failure_fields(error))
        return report, error.exit_code
    report.update(result="ready")
    return report, 0


def run_run(ctx: Context, args: argparse.Namespace) -> tuple[Report, int]:
    """Send a command line to a shell pane through `herdr pane run`."""
    return _guard("run", lambda: _run(ctx, args))


def _run(ctx: Context, args: argparse.Namespace) -> tuple[Report, int]:
    check_herdr_env(ctx)
    text = message.fit_line_breaks(message.unify(message.validate(read_message(ctx, args)), ctx.notes), False,
                                   ctx.notes)
    for agent in list_agents(ctx.runner):
        if agent.get("pane_id") == args.pane:
            raise refuse("agent_owned_run_target", f"pane {args.pane} is owned by an agent; use prompt, not run",
                         subject=args.pane)
    screen = detect.screen_lines(ctx.runner.read_text(["pane", "read", args.pane, "--source", "visible"]), False)
    if detect.shell_typed(screen):
        raise refuse("typed_text", f"pane {args.pane} shows text typed at its prompt; sending would join it to the "
                                   "command", subject=args.pane)
    argv = ["pane", "run", args.pane, text]
    report: Report = {"command": "run", "pane": args.pane}
    if args.dry_run:
        report.update(result="dry_run", text=text, argv=["herdr", *argv])
        return report, 0
    ctx.runner.send(argv)
    report.update(result="sent")
    return report, 0


def _stores(ctx: Context, target: str | None) -> tuple[list[Store], list[dict]]:
    """Return the stores a command acts on, every pane's or the one `target` names, and the warnings of finding them."""
    if not target:
        return all_stores(ctx.state_dir)
    if PANE_ID.match(target):
        return [Store(ctx.state_dir, target)], []
    return [Store(ctx.state_dir, resolve(ctx, target, None).pane)], []


def sent_by(record: dict, sender: str | None) -> bool:
    """Return whether the record was saved by `sender`; a bare name is read in the fleet of the record's target."""
    if sender is None:
        return True
    fleet = record["target"].partition("@")[2]
    wanted = sender if "@" in sender or not fleet else f"{sender}@{fleet}"
    saved = record["from"]
    if "@" in wanted:
        return saved.casefold() == wanted.casefold()
    return saved.partition("@")[0].casefold() == wanted.casefold()


def run_pending_list(ctx: Context, args: argparse.Namespace) -> tuple[Report, int]:
    """List the saved messages of a target or of every pane, expiring old ones."""
    return _guard("pending list", lambda: _list(ctx, args))


def _list(ctx: Context, args: argparse.Namespace) -> tuple[Report, int]:
    stores, warnings = _stores(ctx, args.target)
    panes, totals = [], {"waiting": 0, "dead": 0, "sent": 0}
    for store in stores:
        store.sweep(ctx.clock())
        mine = [record for record in store.records() if sent_by(record, args.from_)]
        groups = {"waiting": [r for r in mine if r["state"] in ("waiting", "claimed")],
                  "dead": [r for r in mine if r["state"] in ("dead_unsent", "dead_possibly_delivered")],
                  "sent": [r for r in mine if r["state"] == "sent"]}
        pane: dict = {"pane": store.pane}
        for key, items in groups.items():
            views = [summarize(item) for item in items]
            totals[key] += len(views)
            shown = {"items": views} if args.all else records.capped(views, LIST_LIMIT, ["pending", "list", "--all"])
            pane[key] = shown["items"]
            if "truncated" in shown:
                pane[f"{key}_truncated"] = shown["truncated"]
        panes.append(pane)
        warnings.extend(store.warnings)
        ctx.notes.extend(item for item in store.notes if item not in ctx.notes)
    report: Report = {"command": "pending list", "result": "listed", "panes": panes,
                      "summary": f"{totals['waiting']} waiting, {totals['dead']} dead, {totals['sent']} sent"}
    if warnings:
        report["warnings"] = warnings
    return report, 0


def run_pending_drop(ctx: Context, args: argparse.Namespace) -> tuple[Report, int]:
    """Drop saved messages by id, or every waiting message of one target with `--all` or `--from`."""
    return _guard("pending drop", lambda: _drop(ctx, args))


def _drop(ctx: Context, args: argparse.Namespace) -> tuple[Report, int]:
    bulk = bool(args.all) or args.from_ is not None
    ids = list(args.ids or [])
    if bulk and not args.target:
        raise refuse("invalid_input", "--all or --from needs --target")
    if not bulk and not ids:
        raise refuse("invalid_input", "name message ids to drop, or pass --target with --all or --from")
    dropped, missing = [], list(ids)
    for store in _stores(ctx, args.target)[0]:
        for record in store.waiting():
            selected = record["id"] in missing or bulk and sent_by(record, args.from_)
            # `drop` changes only a waiting message under its lock, so one another caller is sending is skipped.
            if selected and store.drop(record["id"], ctx.clock()) is not None:
                dropped.append(record["id"])
                if record["id"] in missing:
                    missing.remove(record["id"])
    report: Report = {"command": "pending drop", "result": "dropped", "dropped": dropped, "not_found": missing}
    if missing:
        error = FleetError("message_unknown", f"{len(missing)} ids were not waiting", subject=missing,
                           remedies=[remedy("list the saved messages", ["pending", "list"])])
        report.update(outcome="refused_retryable", retryable=error.retryable, exit_code=error.exit_code,
                      error=error.record())
        return report, error.exit_code
    return report, 0
