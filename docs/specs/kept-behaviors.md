# Kept Behaviors

## Overview

This specification records the behaviors that the owner named as fixed and working, and says how the rebuild keeps each one.
It meets the [Kept Behavior Requirements](../requirements/kept-behavior-requirements.md).
Each behavior is the same after the rebuild as it is today, apart from the output and format changes of [Output Contracts](output-contracts.md) and [File Formats](file-formats.md).
The carried specifications that hold the full text of these behaviors are listed in the [Carry-Forward Register](../requirements/carry-forward-register.md), and [Open Questions](open-questions.md) records that they are not yet in this repository.

## Session Naming for the Pi Kind

Traces To: R-KEEP-001

The kind data file `skills/agent-fleet/assets/agent-kinds.yaml` keeps the entry for the pi kind as it is.
Its naming command is `/name {name}`, its terminal title pattern is `π - {name} - *`, its exit command is `/quit`, its state field is `agent_status`, and its session arguments are `--session {session_uuid}`.
The naming form was confirmed live on pi 1.12.0: the command prints `Session name set: NAME` and titles the terminal `π - NAME - DIR`.
The title contains the character `π`, so the data file keeps a Unicode value, which is allowed for data files and is not a document.
No code hardcodes a kind's commands, and each kind's argument templates stay marked unverified until they are tested live.

## An Unnamed Caller

Traces To: R-KEEP-002, R-OUT-008, R-OUT-009, R-OUT-010

When the calling pane has no agent name, the tool fails with the error code `caller_unnamed`.
The error record's `message` says that the pane has no agent name, and its `remedies` holds one entry whose `command` is the argument list `[herdr, agent, rename, <pane id>, <name>]`, with the pane id from the environment and the name left for the caller to give.
Who may act is a separate rule, kept under [Who May Run an Agent](#who-may-run-an-agent).

## Fleet Search

Traces To: R-KEEP-003

`fleet_search.py` and the shared matcher keep their behavior.

- The matcher takes `-e PATTERN` repeated, `-F`, `-i`, `-s`, `-S`, `-w`, `-x`, `-v`, and `-U`, with smart case as the default, and `list --search` of the decision log, work log, and task tools uses the same matcher.
- The sources are the decision logs, work logs, task boards, and inboxes of the current fleet, a named fleet with `--fleet`, or every fleet with `--all-fleets`.
- The ranking is the best tier, then the score of the match count plus 2 for an open item, then the newest date, then the fleet, source, file, and id.
- Every hit holds its whole card, and `--limit` reports `omitted` when it cuts hits.
  Output over 200 lines is saved and announced by a record, as [Lists, Summaries, and Saved Output](output-contracts.md#lists-summaries-and-saved-output) says.

An item counts as open through the one open function of its tool: the decision card's, the task's, and an unread message.
A source file that is in an old format is a problem of the search, reported with its path, and the search goes on without it (R-COMPAT-007).

## Long Output in a Private Folder

Traces To: R-KEEP-004

Output over the line limit is saved in a private per-user temporary folder, and each save deletes saved files older than 30 days.
The announcing record is defined in [Lists, Summaries, and Saved Output](output-contracts.md#lists-summaries-and-saved-output).

## Lane Limits

Traces To: R-KEEP-005

Lane limits inform captains and are not enforced against them.
A fleet's allocation on a backend is enforced only when a seat starts, and the start is refused with the error code `allocation_refused` and the reason `target_not_ready` (exit 14) when the allocation has no room.
Backend status adds one rule to this: a backend that is not `available` for the fleet gives the fleet no room (see [Backend Status](state-machines-agent-fleet.md#backend-status)).

## Relaunch

Traces To: R-KEEP-006

Relaunch keeps its session continuity, its checks before the exit, and its move to the configured home.
The session continuity is the resume of the stored session, with the clean-relaunch rule of [Relaunch and Session Continuity](state-machines-agent-fleet.md#relaunch-and-session-continuity).
The checks before the exit include the turn check, which refuses an agent that is mid-turn, and the exit is sent only when they pass.
After a resume relaunch, a session filed by its start folder moves to the agent's configured home, and the resume is confirmed.
The life-cycle states of the command are in [Agent Life Cycle](state-machines-agent-fleet.md#agent-life-cycle).

## Who May Run an Agent

Traces To: R-KEEP-007

Launch, relaunch, and stop of an agent are allowed to the operator, the quartermaster, the admiral, and the captain that dispatches it, and an agent never acts on itself.
The trust switch stays as it is: a launch that stops at a trust dialog reports `needs_trust` with the reason `target_not_ready` (exit 14) and names the trust switch when it applies, and it never answers the dialog itself.
The permit is computed from the caller on every call, and it is not a state.

## Kickoff

Traces To: R-KEEP-008

Kickoff keeps printing one YAML document with the same sections, listed in [Kickoff Document](output-contracts.md#kickoff-document).
