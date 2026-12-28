# Owner Answers

## Overview

The owner answered the questions raised while the requirements were drafted.
Each answer below is fixed, and the requirement ids it names carry its text.
The numbers are the question numbers that the [Carry-Forward Register](carry-forward-register.md) cites, as in "Q3".
The questions that remain open after these answers are listed in [Open Questions](../specs/open-questions.md).

## Answers

1. Existing ids are kept.
2. Files carry `schema` and `kind` fields (R-FMT-025, R-FMT-026, R-COMPAT-004).
3. All compatibility code moves to the `agent-fleet-migrate` skill (R-MIG-001, R-MIG-002).
4. The host skills collection handles both sync checks (R-PKG-010).
5. Shared code is the `agent-fleet-lib` skill (R-PKG-003).
6. One coordinated switch.
   One host skills collection change removes the old copies and adds the git source.
   Each host migrates, installs, and restarts its fleet monitor, accepting a few minutes down.
7. Decision card states and rulings (R-STATE-023, R-STATE-024, R-STATE-048 to R-STATE-052).
8. Task states and transitions (R-STATE-053 to R-STATE-056).
9. Keep `meta.updated` and the id counters, and remove the work log day file's `meta.id` and `meta.timezone` (R-FMT-022, R-FMT-023).
10. Ids and file names hold a compact local time with offset that no tool parses (R-FMT-035), and stored times use local offsets (R-FMT-014).
11. Addresses are `operator@fleet`, `fleet-monitor@fleet`, and `lane@fleet`, and a pane has its own field (R-FMT-032).
12. There is no JSON mode, and a terminal gets a one-line `Error:` on standard error (R-OUT-019, R-OUT-020).
13. All proposed format changes are approved, with changes (R-FMT-027 to R-FMT-029).
14. `note` events are allowed, and wake acknowledgements are typed `ack` events (R-FMT-030, R-FMT-031).
15. Python 3.11 or newer, on Linux and macOS only (R-IMPL-003).
16. Yes, `agent-fleet-lib` is a public name.
17. The 100 percent line and branch coverage bar holds (R-IMPL-006).
18. The license split is the same as the host skills collection's: MIT for code and tooling, and CC BY 4.0 for skill and documentation content.
19. Nothing is deferred, and everything moves.
20. A command that meets old files reports each one, shows the rest, and exits with an error status (R-COMPAT-007).
21. Backend statuses each behave differently (R-STATE-044 to R-STATE-047).
    The code treats all three of `reserved`, `away`, and `suspect` as "not available" today.
22. Exit codes are renumbered, with one shared table and a block per tool (R-STATE-036).
    Question 36 replaces the block per tool.
23. There is no overdue state and there are no defaults, and archived is a dated field (R-STATE-050, R-STATE-051).
    This extends question 7.
24. Reopening a task needs an explicit switch and goes to `pending` (R-STATE-054).
    This extends question 8.
25. The last session id lives in the monitor state's seat record, and a clean relaunch starts and records a fresh session (R-STATE-057 to R-STATE-059).
26. A backlog-review wake is sent at most once per period, with 4 hours as the default (R-STATE-060).
    Question 30 replaces the separate period.
27. A suspect backend is health-checked without disturbing running seats (OQ-01; R-STATE-064 to R-STATE-066).
    A seat that completed a reply in the last 5 minutes counts as a pass, with no prompt.
    A test prompt goes out only when no seat on the backend is working, at the lowest gateway priority, failing fast with no queueing, and a skipped check is logged as skipped.
    The check allows 60 seconds and runs every 15 minutes by default, both configurable.
    A pass returns the backend to available, and three real failures in a row leave it suspect and alert the quartermaster.
28. The quartermaster or admiral sets backend statuses on the operator's behalf, the operator may override, and no status waits on the operator (OQ-02; R-STATE-067, R-STATE-068).
    Available is set by the quartermaster, the admiral, or the monitor on a passing check.
    Reserved is set by the quartermaster or admiral only.
    Away is set by the quartermaster, the admiral, or the monitor on a detected usage cap with a known reset, and the monitor clears it when the return time passes.
    Suspect is set by the monitor on repeated errors or by a captain flagging what its seats see.
    Every change records who set it.
29. While the captain is working, the regular check-in wake is delayed, not skipped, and goes out once the captain is idle (OQ-03; R-STATE-062, R-STATE-069, R-STATE-070).
    The bound that it goes out regardless once one cadence period has passed since it was due is the maintainer's addition, pending the owner's objection.
    The hourly-duties wakes, which carry the backlog cleanup and the search for new work, are never delayed or skipped.
    The skip reason `fleet_busy` is replaced by a delay record.
