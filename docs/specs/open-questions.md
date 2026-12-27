# Open Questions

## Overview

This document lists what the requirements and specifications leave undecided, and where the specifications chose a detail that the owner should confirm.
It does not guess at an answer.
The owner's answered questions are in [Owner Answers](../requirements/owner-answers.md).
Each item names the requirement or specification it blocks.

## Questions Left Open by the Owner

These two parts of question 21 are open, and they block [Backend Status](state-machines-agent-fleet.md#backend-status).

1. How is a `suspect` backend health-checked, and what is the check's input and its pass condition (R-STATE-047)?
   Until it is decided, no tool runs the check, and the exit from `suspect` is undefined.
2. Who may set each backend status (R-STATE-044 to R-STATE-047)?
   The operator, the quartermaster, a fleet's captain, and the monitor itself are the candidates, and no source says which may set which.

## Undecided Details

These details are not decided anywhere, and each needs a decision before the code is written.

1. The "keeps the captain informed" test of the busy-fleet skip (R-STATE-062).
   The skip code `fleet_busy` exists, and no scheduled wake is skipped for it until the test is defined.
2. Whether the hourly-duties wake keeps its own `backlog_review` reason (R-STATE-060).
   The specification sends every backlog-review wake through one gate and one stamp, which removes that second source.
3. The exact members of every closed list that the requirements name and do not enumerate (R-OUT-012, R-FMT-004):
   the skip codes, the event names, the degraded conditions, the wake `ack` outcomes `read`, `acting`, `deferred`, and `declined`, the notes codes, the error codes, the evidence `where` kinds, and the send reasons with their retry and stop flags.
   The lists in the specifications are initial lists derived from the code audits, and each must be checked against every place the code writes such a value.
   In particular, `unknown_state` and `missing_field` are classified as a retryable and a permanent refusal, and the owner should confirm that split.
4. The exit-code blocks and numbers (R-STATE-036).
   The specification proposes the blocks `10` to `29` for herdr, `30` to `49` for agent fleet, `50` to `59` for decision log, `60` to `69` for task management, `70` to `79` for work log, and `80` to `89` for shared codes, with the numbers listed in the [exit-code table](output-contracts.md#exit-codes).
5. How `check` of a decision card reads the new states `interim` and `deferred` for a blocker ledger (R-STATE-025).
   The specification reads them as open, with exit `0`.
6. The requirement ids for the safe-send behavior that has none yet.
   The register says the rest of the reference is to be given ids, and the sections of [Safe-Send Behavior](safe-send.md) for steering, headerless sends, and long messages trace to none.
7. Where the private-detail patterns are kept for the gate's scan (R-PKG-008).
   They cannot be committed, because they would be the private detail.

## Differences Between Documents

These are places where two source documents disagree, and the specification chose a reading that the owner should confirm or reverse.

1. R-FMT-011 asks for a message `kind` from a closed list, and R-FMT-025 asks for a file `kind` naming the file type.
   The specification uses one field and one list for both: `agent-fleet-message`, `agent-fleet-wake`, and `agent-fleet-alert` (see [File Kinds](file-formats.md#file-kinds)).
2. R-FMT-018 stores every reference to an agent as the string `name@fleet`, and R-FMT-033 says the string is used only for command input and display where an item needs an identity record.
   The specification stores the string where the item needs only an address, and a record where it needs more, such as a task's assignee.
3. P-15 names an applied-default time for decision cards, and R-STATE-050 and the owner's answer 23 remove defaults.
   The specification drops the applied-default time and keeps `archived_at` and `followed_up_at`.
4. R-STATE-023 lists `answered` among the final states, and R-STATE-024 lets the owner reopen it.
   The specification marks it final and gives it one guarded exit, the owner's reopen, as it does for a task's final states under R-STATE-054.
5. P-08 gives a card a `kind`, and a card already has a `type` of `decision` or `question`.
   The specification keeps `type` and adds `kind` with the values `plain`, `blocked`, and `note`.
6. R-SEND-003 gives the frame rule as `─` or `━`, and the shipped safe-send reference also allows `=` and a space-padded label in some kinds, with a profile able to set its own rule pattern.
   The specification keeps the requirement's text as the shared default and records the profile override.
7. R-FMT-034 asks for the source of the agent type list to be confirmed in the specification.
   The specification reads the file stems of the host skills collection's agent definitions, from the folder named by `agent_types.source`, defaulting to the folder `agent_sources` beside the skills root, and adds `human` and `lane` as the other `type` values.

## Specification Choices Without a Requirement

These choices fill a gap that the requirements leave, and each can change without changing a requirement.

1. The policy key names `prompting.wake_cadence` and `prompting.backlog_review_period_seconds`.
2. The names of the switches that the requirements leave open, `--clean` for a clean relaunch and `--owner-reopens` for a decision card's reopen, and the closed list of session states `known`, `pending`, and `unknown`.
3. The monitor state file's shape: the keys, the seat record's fields, where each machine's state is stored, and the registry of key readers that makes R-STATE-040 testable.
4. The place of a grant's status, the `grants` map of the monitor state file, in place of the policy file (proposed change P-14).
5. The saved message as one flat NDJSON record with a lock in place of folders and a claim rename, and the deliverer report states `running`, `started`, and `start_failed`.
6. The inbox message id, built from the compact time, the sender's name, and the recipient's name, and the file name that equals it (R-FMT-010).
7. The `ack` and `outcome` commands that write the stored state of a wake or a check, so that no tool reads an event back (R-STATE-026).
8. The mapping of a pool task to the state `started` while it is `blocked` or `in_review`.
9. The decision that the work log day file stores no time zone name, since its folder suffix gives it (R-FMT-015).
10. The loading mechanism: the two-root lookup, the generated entry bootstrap, and the `require_skill` function (R-PKG-005).

## Carried Material

1. The carried specifications still describe today's formats: event log lines, printed summaries, UTC times, and sender roles.
   Their requirements are amended, but the specification text is not yet rewritten to the records, the local time form, and the `name@fleet` addresses of the new specifications.
   Where they disagree, the new specification governs, and each carried section that disagrees needs a rewrite pass.
2. The carried specifications name today's code layout, including `skills/_lib/` packages and the import path that [YAML Subset and Schema Subset](yaml-lite.md) describes.
   R-PKG-005 replaces that loading with `require_skill`, so those sections need a rewrite to the layout of [Packaging and Shared Code Loading](packaging.md).
3. The carried documents' skills sync parts, the old-path move parts, and the permanent alias part are not carried (R-PKG-010, R-MIG-001, R-MIG-002).
   This repository's reading of Q3 and Q4 is that R-FLEET-158, R-FLEET-159, R-FLEET-161, and R-ARMADA-011 are compatibility code and move to the migration skill, which the owner should confirm.
4. The carried text put the shared CLI settings and the task tool's settings in a folder named for the host skills collection.
   They now sit directly in the agent-fleet configuration folder, and the environment variable for the standard input wait is `AGENT_FLEET_CLI_STDIN_WAIT_SECONDS`.
   The owner should confirm both names.
5. The routine work item for syncing the skills checkout is now named `skills-sync`, since the old name held the host collection's name.
   The owner should confirm the closed-list value.
6. R-TODOS-057 treats a task with no status as `pending` and with no priority as `medium`, while R-STATE-053 declares the status list and R-STATE-010 records each change.
   Whether a missing status stays a default or becomes a refused file is not decided.
7. The backend capacity requirements moved into their own document to keep the agent fleet requirements within the document length limit.
   No id changed.
