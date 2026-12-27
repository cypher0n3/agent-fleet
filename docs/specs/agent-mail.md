# Agent Mail

## Overview

`skills/agent-fleet/scripts/agent_mail.py` sends, lists, reads, and deletes the message files in an agent's inbox, against the [Agent Mail Requirements](../requirements/agent-mail-requirements.md).
Its library is the module `mail.py`, which holds the send path and the inbox files, and the module `mail_cli.py`, which holds the command line, both in the agent-fleet skill's own package beside the script.
A top-level `mail` shim module re-exports the package's `mail.py`, so herdr imports it as `mail`.
It builds on [Fleet Configuration and Agent File Layout](fleet-config.md) and the [Tolerant CLI](cli-tolerance.md).
Agent Mail Usage shows agents how to use it.

## Inbox Layout

Traces To: R-MAIL-003, R-MAIL-004

The paths come from the shared fleet configuration reader, as [Resolving Paths](fleet-config.md#resolving-paths) says; the tool has no path code of its own.
With the default layout:

```text
agents/<name>/_inbox/
agents/+<lane>/<name>/_inbox/
```

Each inbox holds:

- message files, unread, at the top, each with a `message_kind` of `message`, `wake`, or `alert`;
- `read/`, for files already read or deleted;
- `.gitignore`, holding the single line `*`, so mail is never committed.

The tool creates missing paths through the shared helper of [Missing Inboxes](fleet-config.md#missing-inboxes), agent-fleet's `inbox.ensure`, which resolves and checks every path first, refusing an escape from the agent root, including through a symlink.
It then creates, in this order, whatever is missing: the agent folder, `_inbox/`, `read/`, and `.gitignore`, and reports a note record of code `created`, with the path in `file`, for each.
Existing files, including an existing `.gitignore`, are left unchanged; an existing inbox missing `read/` or `.gitignore` gets them added, with a note record each.
This applies to `send`, to `list`, and to `read` and `delete` for any agent in the map.

## Naming Agents

Traces To: R-MAIL-002, R-MAIL-004

- A given name is matched without regard to case to the `agents` map keys.
  Exactly one match is used, in the key's spelling, and a `normalized` note record reports it when the given spelling differs, as [Case Folding](cli-tolerance.md#case-folding) does for other values.
  Two keys cannot match, because the configuration refuses keys that differ only in case.
- A name with no match is refused, and nothing is created.
  When it equals a lane name, case aside, the error record says a lane is not an address and lists the lane's agents as `candidates`.
- A lane name and an agent name cannot be equal; the configuration check already refuses that.

## Sender Identity

Traces To: R-MAIL-002, R-MAIL-005

The sender is written `name@fleet`: the sender's `agents` map key, in its key spelling, and the fleet's name.
`send` takes the name, in order, from:

1. `--from NAME` or `--from NAME@FLEET`.
2. The agent folder the current directory is in, when it is one.
3. The herdr name of the caller's pane (`HERDR_PANE_ID`), matched to a map key without regard to case.

The fleet is the one `--from NAME@FLEET` gives, else the top-level `fleet` key of the fleet configuration, else `FLEET_MONITOR_FLEET`, else the label of the caller's herdr workspace, lowercased.
When none gives a fleet, `send` is a usage error that asks for `--from NAME@FLEET`, because a stored address always holds a fleet (R-FMT-018).
When none of the three gives a name, or the pane name matches no key, or herdr cannot name the pane, `send` is a usage error that asks for `--from`.
Each fallback used is reported as a `defaulted` note record.

`fleet-monitor` and every name starting with `operator` are reserved, compared without regard to case: no agent may send as either.
The one exception is the daemon, which passes `--from fleet-monitor` when it writes through this tool; the tool accepts `fleet-monitor` only from a caller outside a herdr pane, that is with neither `HERDR_PANE_ID` set nor `HERDR_ENV=1`, as `herdr_send.py` accepts it only with `--external-caller`.

## Message Files

Traces To: R-MAIL-005, R-MAIL-007

A message file is `<id>.md` in the recipient's inbox, and its front matter is that of [Inbox Files](file-formats-agent-fleet.md#inbox-files):

- `id` is the compact local time with offset (R-FMT-035), such as `20261218T093000-0500`, then the sender's name, then the slug of the title, joined with hyphens, with no recipient, and `-<n>` after a clash, so no file is overwritten, as [Inbox Files](file-formats-agent-fleet.md#inbox-files) defines the slug (OQ-17e); a name that is not letters, digits, `.`, `_`, or `-` is refused.
- The file is written atomically: to a hidden temporary file in the inbox, synced, then given its name by a hard link, which fails rather than replace a file.
  A file is never changed after that.

The file starts with front matter, then the text:

```yaml
---
schema: 1
kind: agent-fleet-message
message_kind: message
id: 20261218T093000-0500-fleetcaptain-review-needed
from: fleetcaptain@myfleet
to: builder-1@myfleet
sent: 2026-12-18T09:30:00-05:00
subject: Review needed
---
```

`subject` is left out when none is given.
The message id is the file name without `.md`, and it is what `read` and `delete` take.
An id is matched without regard to case, and a unique leading part of it is enough; an ambiguous part is an error that lists the matches.
An id equal to one item's id is used even when it also starts other ids, and an unread item wins over a read item with the same id.
A full file name given as the id, with `.md`, is read as the id, with a `normalized` note record.

## Commands

Traces To: R-MAIL-001, R-MAIL-006, R-MAIL-008, R-MAIL-010

- `send AGENT --text TEXT` or `send AGENT --file PATH` writes the message and prints its `id` and `path`.
  `--subject TEXT` is optional.
  `--text` follows [Escaped Line Breaks](cli-tolerance.md#escaped-line-breaks); `--file` copies the file's text.
  Exactly one of the two is required, and empty text is refused.
- `list [AGENT]` prints the unread items of the inbox, oldest first.
  Without `AGENT` it uses the agent whose folder the current directory is in, reported with `note_default`.
  `--all`, or its synonym `--full`, adds the items in `read/` and lists every item with no cap, as [Agent-Friendly Output](cli-tolerance.md#agent-friendly-output) says.
- `read ID` prints the whole document, flushes it, then moves the file to `read/`.
  `--keep` prints it and leaves it unread.
- `drain [AGENT]` prints the unread items, oldest first as `list` orders them, each as its whole document, and moves each file to `read/` only after the document has been printed and flushed, so a failure part way leaves the rest unread.
  It drains at most `--limit N` items, else the fleet configuration's `mail.drain_limit`, else 10; a limit below 1 is refused.
  When more unread items remain, it reports `remaining_unread` as a count and a remedy whose command is `drain` again, after the drained ones.
  Without `AGENT` it uses the agent whose folder the current directory is in, reported with `note_default`.
- `delete ID` moves the item to `read/`; an item already in `read/` is left there and reported `already read`.
  `--force` removes it instead, and the skill instructions require the user's explicit approval first.
- `--dry-run` on `send`, `read`, `delete`, `drain`, and on the creation of missing paths reports what would happen, with note records of code `would_create` and no change.
  `list` never changes anything except by the creation of Inbox Layout, which `--dry-run` also only reports.

`read` and `delete` search the inbox named by `--agent AGENT`, else the current agent's, and `read/` as well, so a read item can be read again or removed with `--force`.
Anyone may read or delete another agent's mail, as anyone may list it; the files are plain files in a shared work tree.
Moves are renames within the inbox; a name already in `read/` gets the numeric suffix.
An id found nowhere is the error code `message_not_found` with the exit reason `general_error` (1), whose `candidates` list the closest unread ids by their leading part.

`read` prints a `result` record of the item's `list` fields, with `state` and `path` as they are after the move, and `text`, the message without its front matter.
`drain` prints `items`, one record per item, each holding the `read` fields; an inbox with nothing unread prints an empty `items` list, and a dry run prints the items unmoved.
`delete` prints a `result` record with `id`, `path`, and `outcome`: `moved`, `removed`, `already_read`, or on a dry run `would_move` or `would_remove`.

## Listing Format

Traces To: R-MAIL-008, R-MAIL-009

`list` prints one YAML document whose `items` key holds a list, one record per item, and whose `summary` field holds the counts and one `text` line.
Each item has `id`, `message_kind`, `from`, `sent`, `subject` (when present), `state` (`unread` or `read`), and `path`; `message_kind` is `message`, `wake`, or `alert`, read from the file's front matter, and `kind` is never listed because it is the file format.
Hidden files, `.gitignore` among them, and folders are not items.

- Wake files are the `<wake id>.md` files that the daemon writes, as [Safe-Send Integration](agent-fleet.md#safe-send-integration) says, with the front matter of [Inbox Files](file-formats-agent-fleet.md#inbox-files), a `message_kind` of `wake`, and the wake text as the body.
  The tool lists one with `from` and `sent` from its front matter and the wake id as `id`.
- `read` and `delete` treat a wake file like a message: print and move to `read/`, or move, or remove with `--force`.
  A wake file's `state` field and the folder that holds it move together, as [Wake File](state-machines-agent-fleet.md#wake-file) says.
- The daemon's own tidy of expired wake files keeps working as it does now.
  The tool never renames or rewrites a wake file, except by the moves of `read` and `delete`, and a move to `read/` also sets the file's `state` field to `read`, the one change it makes to a wake file's content.
- A file in an old format, such as a headerless wake file or a message whose front matter lacks `schema` and `kind`, is refused with the `old_format` error that names the file, and the `agent-fleet-migrate` skill rewrites it.

## Long Messages From `herdr_send.py`

Traces To: R-MAIL-007

When `herdr_send.py prompt` has content over the 2000-character limit of [Safe-Send Integration](agent-fleet.md#safe-send-integration), measured on its delivery path after line breaks are folded where that path folds them, it no longer leaves the file to the sender.
It runs the tool's send path in-process, through `herdr_lib/long_message.py`, which imports the `mail` module from the agent-fleet skill, found with `require_skill("agent-fleet")`.
The recipient retains the target's resolved `<name>@<fleet>` identity and inbox configuration through placement; an unresolved recipient fleet is refused before writing a message or reusing a local namesake's pointer.
The sender is the full `<name>@<fleet>` identity resolved from `--from` or its pane-derived default under [Sender Names](fleet-roles.md#sender-names), and the text keeps its line breaks, a carriage return read as a line feed.
It then sends `REPORT: <path>` with the path the send path returned, in place of the content.
The old `<date>-<sender>-<topic>.md` name carried a topic, which would become the subject; `herdr_send.py` has no topic, so these messages have no subject.
The pointer's header is checked before the file is written, so a send the header rules refuse, such as `--no-header`, leaves no file.
A prompt repeated within the [Retried Commands](cli-tolerance.md#retried-commands) window, with the same content, resolved sender identity, and resolved recipient identity, and without `--again`, reuses the earlier file and its saved message instead of writing and delivering again; the saved message keeps a digest of the content and its pointer for this check.
A long message is refused, with nothing sent or written, when its sender identity cannot be resolved from `--from` or the pane-derived default, when the target's fleet inbox cannot be resolved, when the agent-fleet skill is missing, or when the send path refuses the names.
A dry run reports the would-be path and creates nothing, and no dry run of `herdr_send.py` creates the recipient's inbox.
The daemon's wake files keep their own writer, and carry the same `kind` as every inbox file with `message_kind: wake`.
A file in an inbox that is in an old format is reported with the old-format error (R-COMPAT-005), and the `agent-fleet-migrate` skill rewrites it.

## Input and Output

Traces To: R-MAIL-009

- The tool is a [Tolerant CLI](cli-tolerance.md) tool, with its section at [`agent_mail.py`](cli-tolerance.md#agent_mailpy).
- `--input FILE` or piped YAML, which includes JSON, is a [Command Input](cli-tolerance.md#command-input) document, so one call can send several messages, one `send:` item per message, and the batch is validated first.
- Output is one YAML document on standard output, with the notes in it and nothing on standard error unless it is a terminal, as [Output Contracts](output-contracts.md#the-output-document) says.
- The `--help` text carries examples only, as block YAML with quoted strings, and they are the only place examples live.
- Exit `0` on success, `1` (`general_error`) on a refused name, a missing id, or a file the tool cannot read or write, `2` (`usage_error`) on a usage error, `11` (`old_format`) on an old-format file, and `12` (`lock_held`) when another process holds the inbox lock.

## Decisions

The owner settled these questions before the tool was built.

- Missing agent folders: the shared reader creates the folder too, for any tool, rather than only `agent_mail.py`, so there is one rule; the owner sometimes spawns agents by hand.
  This reversed the earlier rule that a missing agent folder is a setup finding, never created as an inbox repair.
- Reading another agent's mail: anyone may, as anyone may list it, rather than only the owner unless `--agent` is given.
- `.gitignore` in an existing inbox: added with a note record, so no inbox is ever committed by accident, rather than only in inboxes the tool creates.
- Old `<date>-<sender>-<topic>.md` files and other old-format files: refused with `old_format` and rewritten by the `agent-fleet-migrate` skill, in place of the earlier rule that listed them as messages, since the tool reads only the new formats (R-COMPAT-001).
- The daemon sends as `fleet-monitor`, the one exception to that reserved name.