30. The hourly-duties wake carries the backlog review, fires on the cadence, is never delayed or skipped, and records one stamp (OQ-04; R-STATE-060, R-STATE-063).
    The separate backlog-review period is removed.
31. The carried requirements that are compatibility code, R-FLEET-158, R-FLEET-159, R-FLEET-161, and R-ARMADA-011, move to `agent-fleet-migrate` (R-MIG-001, R-MIG-002; see [Moved Requirements](moved-requirements.md)).
32. The shared CLI settings and the task tool's settings sit directly in the agent-fleet configuration folder, and the standard input wait variable is `AGENT_FLEET_CLI_STDIN_WAIT_SECONDS` (R-FLEET-157).
33. The routine work item for syncing the skills checkout is named `skills-sync` (R-ROLE-028).
34. The routine-duties wake replaces the name "hourly duties" everywhere, and periods and delays are stored in seconds (OQ-04a; R-STATE-060, R-STATE-061, R-STATE-063, R-STATE-069).
    Setup's `daily`, `hourly`, and `every-4-hours` are presets, and the delayed check-in bound is a seconds setting that defaults to the cadence.
35. Tools repair bad input automatically as far as possible, report each repair in notes, and only then refuse, and most refusals are retryable (OQ-05; R-OUT-022, R-OUT-023).
    An unknown state is mapped from known aliases and near-misses with a note, and a missing field is filled when it can be derived, such as a task with no status becoming `pending`, which settles R-TODOS-057 against R-STATE-053.
    Permanent refusals are reserved for integrity failures and conditions only the operator can clear.
36. One small shared exit-code table serves all six tools, coded by reason and not by tool (OQ-06; R-STATE-036, R-OUT-015, R-OUT-020, R-OUT-021).
    The rows are 0 success, 1 general_error, 2 usage_error, 10 refused_retryable, 11 old_format, 12 lock_held, 13 missing_skill, 14 target_not_ready, 15 budget_refused, 16 integrity_failure, 130 interrupted, and 143 terminated.
    Each row has a reason name, a meaning, and a remedy, a shared `help exit-codes [code|name]` lookup prints them, and the terminal's error line ends with `exit <code> (<reason>)`.
    The finer codes stay in the error record, and the per-tool blocks are dropped.
37. Interim decision cards are listed as open, and deferred cards are hidden until their `revisit_at` passes and are then listed as open (OQ-07; R-STATE-071, R-STATE-072).
    The check command exits non-zero for a deferred card past its `revisit_at` and for an interim card older than a configurable age in seconds, by default 604800.
38. Command and file input is repaired only by deterministic means that each resolve to exactly one target, and guessing is forbidden (OQ-05a; R-FLEET-250 to R-FLEET-253).
    Each repair is a note with a step token, and a refusal is retryable and carries the reason, the steps tried, and bounded did-you-mean candidates.
39. The private-detail patterns live in `${XDG_CONFIG_HOME:-~/.config}/agent-fleet/private-patterns.txt` locally and in an Actions secret in hosted checks (OQ-08; R-PKG-011).
    The local gate prints a visible skipped note when the file is absent, the hosted workflow runs the full scan, both run the generic home-path and user-name scan, and a pattern is never printed.
40. The safe-send behavior with no earlier ids, steering, headerless sends, long messages, and the caller check, gets new ids written from the shipped reference (OQ-09; R-SEND-010 to R-SEND-016).
41. A refusal that needs the user's explicit approval, such as a missing `--force`, is permanent under OQ-05's operator-only conditions, with the exit reason `approval_required` (17) and the error code `force_required` (maintainer direction; R-OUT-024, R-WORKLOG-003, R-WORKLOG-007).
42. One combined wake per cadence carries both the check-in and the routine duties (OQ-10; R-STATE-060, R-STATE-062, R-STATE-069, R-STATE-070).
    It is delayed while the captain works, up to `prompting.check_in_delay_bound_seconds`, which defaults to the cadence, then sent regardless, and it is never skipped.
    There is one wake, one setting, and one stamp, and this supersedes the two-wake parts of answers 29, 30, and 34.
43. Every inbox file has the kind `agent-fleet-message`, one file type and one schema, and a separate `message_kind` field from the closed list `message`, `wake`, and `alert`; `kind` names only the file format (OQ-11; R-FMT-011, R-FMT-025).
44. A stored agent reference is a `name@fleet` string for plain attribution, which says who sent or wrote, and an identity record for assignment and acting, which says who is assigned or who acted (OQ-12; R-FMT-018, R-FMT-033).
    The task `assignee`, `claim.by`, and status history `actor`, and a decision card's history `actor` and interim `applied_by`, are records.
