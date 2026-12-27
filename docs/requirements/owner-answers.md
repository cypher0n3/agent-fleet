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
