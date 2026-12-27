# Open Questions

## Overview

This document lists what the requirements and specifications leave undecided, and where the specifications chose a detail that the owner should confirm.
It does not guess at an answer.
The owner's answered questions, including those that were once listed here, are in [Owner Answers](../requirements/owner-answers.md).
Each item names the requirement or specification it blocks.

## Undecided Details

These details are not decided anywhere, and each needs a decision before the code is written.

1. The exact members of every closed list that the requirements name and do not enumerate (R-OUT-012, R-FMT-004):
   the skip codes, the event names, the degraded conditions, the wake `ack` outcomes `read`, `acting`, `deferred`, and `declined`, the notes codes, the error codes, the evidence `where` kinds, and the send reasons with their retry and stop flags.
   The lists in the specifications are initial lists derived from the code audits, and each must be checked against every place the code writes such a value.
   Each error code must also be classified as retryable or permanent by R-OUT-022.
2. How the bounded did-you-mean candidates of R-FLEET-253 are chosen without edit-distance matching.
   The specification does not choose a method, and prefix and alias-dictionary matches are the likely ones.
3. The carried role-free `agents` map fallback, which finds a captain and an envoy by name when no entry has a `role` key.
   R-COMPAT-001 reads only the new formats, so the fallback may be an old format, and the specification keeps it until the owner rules.

## Differences Between Documents

These are places where two source documents disagree, and the specification chose a reading that the owner should confirm or reverse.

1. P-15 names an applied-default time for decision cards, and R-STATE-050 and the owner's answer 23 remove defaults.
   The specification drops the applied-default time and keeps `archived_at` and `followed_up_at`.
2. R-FMT-034 asks for the source of the agent type list to be confirmed in the specification.
   The specification reads the file stems of the host skills collection's agent definitions, from the folder named by `agent_types.source`, defaulting to the folder `agent_sources` beside the skills root, and adds the built-in types `human`, `lane`, `captain`, `admiral`, and `watcher` (OQ-TYPES) as the other `type` values.

## Specification Choices Without a Requirement

These choices fill a gap that the requirements leave, and each can change without changing a requirement.

1. The policy key names `prompting.wake_cadence` and `backend_check`, the event names `wake_delayed` and `backend_check`, and the codes `captain_working`, `delay_bound`, `seat_working`, `no_slot`, and `status_not_allowed`.
2. The names of the switches that the requirements leave open, `--clean` for a clean relaunch and `--supersedes` for a replacement decision card, the closed list of session states `known`, `pending`, and `unknown`, and the decision-log switches `--fleet NAME` and `--strict` with `DECISION_LOG_STRICT`, the codes `session_pending` and `clean_fallback` (R-STATE-073, R-STATE-074).
3. The monitor state file's shape: the keys, the seat record's fields, where each machine's state is stored, with the owning module of each key (R-STATE-040), where the owners listed in [Monitor State File](file-formats-agent-fleet.md#monitor-state-file) are specification choices.
4. The inbox message id, built from the compact time, the sender's name, and the recipient's name, and the file name that equals it (R-FMT-010).
5. The `ack` and `outcome` commands that write the stored state of a wake or a check, so that no tool reads an event back (R-STATE-026).
6. The mapping of a pool task to the state `started` while it is `blocked` or `in_review`.
7. The decision that the work log day file stores no time zone name, since its folder suffix gives it (R-FMT-015).
8. The loading mechanism: the two-root lookup, the generated entry bootstrap, and the `require_skill` function (R-PKG-005).
9. The exit reason `approval_required`, status `17`, and the error code `force_required` come from the maintainer's direction and are not yet in the published exit-code table of [Output Contracts](output-contracts.md#exit-codes), which the shared library branch is adding it to.
   The classification sentence there already lists `force_required` among the permanent codes.
10. The exit mapping of `fleet_notify.py note`: a note that was not shown exits `1`, with `card_written` and the `cause` in the result, where the old tool used its own number `4`.
11. The work log's entry and append field `kind` is renamed `type`, with the switches `--type` and `--append-type`, because OQ-11 says `kind` names only a file format; the identity record's TUI field of R-FMT-033 is likewise named `tui` (Q-KIND), and a stored `kind` there is read as a synonym of `tui` with a `key_synonym` note.
12. The zone table's `canonical` map, which lets the tool find a root's zone from a day folder's code when the root file is lost, since the day file no longer stores the zone.
13. The convention that a check tool whose result needs attention, such as a stale heartbeat, an open alert, an over-cap repository, or a missing need, exits `1` (`general_error`) with the findings in the document and no error record, as the decision log's `check` does, where each tool used its own number `3` before, and that a bad policy exits `integrity_failure` (16) and a bad fleet name or argument exits `usage_error` (2).
14. The decision log's `set-status` command, which makes the `interim` and `deferred` transitions, and its switches `--supersedes`, `--duplicate-of`, `--revisit-at`, and `--interim-result`, since the requirements name the states and not the commands.
15. The monitor state keys `readings`, `notional`, `notes`, and `send_exceptions`, their record shapes, their owning modules, and the `event_log.py exception` command, which store what the budget gate, the meter reader, the agent notes, and the send-exception audit read back from the event log today (R-STATE-026, R-STATE-040).
16. OQ-11 and Q-KIND imply renames for the other fields called `kind`.
    The agent entry's `kind` and the configuration key `kinds` become `tui` and `tuis`, with `--tui` on `entry add` and a `tuis` list in the backend registry.
    The input box reading's `kind` becomes `state`.
    The notional gate's `--kind` and `data.kind` become `--tui` and `data.tui`, because they hold the TUI.
    The check tool's `--expect-kind` becomes `--expect-tui`.
    The evidence `where`, the output item, and the backend load `kind` become `type`.
    Repair accepts old `kind` keys with a `normalized` note (File Repair).
17. Closed: the typed reference's `kind`, `ref_kinds`, `card_ref_kinds`, the error code `unknown_ref_kind`, and the switches `--ref-kind` and `--remove-ref-kind` became `type`, `ref_types`, `card_ref_types`, `unknown_ref_type`, `--ref-type`, and `--remove-ref-type`, and old names repair with a `normalized` note (item 16, File Repair).
    The file names `agent-kinds.yaml`, which the old-format refusal names, and herdr's own `--kind` switch are not renamed.

## Carried Material

1. The carried specifications were rewritten to the new formats where this pass found old ones, and the carried text may still hold an old form that a search did not find.
   Where a carried section disagrees with a new specification, the new one governs, and the disagreement is a defect to fix.
2. The backend capacity requirements moved into their own document to keep the agent fleet requirements within the document length limit.
   No id changed.
3. R-FLEET-118 is a removed requirement that keeps its number, so no specification traces to it, and the not-carried requirements of [Moved Requirements](../requirements/moved-requirements.md) are traced in [Moved Specifications](moved-specifications.md).
