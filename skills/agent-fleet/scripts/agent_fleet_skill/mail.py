"""The mail commands: send, list, read, drain, and delete messages in an agent's inbox.

Satisfies R-MAIL-001 (one library for the five operations), R-MAIL-002 (names match case-blind; the sender is
`name@fleet`), R-MAIL-005 (a message records sender, recipient, time, and an optional subject), R-MAIL-006 (read and
delete move to `read/`; only `force` removes), R-MAIL-007 (`deliver` is the one send path, and the one `herdr_send.py`
runs for a long message), R-MAIL-008 (a wake file or alert is listed with its `message_kind`), R-MAIL-010 (drain
prints unread items oldest first, up to a limit, and moves each to `read/` only after the output was printed),
R-STATE-031 (the move of a message follows `INBOX_MESSAGE`, and a wake file follows `WAKE_FILE`).

A command that moves files returns its document and the moves as a callback: the caller prints the document first
and runs the callback after, so a failure to print leaves every message unread.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from agent_fleet_lib import caller, identity, time_forms
from agent_fleet_lib.errors import FleetError, UsageError, remedy
from agent_fleet_lib.fleet_config import FleetConfig
from agent_fleet_lib.input_repair import MAX_CANDIDATES, fold
from agent_fleet_lib.machine_tables import INBOX_MESSAGE
from agent_fleet_lib.records import note

from . import event_writer, inbox

LIST_CAP = 20
DEFAULT_DRAIN_LIMIT = 10
DAEMON_NAME = "fleet-monitor"
After = Callable[[], None]


@dataclass
class Context:
    """What one command run knows: the fleet configuration, the environment, the clock, and its notes.

    `pane_name` names a herdr pane by its id; it is the one outside lookup, and it is None when herdr cannot be asked.
    """

    config: FleetConfig
    environ: Mapping[str, str]
    cwd: Path
    clock: Callable[[], datetime] = time_forms.now_datetime
    dry_run: bool = False
    pane_name: Callable[[str], str | None] | None = None
    notes: list[dict] = field(default_factory=list)

    def in_pane(self) -> bool:
        """Whether the caller runs inside a herdr pane."""
        return bool(self.environ.get("HERDR_PANE_ID")) or self.environ.get("HERDR_ENV") == "1"


def _own_agent(ctx: Context) -> str:
    """Return the agents map key of the agent whose folder holds the working directory, with a `defaulted` note."""
    key = caller.agent_name(ctx.config, ctx.cwd)
    ctx.notes.append(note("defaulted", switch="agent", new=key))
    return key


def _sender_name(ctx: Context, given: str | None) -> str:
    """Return the sender's name: `--from`, else the agent folder of the working directory, else the pane's name."""
    if given:
        return given
    try:
        found = caller.agent_name(ctx.config, ctx.cwd)
    except FleetError:
        found = None
    pane = ctx.environ.get("HERDR_PANE_ID", "")
    if found is None and pane and ctx.pane_name is not None:
        named = ctx.pane_name(pane)
        found = ctx.config.entry_key(named) if named else None
    if found is None:
        raise UsageError("the sender is not known: name it with --from NAME or --from NAME@FLEET", subject="from")
    ctx.notes.append(note("defaulted", switch="from", new=found))
    return found


def _sender(ctx: Context, given: str | None) -> str:
    """Return the sender as `name@fleet`; the fleet is `--from`'s, else the configuration's."""
    name, _, fleet = _sender_name(ctx, given).partition("@")
    fleet = fleet or ctx.config.fleet or ""
    if not fleet:
        raise UsageError("the fleet is not known: name the sender as --from NAME@FLEET", subject="from")
    return f"{name}@{fleet}"


def _sender_key(ctx: Context, name: str, daemon: bool) -> str:
    """Return the sender's agents map key; a reserved name is refused, but for the daemon outside herdr.

    A stored address holds the name in lowercase, the one form the address pattern allows (see `identity`).
    """
    if daemon and fold(name) == fold(DAEMON_NAME) and not ctx.in_pane():
        return DAEMON_NAME
    if identity.is_reserved(name):
        raise FleetError("reserved_name", f"{name!r} is reserved: no agent may send as it", subject=name)
    return inbox.agent_key(ctx.config, name, ctx.notes)


def _address(text: str) -> tuple[str, str]:
    """Split `name@fleet`; the name is matched to the agents map in any case later, so only the fleet is checked."""
    name, separator, fleet = text.partition("@")
    if not separator:
        raise FleetError("identity_invalid", f"{text!r} is not a name@fleet address", subject=text)
    return name, identity.check_name(fleet, "fleet")


def _send(ctx: Context, recipient: str, sender: str, text: str, subject: str | None, daemon: bool,
          system: bool = False) -> Path:
    if not text.strip():
        raise UsageError("a message needs text", subject="text")
    to_name, to_fleet = _address(recipient)
    from_name, from_fleet = _address(sender)
    key = inbox.agent_key(ctx.config, to_name, ctx.notes)
    if ctx.config.fleet and to_fleet != ctx.config.fleet:
        raise FleetError("agent_not_found", f"{recipient} belongs to the fleet {to_fleet}, not {ctx.config.fleet}",
                         subject=recipient)
    sender_name = (identity.check_agent_name(from_name) if system else _sender_key(ctx, from_name, daemon)).lower()
    paths = inbox.ensure(ctx.config, key, ctx.dry_run, ctx.notes)
    moment = ctx.clock()
    front = {"message_kind": "message", "id": "", "from": f"{sender_name}@{from_fleet}",
             "to": f"{key.lower()}@{to_fleet}",
             "sent": time_forms.format_instant(moment), **({"subject": subject} if subject else {})}
    if ctx.dry_run:
        return inbox.would_write(paths, moment, sender_name, subject)
    with inbox.lock(paths):
        return inbox.write_new(paths, moment, sender_name, subject, front, text)


def deliver(config: FleetConfig, recipient: str, sender: str, text: str, subject: str | None = None,
            dry_run: bool = False, *, clock: Callable[[], datetime] = time_forms.now_datetime) -> Path:
    """Write `text` as one message from `sender` to `recipient`, both `name@fleet`, and return its path.

    This is the call `herdr_send.py` makes for a long message (R-MAIL-007). A dry run writes nothing, creates
    nothing, and returns the path the message would get. A recipient it cannot place or a refused name is an error
    before anything is written.
    """
    ctx = Context(config, {}, config.work_root, clock, dry_run)
    return _send(ctx, recipient, sender, text, subject, False)


def deliver_from_tool(config: FleetConfig, recipient: str, sender: str, text: str, subject: str,
                      clock: Callable[[], datetime] = time_forms.now_datetime) -> Path:
    """Write `text` from a tool's own name, such as `skills-sync`, which is no agents map key; return its path.

    A reserved sender name is still refused, as it is for `deliver`.
    """
    return _send(Context(config, {}, config.work_root, clock), recipient, sender, text, subject, False, True)


def send(ctx: Context, agent: str, text: str, subject: str | None, given_from: str | None,
         daemon: bool = False) -> dict:
    """Send one message and return the `result` document."""
    if "@" not in agent and not ctx.config.fleet:
        raise UsageError("the fleet is not known: name the recipient as NAME@FLEET or set --fleet", subject=agent)
    recipient = agent if "@" in agent else f"{agent}@{ctx.config.fleet}"
    path = _send(ctx, recipient, _sender(ctx, given_from), text, subject, daemon)
    outcome = "unchanged" if ctx.dry_run else "created"
    return {"result": {"outcome": outcome, "kind": "message", "id": path.stem, "path": str(path)}}


def _mailbox(ctx: Context, agent: str | None) -> tuple[str, inbox.Paths]:
    """Return the agent's key and inbox, the paths created first (or only noted on a dry run)."""
    key = inbox.agent_key(ctx.config, agent, ctx.notes) if agent else _own_agent(ctx)
    return key, inbox.ensure(ctx.config, key, ctx.dry_run, ctx.notes)