45. `answered` is final with no reopen, and an answer changes only through a new card that supersedes the old one (OQ-13; R-STATE-023, R-STATE-024).
    The old card moves from `answered` to `superseded` with a link to its replacement, the new card links back, and the `--owner-reopens` switch and answer revisions are dropped.
46. A decision card has `type` of `decision`, `question`, or `note`, and a boolean `blocking`, false by default, for a card that blocks work, with no card-level `kind` field (OQ-14; P-08).
    The migration maps the old kind `blocked` to `blocking: true` and the old kind `note` to type `note`.
47. Safe-send frame detection follows what each harness actually draws, kept per TUI profile and matched by shape with tolerances, with the box-drawing rule as the fallback for a TUI with no profile and each profile pinned by a captured fixture (OQ-15; R-SEND-003, R-SEND-017).
48. A migrated record has every required value, with no gap, no placeholder, and no migrated-only exemption, so `at` is never null on a record marked migrated and the earlier `migrated: true` exemption is dropped (OQ-16; R-MIG-004).
    The migrating agent finds the values or asks the operator, the migration plan lists each missing value with where it looked, apply refuses until a supplied mapping covers them all, and a passed silent default that nobody applied stays open.
49. R-TODOS-090 follows OQ-05a: a ref kind or tracker is repaired only by the deterministic steps, and close names appear only as candidates in the refusal, never applied (maintainer direction; R-TODOS-090, R-TODOS-091, R-OUT-023).
50. A stored session is `known`, `pending`, or `unknown`, and `--clean` forces a fresh session whatever is stored (OQ-17a; R-STATE-073, R-STATE-074, R-FLEET-124).
    A relaunch without `--clean` of an `unknown` session starts clean and reports a note, and one of a `pending` session is refused as retryable.
    The old `--fresh` switch is replaced by `--clean`.
51. A fleet keeps one monitor state file, the specification documents the owning module of each key, and R-STATE-040 drops the enforced registry of readers (OQ-17b; R-STATE-040).
52. BR-01: `force_required` is a permanent error code with the exit reason `approval_required` (17), and the classification sentence of the output contracts lists it (maintainer ruling derived from OQ-05 and OQ-05a; R-OUT-024; items 41 and 52 are the same ruling).
    BR-02: a command that changes anything refuses an unknown switch, whatever its closeness to a declared one, as the usage error `unknown_switch`, and close names appear only as candidates and are never applied, while a command that changes nothing strips an unknown switch with an `unknown_key_stripped` note (maintainer ruling derived from OQ-05 and OQ-05a; R-FLEET-251).
