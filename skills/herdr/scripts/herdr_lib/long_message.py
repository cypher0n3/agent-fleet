"""Content over the channel limit goes to the recipient's inbox through the mail module of the agent-fleet skill.

Satisfies R-SEND-015 (a message over 2000 characters on its delivery path is written as an inbox message and
`REPORT: <path>` is sent in its place; the recipient keeps its `name@fleet` identity; a recipient or a sender that
cannot be resolved, a missing skill, or refused names stop the send before anything is written; a dry run reports
the would-be path and creates nothing), R-MAIL-007 (the send path runs in-process, through this module), R-PKG-007
(a missing skill is the error `skill_missing`), R-FMT-019 (the sender is the full `name@fleet`).

PENDING ON UNIT 4 (the agent-fleet skill, which is not built yet): the call below is built to an API that unit
must provide, and the tests run it against a fake module. The API this file needs:

- A module named `mail`, importable once `require_skill("agent-fleet", ...)` has put the skill's `scripts` folder on
  the module search path.
- `mail.deliver(config, recipient, sender, text, subject=None, dry_run=False) -> path`, where `config` is the loaded
  `FleetConfig`, `recipient` and `sender` are `name@fleet` addresses, and `text` is the whole message.
- It writes `text` as one inbox message for `recipient`, from `sender`, and returns the path of the message file (a
  string or a `Path`); with `dry_run` it writes nothing and returns the path it would have written.
- It raises `FleetError` for a recipient it cannot place or a refused name, before writing anything.
"""

from __future__ import annotations

import importlib
from pathlib import Path

from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.skill_loader import require_skill

from .context import TOOL, Context
from .outcomes import refuse
from .targets import Found

LIMIT = 2000
MAIL_MODULE = "mail"


def is_long(text: str) -> bool:
    """Return whether `text`, as its delivery path will send it, is over the limit."""
    return len(text) > LIMIT


def recipient_of(ctx: Context, requested: str, found: Found, fleet: str | None) -> str:
    """Return the recipient's `name@fleet`; refuse before anything is written when its fleet cannot be resolved."""
    name = found.name or found.pane
    qualified = requested.partition("@")[2] if "@" in requested else fleet
    config = ctx.config()
    if not qualified or config is None or config.entry_key(name) is None:
        raise refuse("invalid_input", f"the message is over {LIMIT} characters and {name!r} has no resolved fleet "
                                      "inbox to hold it; shorten it, or send it inside a configured fleet",
                     subject=requested)
    return f"{config.entry_key(name)}@{qualified}"


def store(ctx: Context, recipient: str, sender: str | None, text: str, dry_run: bool) -> str:
    """Write the text to the recipient's inbox and return the `REPORT: <path>` pointer for the pane."""
    if not sender:
        raise refuse("missing_header_part", f"a message over {LIMIT} characters is written to the recipient's inbox, "
                                            "which needs --from to name its sender")
    config = ctx.config()
    require_skill("agent-fleet", TOOL)
    try:
        mail = importlib.import_module(MAIL_MODULE)
    except ImportError as error:
        raise FleetError("skill_missing", f"the skill agent-fleet has no mail module: {error}",
                         subject="agent-fleet") from error
    path = mail.deliver(config, recipient, sender, text, subject=None, dry_run=dry_run)
    return f"REPORT: {Path(str(path))}"