def list_items(ctx: Context, agent: str | None, show_all: bool) -> dict:
    """Return the `list` document: the unread items oldest first, with `read/` too under `show_all` (R-MAIL-008)."""
    key, paths = _mailbox(ctx, agent)
    found = inbox.items(paths, show_all)
    unread = sum(item.unread for item in found)
    counts = {"unread": unread, **({"read": len(found) - unread} if show_all else {})}
    document: dict = {}
    shown = found if show_all else found[:LIST_CAP]
    document["items"] = [item.fields() for item in shown]
    if len(shown) < len(found):
        document["left_out"] = len(found) - len(shown)
        document["source"] = str(paths.inbox)
        document["remedies"] = [remedy("list every item", ["agent_mail.py", "list", key, "--all"])]
    document["summary"] = {"text": ", ".join(f"{count} {name}" for name, count in counts.items()), "counts": counts}
    return document


def _match(paths: inbox.Paths, given: str, ctx: Context) -> inbox.Item:
    """Return the item `given` names: the whole id, else the one id it begins, in any case; unread wins a tie."""
    wanted = given.lower()
    if wanted.endswith(".md"):
        ctx.notes.append(note("normalized", switch="id", old=given, new=given[:-3], step="separator_fold"))
        wanted = wanted[:-3]
    pool: dict[str, inbox.Item] = {}
    for item in inbox.items(paths, True):
        if item.id.lower() not in pool or item.unread:
            pool[item.id.lower()] = item
    if wanted in pool:
        return pool[wanted]
    starts = [item for name, item in pool.items() if name.startswith(wanted)]
    if len(starts) == 1:
        return starts[0]
    if starts:
        raise FleetError("message_ambiguous", f"{given!r} begins {len(starts)} ids", subject=given,
                         candidates=[item.id for item in starts][:MAX_CANDIDATES])
    unread = [item.id for item in pool.values() if item.unread]
    near = next((close for size in range(len(wanted), 0, -1)
                 if (close := [name for name in unread if name.lower().startswith(wanted[:size])])), [])
    raise FleetError("message_not_found", f"no message {given!r} in {paths.inbox}", subject=given,
                     candidates=near[:MAX_CANDIDATES])


