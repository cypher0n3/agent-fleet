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
2. The requirement ids for the safe-send behavior that has none yet.
   The register says the rest of the reference is to be given ids, and the sections of [Safe-Send Behavior](safe-send.md) for steering, headerless sends, and long messages trace to none.
3. Where the private-detail patterns are kept for the gate's scan (R-PKG-008).
   They cannot be committed, because they would be the private detail.

4. How the bounded did-you-mean candidates of R-FLEET-253 are chosen without edit-distance matching.
   The specification does not choose a method, and prefix and alias-dictionary matches are the likely ones.
5. The carried role-free `agents` map fallback, which finds a captain and an envoy by name when no entry has a `role` key.
   R-COMPAT-001 reads only the new formats, so the fallback may be an old format, and the specification keeps it until the owner rules.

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

1. The policy key names `prompting.wake_cadence` and `backend_check`, the event names `wake_delayed` and `backend_check`, and the codes `captain_working`, `delay_bound`, `seat_working`, `no_slot`, and `status_not_allowed`.
   The routine-duties wake fires on the cadence, and the regular check-in wake is the other scheduled wake that a working captain delays; the rulings do not say how the two relate when the cadence is the same.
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

1. The carried specifications were rewritten to the new formats where this pass found old ones, and the carried text may still hold an old form that a search did not find.
   Where a carried section disagrees with a new specification, the new one governs, and the disagreement is a defect to fix.
2. The backend capacity requirements moved into their own document to keep the agent fleet requirements within the document length limit.
   No id changed.
