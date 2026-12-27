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
    Still open: how a suspect backend is health-checked, and who may set each status.
    The code treats all three of `reserved`, `away`, and `suspect` as "not available" today.
22. Exit codes are renumbered, with one shared table and a block per tool (R-STATE-036).
23. There is no overdue state and there are no defaults, and archived is a dated field (R-STATE-050, R-STATE-051).
    This extends question 7.
24. Reopening a task needs an explicit switch and goes to `pending` (R-STATE-054).
    This extends question 8.
25. The last session id lives in the monitor state's seat record, and a clean relaunch starts and records a fresh session (R-STATE-057 to R-STATE-059).
26. A backlog-review wake is sent at most once per period, with 4 hours as the default (R-STATE-060).