def _after_move(ctx: Context, paths: inbox.Paths, item: inbox.Item) -> tuple[inbox.Item, After | None]:
    """Return the item as it is after its move to `read/`, and the move; None when it is not moved."""
    if not item.unread:
        return item, None
    INBOX_MESSAGE.check("unread", "read", subject=item.id)
    target = inbox.target_name(paths.read, item.path.name)

    def move() -> None:
        with inbox.lock(paths):
            inbox.mark_read(item, target)
            if item.front["message_kind"] == "wake":
                event_writer.record(ctx.environ, ctx.config.fleet or "", ctx.clock(),
                                    ("wake_read", item.id, item.front["to"]),
                                    {"wake_id": item.id, "reason": "read"}, notes=ctx.notes)

    moved = inbox.Item(target, item.front, item.body, False)
    return (item, None) if ctx.dry_run else (moved, move)


def read(ctx: Context, given: str, agent: str | None, keep: bool) -> tuple[dict, After | None]:
    """Return the message and the move to `read/`; `keep` leaves it unread (no move)."""
    _, paths = _mailbox(ctx, agent)
    item = _match(paths, given, ctx)
    shown, move = (item, None) if keep else _after_move(ctx, paths, item)
    return {"result": {**shown.fields(), "text": item.body}}, move


def drain(ctx: Context, agent: str | None, limit: int | None) -> tuple[dict, After | None]:
    """Return up to `limit` unread items with their text, oldest first, and the moves of all of them to `read/`."""
    key, paths = _mailbox(ctx, agent)
    allowed = limit if limit is not None else ctx.config.value("mail.drain_limit", DEFAULT_DRAIN_LIMIT)
    if allowed < 1:
        raise UsageError(f"the drain limit must be at least 1, not {allowed}", subject="limit")
    unread = [item for item in inbox.items(paths) if item.unread]
    document: dict = {"items": []}
    moves: list[After] = []
    for item in unread[:allowed]:
        shown, move = _after_move(ctx, paths, item)
        document["items"].append({**shown.fields(), "text": item.body})
        moves.extend([move] if move else [])
    left = len(unread) - len(document["items"])
    if left:
        document["remaining_unread"] = left
        document["remedies"] = [remedy("drain the rest", ["agent_mail.py", "drain", key])]
    document["summary"] = {"text": f"{len(document['items'])} drained, {left} unread remain"}

    def move_all() -> None:
        for move in moves:
            move()

    return document, move_all if moves else None


def delete(ctx: Context, given: str, agent: str | None, force: bool) -> tuple[dict, After | None]:
    """Move an item to `read/`, or with `force` remove it; an item already read is left there."""
    _, paths = _mailbox(ctx, agent)
    item = _match(paths, given, ctx)
    if force:
        INBOX_MESSAGE.check("unread" if item.unread else "read", "removed", subject=item.id)

        def remove() -> None:
            with inbox.lock(paths):
                item.path.unlink()

        return ({"result": {"id": item.id, "path": str(item.path), "outcome": "would_remove" if ctx.dry_run
                            else "removed"}}, None if ctx.dry_run else remove)
    shown, move = _after_move(ctx, paths, item)
    outcome = "already_read" if move is None and not item.unread else "would_move" if ctx.dry_run else "moved"
    return {"result": {"id": item.id, "path": str(shown.path), "outcome": outcome}}, move