53. A decision card's `supersedes` is a list of letters, since one card can replace several (maintainer direction; P-08, R-STATE-024).
54. A person in an identity record has a `fleet` as well, since the operator and every person are written `name@<fleet>` (maintainer direction; R-FMT-032, R-FMT-033).
55. A card's `followed_up_at` and `archived_at` may be null, which is a value meaning the step was not done, and not a gap (maintainer direction; R-STATE-051).
56. A grant's status, one of `granted`, `started`, `expired`, and `revoked`, and its baseline live only in the monitor state file's `grants` map, the grant itself is a budget record, and the policy holds only who may grant what (OQ-17c; P-14; R-FLEET-057, R-FLEET-098).
    The states `active`, `expired`, and `revoked` in the first wording of OQ-17c were illustrative, and the machine of [Grants](../specs/state-machines.md#grants) is the one that stands.
57. The suite's per-kind schema files are the one source of the formats, and the migration tool's own `assets/formats.yaml` is a stopgap until they are published, after which it loads them (maintainer direction; R-MIG-003).
58. Budget drift stays the closed list `none`, `moved`, and `mismatch`, where `mismatch` is the old `length`, and `early_reset` is its own field of the window and not a drift state (maintainer direction; P-09).
59. No tool reads a value back from the event log: the gate's readings and burn-check starts, the meter and note counters, the session record, and the send exceptions are stored in the monitor state under keys with documented owners, and the log is an audit copy only (maintainer direction; R-STATE-026, R-STATE-040).
60. Two note codes are added to the closed note list as maintainer additions required by R-FLEET-182 and R-OUT-011 (maintainer direction):
    `output_not_saved` says long output could not be saved and was printed whole, per R-FLEET-182, and the shared library branch already lists it in the output contracts.
    `source_ignored` says an invalid setting, such as `AGENT_TOOL_OUTPUT_DAYS`, fell back to its default, and it is listed here in the closed note list.
61. A saved send message is one flat NDJSON record appended under a file lock, with no folders and no claim renames, and the deliverer reports `running`, `started`, or `start_failed` (OQ-17d; confirms the choice in the saved-message section of the safe-send specification).
62. Every tool-read file kind has one schema in the YAML form of the yaml-lite schema subset, named `<name>-schema.yaml`, so the policy, agent-kinds, fleet-config, roles, todos, decision-log, and the two work-log kinds are YAML schemas and none is JSON Schema (owner rulings on schema format and YAML-first; R-FMT-024, R-FLEET-127, R-TODOS-009).
63. The inbox message id, which is also its file name, is the compact local time, then the sender name, then a short slug of the message title, with no recipient, and `-2`, `-3` after a same-second clash (OQ-17e; R-FMT-010).
    The slug is the title in lowercase, each run of characters outside `a-z` and `0-9` replaced by `-`, trimmed, cut to at most 40 characters, and `message` when there is no title.
    The one id form covers wake and alert files too, since all three are the file kind `agent-fleet-message` (OQ-11); a wake with no subject takes its first reason as the slug, such as `routine-duties`, and an alert with no subject takes its class (maintainer direction).
64. There is one command, `ack WAKE_ID [--outcome CODE]`, which records receipt at once, and the outcome can come with the ack or be added later by the same command, with no separate `outcome` command (OQ-17f; R-FMT-031, R-STATE-026).
65. A pool task counts as started, for notional work and burn tracking, while it is `in_progress` or `in_review` and not while it is `blocked`, and tracking pauses while it is blocked and resumes when it leaves (OQ-17g; R-STATE-043).
66. `captain`, `admiral`, and `watcher` are built-in agent types, like `human` and `lane`, with no definition files (OQ-TYPES; R-FMT-034).
67. Identity and seat records name the TUI field `tui`, matching herdr's `--tui`, in place of `kind`, which names only a file format (Q-KIND; R-FMT-033).
68. OQ-11 holds everywhere: `kind` names only file formats, so the agent entry's `kind` is `tui`, the input box reading's `kind` is `state`, and the notional gate's `--kind` and `data.kind` are `--tui` and `data.tui`, with repair accepting the old `kind` keys as synonyms with a note (maintainer direction; OQ-11, Q-KIND).
69. The OQ-11 rule covers reference types too: `ref_kinds` is `ref_types`, `card_ref_kinds` is `card_ref_types`, and a typed reference's `kind` is `type`, in the task file, the work log, and the decision log's card references, with old names repaired with a note (maintainer direction).
70. Q-DYM and Q-DYM-2 narrow the fuzzy ban of OQ-05a: refusal candidates come from `difflib`, at most five, or the whole closed list when it has twelve or fewer entries, and a value is applied only when exactly one candidate is one edit away and the value is at least five characters, as the repair step `close_match`, on any command, and never for destructive fields (ids, delete and remove targets, agent and fleet names, `--force`).
71. The decision log's closed list `evidence_kinds` is `evidence_types`, with the old name repaired with a note (OQ-11; maintainer direction).
72. Q-ROLES: the role-free `agents` map fallback is dropped, and a map with entries and no `role` key is an old format, refused with `old_format` (exit 11) and the remedy of running `agent-fleet-migrate`.
73. Q-P15: the applied-default time of P-15 is dropped, and an old card with a default applied migrates to the interim ruling form, with status `interim`, the applied answer as the interim option, the old actor as `interim.applied_by`, and the applied time as `interim.at`.
74. Q-TYPESRC: the agent types include those defined in dotagents, that is the file stems of its `agent_sources` folder (the default beside the skills root, overridable by `agent_types.source`), plus the five built-in types, and a definition is a `*.md` file whose front matter `name` equals the file stem, so `README.md` is not a type and a mismatched name is skipped with a `source_ignored` note (confirms the R-FMT-034 reading).
75. Q-WLTZ: the work log day file stores no time zone name, since its folder suffix gives it, and the zone table's `canonical` map finds a root's zone from a day folder's code when the root file is lost (confirms spec choices 5 and 9).
76. Q-LOAD: the loading mechanism stays, that is the two-root lookup, the generated entry bootstrap, and `require_skill` (confirms spec choice 6), and installing all the skills together is the documented, supported setup, while a split install still works through the two-root lookup.
77. Q-COMPAT4: R-COMPAT-004 has one narrow exception, a fleet configuration whose `agents` map has entries and no `role` key is an old format despite a current header, refused with `old_format` (exit 11) and a remedy that names `agent-fleet-migrate` (Q-ROLES).
78. Q-REG: a detected agent that is not in the agents map is handled as ephemeral: it is never written to the agents map, so no entry without a role exists; it is recorded in `temp-agents.yaml` and removed when its seat is gone; and the setup check lists each as an informational ephemeral finding with the step `entry add NAME --role ROLE --purpose TEXT --tui TUI` to make it permanent (amends R-FLEET-172, R-FLEET-173, R-FLEET-174, and R-FLEET-175; resolves spec choice 32).
