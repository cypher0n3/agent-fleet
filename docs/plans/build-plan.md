# Build Plan

## Overview

This plan rebuilds the agent fleet suite from its approved contract: the skills `agent-fleet` (with the shared skill `agent-fleet-lib`), `herdr`, `decision-log`, `task-management`, and `work-log`.
Status: the [requirements](../requirements/requirements.md), the [specifications](../specs/README.md), and the file-format models in `contracts/` are approved; the repository holds no skill tool code (only the checkers in `scripts/`) and no feature files, and its gate runs `lint-md`, `scan-private`, `check-contracts`, and `test` (which has no tests yet).
Owner ruling Q-PATH: rebuild code and tests from the specifications on a new branch, reusing code from the old branch `integration/rebuild-r2` where it fits, and land it as one build pull request.
Owner rulings that bind every unit: shipped tools use only the Python standard library and Pydantic is a development-time tool only (R-LIB-005, R-LIB-070); public functions state PEP 316 contracts that CrossHair checks in CI (R-LIB-071); requirements, specifications, and Gherkin feature files come before code; BDD scenarios are independent tests whose in-process steps assert observable effects; `just ci` is the single gate, and the final gate runs on GitHub CI (R-LIB-006).
Specifications state the intended state, so no status text goes into them; this plan may state status.

The plan holds 176 units in 25 waves.
Every wave heading lists the units that can run at the same time, each on its own branch and worktree, and no two units of a wave edit the same production module.
A coding seat takes one unit at a time; the reviewer checks each unit before it merges into the integration branch.
The [Requirement Coverage](#requirement-coverage) list maps every requirement id to its feature unit and its build units.

## Decision Points

The plan states an assumption for each open point so work can start; a different answer changes only the part named.

- D6, CI workflow:
  - R-LIB-006 and the gate specification require Python 3.11 and the latest release, and `.github/workflows/ci.yml` runs one job.
  - Assumed: Z01 edits the workflow only after the owner approves the matrix.

Settled points, no longer open:

- D5: CI pins the captures and definition fields already held; the live checks against the real agent programs are run by the coordinator or a host lead with those programs installed, and the results are recorded (owner ruling Q-LIVE-CHECKS).
- D1: both repositories get an integration branch `build/rebuild`; the tests branch merges first through its own pull request, and the one build pull request pins that merged commit (owner ruling Q-TESTS-BRANCH, Z04).
- D2: the test runner is pytest with pytest-bdd and coverage, used at development time only.
- D3: the coordinator fixes the `Traces To:` line of the Card Status section of `docs/specs/decision-log.md` to include R-DL-012, so no unit waits on it.
- D4: the specification wins (owner ruling Q-PROFILE-FILE), so the profiles file is `herdr/assets/tui-profiles.json`.

## Findings

These are recorded, not resolved, and add no scope.

- F-1, R-DL-012 was the one requirement no specification section traced; the trace line is fixed by the coordinator (D3), and D04 builds the behavior the specification already describes.
- F-2, R-CFG-013, R-CFG-022, and R-SEND-004 are only partly buildable in CI (D5): A05 and H01 build the data shape, the loaders, and the offline checks, and the live checks stay with the owner.
- F-3, R-MON-023, R-MON-024, R-MON-043, and R-MON-045 name real service managers, desktops, and push services: M11, M12, and M14 build and test the unit-file text, the liveness datagram, the heartbeat staleness rule, and the notifier calls against test doubles, and the owner verifies the real systemd, launchd, desktop, and push behavior at setup.
- F-4, R-LIB-020 to R-LIB-023, R-LIB-030 to R-LIB-036, R-LIB-066, and R-LIB-067 are shared rules that every tool shows: the library units build them once, and each tool's CLI unit (H12, D09, W06, T10, A06, A10, M01, M07, B01) re-runs the shared scenarios against its own tool.
- F-5, `integration/rebuild-r2` was built against earlier text: each unit's Discovery step diffs the reused module with the current specification section, and the specification wins every difference.
- F-6, no old code exists in either source for these: the dispatch tool (S01 to S04), `profile_drift` (H11), `directed_by` (T09), the goal prompt (S02), and `reset_plan` (B08); they are new.
- F-7, the tests repository already has a `main` branch and one open pull request ref; G01 reads both before it adds files, and keeps anything that fits the contract.

## Conventions

The path shorthands below stand for the paths on the right.

- `LIB/`: `agent-fleet-lib/scripts/agent_fleet_lib/`.
- `HRD/`: `herdr/scripts/herdr_lib/`.
- `DLG/`: `decision-log/scripts/decision_log_lib/`.
- `WLG/`: `work-log/scripts/work_log_lib/`.
- `TSK/`: `task-management/scripts/task_management/`.
- `AFS/`: `agent-fleet/scripts/agent_fleet_skill/`.
- `tests/`: the test repository attached as the `tests/` submodule; feature files sit in `tests/features/<area>/`.
- `r2:L/`, `r2:F/`, `r2:H/`, `r2:D/`, `r2:W/`, `r2:T/`: the same families on branch `integration/rebuild-r2` (read only), where skills sit under `skills/`: `skills/agent-fleet-lib/scripts/agent_fleet_lib/`, `skills/agent-fleet/scripts/agent_fleet_skill/`, `skills/herdr/scripts/herdr_lib/`, `skills/decision-log/scripts/decision_log_lib/`, `skills/work-log/scripts/work_log_lib/`, and `skills/task-management/scripts/task_management/`.
- `r2:skills/...`, `r2:tests/...`, `r2:justfile`: literal paths on that branch.
- `shipped:<skill>/scripts/...`: the shipped implementation of the installed skills, read only, used only where the old branch has no module.
- `lib:`, `herdr:`, `decision-log:`, `work-log:`, `task-management:`, `agent-fleet:`, `fleet-config:`, `fleet-monitor:`, `fleet-budget:`, `fleet-roles:`, `meta-repos:`: the specification files `agent-fleet-lib.md`, `herdr.md`, `decision-log.md`, `work-log.md`, `task-management.md`, `agent-fleet.md`, `fleet-config.md`, `fleet-monitor.md`, `fleet-budget.md`, `fleet-roles.md`, and `meta-repos.md` under `docs/specs/`; sections are named by heading.

## Unit Procedure

Every unit has one focus, one failing test or gate, one production change in one module family, and one red, green, refactor cycle.
Each unit line below gives the requirement ids it satisfies, its specification sections, what it creates, the test that must fail first, and the code to reuse; the steps are the same for every unit.

- Discovery: read the unit's requirement ids, its specification sections, and its reuse files, and list each difference between the reused code and the specification; the specification wins.
- Feature: the unit's F unit has already written its scenarios; the unit adds only the step code for them, in one step module of its own, `tests/<area>/steps/<unit id in lower case>.py`, in process, and each step asserts an observable effect; no two units share a step module or a test file within a wave.
- Red: add the named failing test, run `just test-one <test file>`, and record that it fails for the stated reason before any production change.
- Green: make the smallest change in the named module family; state PEP 316 `pre:` and `post:` contracts on every public function; bring only the touched lines of reused code up to the current standard; add no suppression comment.
- Refactor: clean up only while the test stays green.
- Gate: run these checks, and do not start a dependent unit until they pass.
  - `just test-one <test files>` and `just lint-python <changed .py files>`.
  - `just check-public-contracts <changed module>` (after G06) and `just check-crosshair <changed module>` (after G08); the reviewer runs both on the modules of units that merged earlier.
  - `just check-traceability --ids <the unit's ids>`, so each id is traced by a specification section, a scenario, and a test.
  - `just lint-md <changed .md files>` and `just scan-private`.
  - G01, G02, G03, and G05 run the reduced gate their lines state, because the recipes they need do not exist yet.
- Closeout: commit on the unit branch with a plain imperative message and no trailers, then report the commit hash, the red failure, the gate output, and any deviation to the reviewer; the unit merges into the integration branch only after review passes, and its creator deletes the branch and worktree after the merge.
- No unit runs the full `just ci` locally; Z04 pushes and the GitHub checks are the final gate.
- Shared data files (`justfile`, `agent-fleet-lib/assets/closed-lists.yaml`, `error-codes.yaml`, `aliases.yaml`, and the `conftest.py` and `__init__.py` files that G01 creates in every test package) take appended entries only, and the reviewer settles any merge conflict in them in unit order.
- Changing any `SKILL.md` or reference text needs wording the owner has approved first; units that name a skill file only test its existing text.

## Execution Plan

Each line is one unit; a unit starts only when every unit in its `after` list has merged.

### Wave 1

One unit, G01, runs in this wave.

- [ ] **G01 Test Scaffold** (after: none)
  - Satisfies: none (tooling that later units use); Spec: lib: Repository and Loading; The Gate.
  - Create: tests repository: `justfile` (recipes `ci`, `scan-private`, `run`), pytest and pytest-bdd config, `.coveragerc` (line and branch, fail under 100), every test package up front (`__init__.py`, `conftest.py`, and an empty `steps/` package in each of `lib`, `herdr`, `decision_log`, `work_log`, `task_management`, `agent_fleet`, `scripts`, and `support` under `tests/`); parent `justfile` recipe `test-one PATH`.
  - Red: `tests/scripts/test_scaffold.py::test_coverage_floor_is_one_hundred_with_branch` fails because no coverage config exists.
  - Gate: reduced gate, since no lint or traceability recipe exists yet: `just test-one tests/scripts/test_scaffold.py`, `just lint-md`, and `just scan-private`; Reuse: r2:justfile `test` recipe; r2:tests/run_support.py.

Hold point: start wave 2 units only when every wave 1 unit they follow has passed its gate and review.

### Wave 2

These 3 units run at the same time: G02, G03, G05.

- [ ] **G02 Python Lint Recipe** (after: G01)
  - Satisfies: none (tooling that later units use); Spec: lib: The Gate (step 1).
  - Create: `justfile` recipe `lint-python PATHS`; `.pylintrc`; `.flake8`; `tools/pylint_skip_bootstrap.py`; `scripts/check_suppressions.py`.
  - Red: `tests/scripts/test_check_suppressions.py::test_noqa_comment_fails_the_scan`.
  - Gate: reduced gate: `just test-one tests/scripts/test_check_suppressions.py`, `just lint-python scripts/check_suppressions.py tools/pylint_skip_bootstrap.py`, and `just scan-private`; Reuse: r2:.pylintrc; r2:tools/pylint_skip_bootstrap.py; r2:tests/test_pylint_skip_bootstrap.py; r2:justfile `lint-python`.
- [ ] **G03 Traceability and Feature Checker** (after: G01)
  - Satisfies: none (tooling that later units use); Spec: lib: The Gate (step 7).
  - Create: `scripts/check_traceability.py` (reads requirement ids, `Traces To:` lines, `@R-...` feature tags, test citations; options `--ids IDS` (the ids of one unit), `--prefix`, `--features`, `--strict`); recipe `check-traceability`; stdlib Gherkin parser `scripts/gherkin_lite.py`.
  - Red: `tests/scripts/test_check_traceability.py::test_requirement_without_scenario_is_reported`.
  - Gate: reduced gate: `just test-one tests/scripts/test_check_traceability.py` and `just scan-private`; the reviewer runs `just lint-python` on its files once G02 has merged, before G03 merges; Reuse: r2:tests/herdr/test_traceability.py (idea only).
- [ ] **G05 Offline Test Support** (after: G01)
  - Satisfies: none (tooling that later units use); Spec: lib: Repository and Loading (tests run offline with a fake herdr).
  - Create: `tests/support/fake_herdr.py` (a scripted `herdr` command line), `tests/support/tool_runner.py` (runs a tool in process with an environment and returns its YAML document).
  - Red: `tests/support/test_fake_herdr.py::test_agent_list_returns_scripted_rows`.
  - Gate: reduced gate: `just test-one tests/support/test_fake_herdr.py` and `just scan-private`; the reviewer runs `just lint-python` on its files once G02 has merged, before G05 merges; Reuse: r2:tests/herdr/support.py; r2:tests/run_support.py; r2:tests/agent_fleet/support.py.

Hold point: start wave 3 units only when every wave 2 unit they follow has passed its gate and review.

### Wave 3

These 21 units run at the same time: F01, F02, F03, F04, F05, F06, F07, F08, F09, F10, F11, F12, F13, F14, F15, F16, F17, F18, F19, F20, F21.

- [ ] **F01 Library Repository and Gate Features** (after: G03)
  - Satisfies: R-LIB-001 to R-LIB-006, R-LIB-068, R-LIB-070 to R-LIB-071; Spec: lib: Repository and Loading; The Gate.
  - Create: `tests/features/lib/repository_and_gate.feature`.
  - Red: `just check-traceability --features --ids "R-LIB-001..006 R-LIB-068 R-LIB-070..071"` fails and lists each of those ids as having no scenario.
  - Gate: `just check-traceability --features --ids "R-LIB-001..006 R-LIB-068 R-LIB-070..071"` passes, each scenario carries its `@R-...` tag, is independent, and asserts an observable effect; Reuse: new; read `r2:tests/**` for scenario wording only.
- [ ] **F02 Library Envelope Features** (after: G03)
  - Satisfies: R-LIB-010, R-LIB-011, R-LIB-012, R-LIB-013, R-LIB-014, R-LIB-015; Spec: lib: File Envelope.
  - Create: `tests/features/lib/file_envelope.feature`.
  - Red: `just check-traceability --features --ids "R-LIB-010..015"` fails and lists each of those ids as having no scenario.
  - Gate: `just check-traceability --features --ids "R-LIB-010..015"` passes, each scenario carries its `@R-...` tag, is independent, and asserts an observable effect; Reuse: new; read `r2:tests/**` for scenario wording only.
- [ ] **F03 Library Output and Exit Code Features** (after: G03)
  - Satisfies: R-LIB-020, R-LIB-021, R-LIB-022, R-LIB-023, R-LIB-024; Spec: lib: Output; Exit Codes.
  - Create: `tests/features/lib/output_and_exit_codes.feature`.
  - Red: `just check-traceability --features --ids "R-LIB-020..024"` fails and lists each of those ids as having no scenario.
  - Gate: `just check-traceability --features --ids "R-LIB-020..024"` passes, each scenario carries its `@R-...` tag, is independent, and asserts an observable effect; Reuse: new; read `r2:tests/**` for scenario wording only.
- [ ] **F04 Library Tolerant Input Features** (after: G03)
  - Satisfies: R-LIB-030, R-LIB-031, R-LIB-032, R-LIB-033, R-LIB-034, R-LIB-035, R-LIB-036; Spec: lib: Tolerant Input; Command Input.
  - Create: `tests/features/lib/tolerant_input.feature`.
  - Red: `just check-traceability --features --ids "R-LIB-030..036"` fails and lists each of those ids as having no scenario.
  - Gate: `just check-traceability --features --ids "R-LIB-030..036"` passes, each scenario carries its `@R-...` tag, is independent, and asserts an observable effect; Reuse: new; read `r2:tests/**` for scenario wording only.
- [ ] **F05 Library Repair, YAML, and Lock Features** (after: G03)
  - Satisfies: R-LIB-040, R-LIB-041, R-LIB-050, R-LIB-051, R-LIB-052, R-LIB-053, R-LIB-054; Spec: lib: Tool-Maintained File Repair; YAML Lite and Schema Lite; Tool Header; Locked Writes.
  - Create: `tests/features/lib/repair_yaml_locks.feature`.
  - Red: `just check-traceability --features --ids "R-LIB-040..041 R-LIB-050..054"` fails and lists each of those ids as having no scenario.
  - Gate: `just check-traceability --features --ids "R-LIB-040..041 R-LIB-050..054"` passes, each scenario carries its `@R-...` tag, is independent, and asserts an observable effect; Reuse: new; read `r2:tests/**` for scenario wording only.
- [ ] **F06 Library State, Live Configuration, and Derived Value Features** (after: G03)
  - Satisfies: R-LIB-060, R-LIB-061, R-LIB-062, R-LIB-063, R-LIB-064, R-LIB-065, R-LIB-066, R-LIB-067; Spec: lib: State Machines; Live Configuration; Derived Values; One Call per Action.
  - Create: `tests/features/lib/state_and_derived.feature`.
  - Red: `just check-traceability --features --ids "R-LIB-060..067"` fails and lists each of those ids as having no scenario.
  - Gate: `just check-traceability --features --ids "R-LIB-060..067"` passes, each scenario carries its `@R-...` tag, is independent, and asserts an observable effect; Reuse: new; read `r2:tests/**` for scenario wording only.
- [ ] **F07 Safe Send Check, Tier, and Steering Features** (after: G03)
  - Satisfies: R-SEND-001 to R-SEND-007, R-SEND-019, R-SEND-021, R-SEND-023, R-SEND-028 to R-SEND-031; Spec: herdr: Checks; Tiers; Post-Send Check; Read-Back and Paste; Profile Fields for Sending; Steering.
  - Create: `tests/features/herdr/checks_tiers_steering.feature`.
  - Red: `just check-traceability --features --ids "R-SEND-001..007 R-SEND-019 R-SEND-021 R-SEND-023 R-SEND-028..031"` fails and lists each of those ids as having no scenario.
  - Gate: `just check-traceability --features --ids "R-SEND-001..007 R-SEND-019 R-SEND-021 R-SEND-023 R-SEND-028..031"` passes, each scenario carries its `@R-...` tag, is independent, and asserts an observable effect; Reuse: new; read `r2:tests/**` for scenario wording only.
- [ ] **F08 Safe Send Queue, Header, and Outcome Features** (after: G03)
  - Satisfies: R-SEND-008 to R-SEND-018, R-SEND-020, R-SEND-022, R-SEND-024 to R-SEND-027, R-SEND-032 to R-SEND-035; Spec: herdr: Retries and Saved Messages; Sender and Header; Profile Fields for Sending; Send Outcomes; Saved Message; Tolerant Input; Target Lookup.
  - Create: `tests/features/herdr/queue_header_outcomes.feature`.
  - Red: `just check-traceability --features --ids "R-SEND-008..018 R-SEND-020 R-SEND-022 R-SEND-024..027 R-SEND-032..035"` fails and lists each of those ids as having no scenario.
  - Gate: `just check-traceability --features --ids "R-SEND-008..018 R-SEND-020 R-SEND-022 R-SEND-024..027 R-SEND-032..035"` passes, each scenario carries its `@R-...` tag, is independent, and asserts an observable effect; Reuse: new; read `r2:tests/**` for scenario wording only.
- [ ] **F09 Decision Log Features** (after: G03)
  - Satisfies: R-DL-001 to R-DL-004, R-DL-006 to R-DL-012; Spec: decision-log: all sections.
  - Create: `tests/features/decision_log/decision_log.feature`.
  - Red: `just check-traceability --features --ids "R-DL-001..004 R-DL-006..012"` fails and lists each of those ids as having no scenario.
  - Gate: `just check-traceability --features --ids "R-DL-001..004 R-DL-006..012"` passes, each scenario carries its `@R-...` tag, is independent, and asserts an observable effect; Reuse: new; read `r2:tests/**` for scenario wording only.
- [ ] **F10 Work Log Features** (after: G03)
  - Satisfies: R-WL-001 to R-WL-011; Spec: work-log: all sections.
  - Create: `tests/features/work_log/work_log.feature`.
  - Red: `just check-traceability --features --ids "R-WL-001..011"` fails and lists each of those ids as having no scenario.
  - Gate: `just check-traceability --features --ids "R-WL-001..011"` passes, each scenario carries its `@R-...` tag, is independent, and asserts an observable effect; Reuse: new; read `r2:tests/**` for scenario wording only.
- [ ] **F11 Task Management Features** (after: G03)
  - Satisfies: R-TASK-001 to R-TASK-024; Spec: task-management: all sections.
  - Create: `tests/features/task_management/tasks.feature`.
  - Red: `just check-traceability --features --ids "R-TASK-001..024"` fails and lists each of those ids as having no scenario.
  - Gate: `just check-traceability --features --ids "R-TASK-001..024"` passes, each scenario carries its `@R-...` tag, is independent, and asserts an observable effect; Reuse: new; read `r2:tests/**` for scenario wording only.
- [ ] **F12 Fleet, Mail, Kickoff, Search, and Setup Features** (after: G03)
  - Satisfies: R-FLEET-001 to R-FLEET-012, R-MAIL-001 to R-MAIL-006, R-SETUP-001 to R-SETUP-007; Spec: agent-fleet: all sections.
  - Create: `tests/features/agent_fleet/fleet_mail_setup.feature`.
  - Red: `just check-traceability --features --ids "R-FLEET-001..012 R-MAIL-001..006 R-SETUP-001..007"` fails and lists each of those ids as having no scenario.
  - Gate: `just check-traceability --features --ids "R-FLEET-001..012 R-MAIL-001..006 R-SETUP-001..007"` passes, each scenario carries its `@R-...` tag, is independent, and asserts an observable effect; Reuse: new; read `r2:tests/**` for scenario wording only.
- [ ] **F13 Fleet Configuration and Agent Home Features** (after: G03)
  - Satisfies: R-CFG-001 to R-CFG-012, R-CFG-023, R-CFG-025 to R-CFG-030, R-CFG-034 to R-CFG-037; Spec: fleet-config: Configuration Folder; File Format; Configuration Schema; Names, Paths, and Discovery; Agent Folders and Lanes; Inboxes; Fleet Workspaces; Agents Map.
  - Create: `tests/features/agent_fleet/config_and_homes.feature`.
  - Red: `just check-traceability --features --ids "R-CFG-001..012 R-CFG-023 R-CFG-025..030 R-CFG-034..037"` fails and lists each of those ids as having no scenario.
  - Gate: `just check-traceability --features --ids "R-CFG-001..012 R-CFG-023 R-CFG-025..030 R-CFG-034..037"` passes, each scenario carries its `@R-...` tag, is independent, and asserts an observable effect; Reuse: new; read `r2:tests/**` for scenario wording only.
- [ ] **F14 Agent Tool and Harness Features** (after: G03)
  - Satisfies: R-CFG-013 to R-CFG-022, R-CFG-024, R-CFG-031 to R-CFG-033; Spec: fleet-config: Harness Definitions; Generated Commands and Harness Definitions; Agent Tool; Seat Session; Self Relaunch; Trust, Relaunch Into Home, and Rename.
  - Create: `tests/features/agent_fleet/agent_tool_and_harnesses.feature`.
  - Red: `just check-traceability --features --ids "R-CFG-013..022 R-CFG-024 R-CFG-031..033"` fails and lists each of those ids as having no scenario.
  - Gate: `just check-traceability --features --ids "R-CFG-013..022 R-CFG-024 R-CFG-031..033"` passes, each scenario carries its `@R-...` tag, is independent, and asserts an observable effect; Reuse: new; read `r2:tests/**` for scenario wording only.
- [ ] **F15 Monitor Core Features** (after: G03)
  - Satisfies: R-MON-001 to R-MON-022, R-MON-027 to R-MON-031, R-MON-033 to R-MON-035, R-MON-037, R-MON-047 to R-MON-053; Spec: fleet-monitor: Daemon and Policy; Policy Format; Hot Reload; Hang Watch; Wake Preconditions and Reasons; Wake Delivery; Captain Wake Procedure; No-Idle Protocol; Captain Lookup and Seat Names; Roles and Hierarchy Resolution; Quartermaster; Monitor State; Features; Captain Workspaces.
  - Create: `tests/features/agent_fleet/monitor_core.feature`.
  - Red: `just check-traceability --features --ids "R-MON-001..022 R-MON-027..031 R-MON-033..035 R-MON-037 R-MON-047..053"` fails and lists each of those ids as having no scenario.
  - Gate: `just check-traceability --features --ids "R-MON-001..022 R-MON-027..031 R-MON-033..035 R-MON-037 R-MON-047..053"` passes, each scenario carries its `@R-...` tag, is independent, and asserts an observable effect; Reuse: new; read `r2:tests/**` for scenario wording only.
- [ ] **F16 Monitor Liveness and Notification Features** (after: G03)
  - Satisfies: R-MON-023 to R-MON-026, R-MON-032, R-MON-036, R-MON-038 to R-MON-046; Spec: fleet-monitor: Liveness; Alert Levels; Notional Gate; Setup Guide.
  - Create: `tests/features/agent_fleet/monitor_liveness_notifications.feature`.
  - Red: `just check-traceability --features --ids "R-MON-023..026 R-MON-032 R-MON-036 R-MON-038..046"` fails and lists each of those ids as having no scenario.
  - Gate: `just check-traceability --features --ids "R-MON-023..026 R-MON-032 R-MON-036 R-MON-038..046"` passes, each scenario carries its `@R-...` tag, is independent, and asserts an observable effect; Reuse: new; read `r2:tests/**` for scenario wording only.
- [ ] **F17 Dispatch Features** (after: G03)
  - Satisfies: R-DISP-001 to R-DISP-009; Spec: fleet-monitor: Dispatch and Queue; Wake Preconditions and Reasons.
  - Create: `tests/features/agent_fleet/dispatch.feature`.
  - Red: `just check-traceability --features --ids "R-DISP-001..009"` fails and lists each of those ids as having no scenario.
  - Gate: `just check-traceability --features --ids "R-DISP-001..009"` passes, each scenario carries its `@R-...` tag, is independent, and asserts an observable effect; Reuse: new; read `r2:tests/**` for scenario wording only.
- [ ] **F18 Budget Features** (after: G03)
  - Satisfies: R-BUD-001 to R-BUD-026; Spec: fleet-budget: Tool and Files through Cost Hints.
  - Create: `tests/features/agent_fleet/budget.feature`.
  - Red: `just check-traceability --features --ids "R-BUD-001..026"` fails and lists each of those ids as having no scenario.
  - Gate: `just check-traceability --features --ids "R-BUD-001..026"` passes, each scenario carries its `@R-...` tag, is independent, and asserts an observable effect; Reuse: new; read `r2:tests/**` for scenario wording only.
- [ ] **F19 Backend Features** (after: G03)
  - Satisfies: R-BND-001 to R-BND-013; Spec: fleet-budget: Backend Registry through Suspect Backend Check.
  - Create: `tests/features/agent_fleet/backends.feature`.
  - Red: `just check-traceability --features --ids "R-BND-001..013"` fails and lists each of those ids as having no scenario.
  - Gate: `just check-traceability --features --ids "R-BND-001..013"` passes, each scenario carries its `@R-...` tag, is independent, and asserts an observable effect; Reuse: new; read `r2:tests/**` for scenario wording only.
- [ ] **F20 Role and Envoy Features** (after: G03)
  - Satisfies: R-ROLE-001 to R-ROLE-012, R-ENVOY-001 to R-ENVOY-003; Spec: fleet-roles: all sections.
  - Create: `tests/features/agent_fleet/roles_and_envoy.feature`.
  - Red: `just check-traceability --features --ids "R-ROLE-001..012 R-ENVOY-001..003"` fails and lists each of those ids as having no scenario.
  - Gate: `just check-traceability --features --ids "R-ROLE-001..012 R-ENVOY-001..003"` passes, each scenario carries its `@R-...` tag, is independent, and asserts an observable effect; Reuse: new; read `r2:tests/**` for scenario wording only.
- [ ] **F21 Meta Repository Features** (after: G03)
  - Satisfies: R-META-001 to R-META-017; Spec: meta-repos: all sections.
  - Create: `tests/features/agent_fleet/meta_repositories.feature`.
  - Red: `just check-traceability --features --ids "R-META-001..017"` fails and lists each of those ids as having no scenario.
  - Gate: `just check-traceability --features --ids "R-META-001..017"` passes, each scenario carries its `@R-...` tag, is independent, and asserts an observable effect; Reuse: new; read `r2:tests/**` for scenario wording only.

Hold point: start wave 4 units only when every wave 3 unit they follow has passed its gate and review.

### Wave 4

These 3 units run at the same time: G04, G07, L01.

- [ ] **G04 Bootstrap Generator** (after: F01, G02)
  - Satisfies: R-LIB-002; Spec: lib: Repository and Loading (entry bootstrap).
  - Create: `agent-fleet-lib/assets/entry_bootstrap.py`; `agent-fleet-lib/scripts/sync_bootstrap.py` (`--check`); recipe `check-bootstrap`.
  - Red: `tests/lib/test_bootstrap_blocks.py::test_check_fails_when_a_generated_block_differs`.
  - Gate: the standard gate on `tests/lib/test_bootstrap_blocks.py`; Reuse: r2:L/bootstrap_blocks.py; r2:skills/agent-fleet-lib/assets/entry_bootstrap.py; r2:tests/test_bootstrap_blocks.py.
- [ ] **G07 Repository Layout Guards** (after: F01, G01)
  - Satisfies: R-LIB-001, R-LIB-003, R-LIB-004, R-LIB-005, R-LIB-068; Spec: lib: Repository and Loading; The Gate (step 4).
  - Create: `tests/scripts/test_repo_layout.py` (six skill folders with `SKILL.md`, `scripts/`, `references/`, `assets/`; skill names unchanged; shipped code imports only the standard library; `just scan-private` fails on a planted home path with a user name and passes on `/home/me/`); creates any missing skill folder.
  - Red: `tests/scripts/test_repo_layout.py::test_each_skill_folder_has_scripts_references_and_assets`.
  - Gate: the standard gate on `tests/scripts/test_repo_layout.py`; Reuse: new.
- [ ] **L01 Exit Table and Closed Lists** (after: F03, G01, G02)
  - Satisfies: R-LIB-024; Spec: lib: Exit Codes; File Envelope (closed lists).
  - Create: `agent-fleet-lib/assets/exit-codes.yaml`, `closed-lists.yaml`; `LIB/exit_codes.py`, `exit_help.py`, `closed_lists.py`, `assets.py`; `tests/lib/test_published_tables.py` (parses the spec's exit list); step module `tests/lib/steps/l01.py`.
  - Red: `tests/lib/test_published_tables.py::test_exit_table_equals_the_spec_list`.
  - Gate: the standard gate on `tests/lib/test_published_tables.py`; Reuse: r2:L/exit_codes.py, exit_help.py, closed_lists.py, assets.py; r2:assets/exit-codes.yaml, closed-lists.yaml; r2:tests/test_published_tables.py, test_closed_lists_and_codes.py.

Hold point: start wave 5 units only when every wave 4 unit they follow has passed its gate and review.

### Wave 5

These 2 units run at the same time: G06, A17.

- [ ] **G06 Public Contract Presence Check** (after: F01, L01, G02)
  - Satisfies: R-LIB-071; Spec: lib: The Gate (step 6).
  - Create: `scripts/check_public_contracts.py` (every public function states PEP 316 `pre:` and `post:` lines or leading asserts); recipe `check-public-contracts PATH`, added to the `check-contracts` recipe.
  - Red: `tests/scripts/test_check_public_contracts.py::test_function_without_contract_is_reported`.
  - Gate: the standard gate on `tests/scripts/test_check_public_contracts.py`; Reuse: new.
- [ ] **A17 Doctrine, No Mirror, and Failure Modes** (after: F12, G07)
  - Satisfies: R-FLEET-001, R-FLEET-002, R-FLEET-009; Spec: agent-fleet: Layout and Skill; Failure Modes and Limits.
  - Create: `tests/agent_fleet/test_skill_text.py` (sources listed, no tool writes a roster or status mirror, each failure class in the spec's "Failure Modes and Limits" appears once with one mechanism, and each agent-facing rule among them is stated in `agent-fleet/SKILL.md`: read the pane before calling a seat done, read the clock and report what was read, peer messages are never approval, check recorded rulings first, no status mirror); doc fixes need approved wording; step module `tests/agent_fleet/steps/a17.py`.
  - Red: `tests/agent_fleet/test_skill_text.py::test_every_failure_class_maps_to_one_mechanism`.
  - Gate: the standard gate on `tests/agent_fleet/test_skill_text.py`; Reuse: new.

Hold point: start wave 6 units only when every wave 5 unit they follow has passed its gate and review.

### Wave 6

These 6 units run at the same time: L02, L03, L05, L07, L19, G08.

- [ ] **L02 Time Forms** (after: F02, G06)
  - Satisfies: R-LIB-012; Spec: lib: File Envelope (Times); Tolerant Input (parse_timestamp).
  - Create: `LIB/time_forms.py` (`now`, `parse`); step module `tests/lib/steps/l02.py`.
  - Red: `tests/lib/test_time_forms.py::test_now_has_local_offset_and_whole_seconds`.
  - Gate: the standard gate on `tests/lib/test_time_forms.py`; Reuse: r2:L/time_forms.py; r2:tests/test_time_forms.py.
- [ ] **L03 YAML Reader** (after: F05, G06)
  - Satisfies: R-LIB-050, R-LIB-052; Spec: lib: YAML Lite and Schema Lite (YAML subset).
  - Create: `LIB/yaml_subset.py` (`load`), `LIB/yaml_scalars.py`, `LIB/yaml_flow.py`; step module `tests/lib/steps/l03.py`.
  - Red: `tests/lib/test_yaml_subset.py::test_anchor_is_rejected_with_its_line`.
  - Gate: the standard gate on `tests/lib/test_yaml_subset.py`; Reuse: r2:L/yaml_subset.py, yaml_scalars.py, yaml_flow.py; r2:tests/test_yaml_subset.py, test_yaml_flow.py.
- [ ] **L05 Schema Subset Validator** (after: F05, G06)
  - Satisfies: R-LIB-051; Spec: lib: YAML Lite and Schema Lite (Schema subset).
  - Create: `LIB/schema_lite.py` (`validate`, `iter_errors`, `resolve`, `x-` annotations); step module `tests/lib/steps/l05.py`.
  - Red: `tests/lib/test_schema_lite.py::test_unsupported_keyword_raises_schema_error_when_reached`.
  - Gate: the standard gate on `tests/lib/test_schema_lite.py`; Reuse: r2:L/schema_lite.py; r2:tests/test_schema_lite.py.
- [ ] **L07 Errors, Notes, and Records** (after: F03, L01, G06)
  - Satisfies: R-LIB-021, R-LIB-022; Spec: lib: Output (error record, notes, service logs).
  - Create: `LIB/errors.py`, `LIB/records.py`, `agent-fleet-lib/assets/error-codes.yaml`; `tests/lib/test_no_message_matching.py` (guard: no reader applies a pattern to message text); step module `tests/lib/steps/l07.py`.
  - Red: `tests/lib/test_records_and_errors.py::test_error_record_has_closed_code_and_command_as_argument_list`.
  - Gate: the standard gate on `tests/lib/test_records_and_errors.py`; Reuse: r2:L/errors.py, records.py; r2:assets/error-codes.yaml; r2:tests/test_records_and_errors.py.
- [ ] **L19 Shared Text Matcher** (after: F10, G06)
  - Satisfies: R-WL-008; Spec: work-log: Commands (search); decision-log: Commands (--search).
  - Create: `LIB/text_search.py`; step module `tests/lib/steps/l19.py`.
  - Red: `tests/lib/test_text_search.py::test_smart_case_and_fixed_string_flags`.
  - Gate: the standard gate on `tests/lib/test_text_search.py`; Reuse: r2:L/text_matcher.py; r2:tests/test_text_matcher.py.
- [ ] **G08 CrossHair Recipe** (after: G06)
  - Satisfies: R-LIB-071; Spec: lib: The Gate (step 6).
  - Create: recipes `check-crosshair [PATH ...]` (`uv run --with crosshair-tool crosshair check`; with no PATH it checks only the modules changed since the merge base with the target branch, and the whole library when no base is found), added to the `check-contracts` recipe, and `check-crosshair-all` (every shipped `scripts` folder), run nightly by `.github/workflows/crosshair-nightly.yml`, which blocks no pull request; `scripts/select_crosshair_paths.py`; fixture `tests/scripts/fixtures/broken_contract.py`.
  - Red: `tests/scripts/test_crosshair_recipe.py::test_fixture_with_broken_postcondition_fails_the_recipe`; `tests/scripts/test_crosshair_selection.py`.
  - Gate: the standard gate on `tests/scripts/test_crosshair_recipe.py`; Reuse: new.

Hold point: start wave 7 units only when every wave 6 unit they follow has passed its gate and review.

### Wave 7

These 7 units run at the same time: L04, L09, L10, L12, L16, L18, H01.

- [ ] **L04 YAML Writer and Round Trip** (after: L03)
  - Satisfies: R-LIB-050, R-LIB-054; Spec: lib: YAML Lite and Schema Lite (Round trip); Tool Header.
  - Create: `LIB/yaml_subset.py` (`dump`, `CommentedMap`, `CommentedSeq`, comment and key-order preservation); `LIB/yaml_header.py` (`Tool`, `stamp`, the one place that builds the header comment) and `dump_file` in `LIB/yaml_subset.py`, which takes the `Tool` and writes through `stamp`; `tests/lib/test_yaml_header.py`; step module `tests/lib/steps/l04.py`.
  - Red: `tests/lib/test_yaml_subset.py::test_unchanged_document_dumps_byte_identical` and `tests/lib/test_yaml_header.py::test_stamp_adds_the_comment_once_and_keeps_the_rest`.
  - Gate: the standard gate on `tests/lib/test_yaml_subset.py` and `tests/lib/test_yaml_header.py`, which cover a new file, a file that lacks the comment, a repeat write that adds no second copy, a comment naming another tool, CRLF, and preserved content; Reuse: r2:L/yaml_subset.py; r2:tests/test_yaml_subset.py; the dotagents `skills/_lib/yaml_lite/header.py` and `.ci_scripts/test_yaml_tool_header.py` (read only, for wording).
- [ ] **L09 File Envelope and Old-Format Refusal** (after: F01, F02, L03, L05, L07)
  - Satisfies: R-LIB-010, R-LIB-011, R-LIB-041; Spec: lib: File Envelope; Tool-Maintained File Repair (old-format refusal).
  - Create: `LIB/file_kinds.py`, `LIB/file_check.py` (`read_header`), `LIB/envelope.py`; the index `agent-fleet-lib/assets/schemas.yaml` and the generated schemas already exist and are only read; step module `tests/lib/steps/l09.py`.
  - Red: `tests/lib/test_envelope.py::test_lower_schema_header_is_old_format_exit_11`.
  - Gate: the standard gate on `tests/lib/test_envelope.py`; Reuse: r2:L/envelope.py, file_check.py, file_kinds.py; r2:tests/test_envelope.py.
- [ ] **L10 Ids, Counters, and Addresses** (after: F02, L07)
  - Satisfies: R-LIB-013, R-LIB-014, R-LIB-015; Spec: lib: File Envelope (Addresses, Counters, kind and type).
  - Create: `LIB/address.py`, `LIB/ids.py` (hex counter in digit pairs, citation split at the last colon); `tests/lib/test_kind_type_guard.py`; step module `tests/lib/steps/l10.py`.
  - Red: `tests/lib/test_ids.py::test_counter_widens_after_ff_and_is_never_reused`.
  - Gate: the standard gate on `tests/lib/test_ids.py`; Reuse: r2:L/address.py; r2:L/records.py (id helpers); ids module new.
- [ ] **L12 Input Repair Steps** (after: F04, F06, L07, L02)
  - Satisfies: R-LIB-031, R-LIB-032, R-LIB-034, R-LIB-066; Spec: lib: Tolerant Input (steps, close match, free text and times); One Call per Action.
  - Create: `LIB/input_repair.py`; step module `tests/lib/steps/l12.py`.
  - Red: `tests/lib/test_input_repair.py::test_close_match_applies_only_when_one_candidate_is_one_edit_away`.
  - Gate: the standard gate on `tests/lib/test_input_repair.py`; Reuse: r2:L/input_repair.py; r2:tests/test_input_repair.py.
- [ ] **L16 State Machine Core** (after: F06, L01, L07)
  - Satisfies: R-LIB-060, R-LIB-063, R-LIB-065; Spec: lib: State Machines (automatic state effects, table form).
  - Create: `LIB/machine.py`; extends `tests/lib/test_published_tables.py` to parse `Machine:` items; step module `tests/lib/steps/l16.py`.
  - Red: `tests/lib/test_machine.py::test_transition_outside_allowed_set_is_refused_with_sorted_allowed`.
  - Gate: the standard gate on `tests/lib/test_machine.py`; Reuse: r2:L/machine.py, machine_tables.py; r2:tests/test_machine.py, test_published_tables.py.
- [ ] **L18 Skill Loader** (after: F01, G04, L07)
  - Satisfies: R-LIB-002; Spec: lib: Repository and Loading.
  - Create: `LIB/skill_loader.py` (`require_skill`); step module `tests/lib/steps/l18.py`.
  - Red: `tests/lib/test_skill_loader.py::test_missing_sibling_exits_13_with_skill_missing`.
  - Gate: the standard gate on `tests/lib/test_skill_loader.py`; Reuse: r2:L/skill_loader.py; r2:tests/test_skill_loader.py.
- [ ] **H01 Profiles and Captured Fixtures** (after: F07, G05, L07)
  - Satisfies: R-SEND-004; Spec: herdr: Checks (frame detection, fixtures).
  - Create: `herdr/assets/tui-profiles.json` (owner ruling Q-PROFILE-FILE: the spec's name), `HRD/profiles.py`, fixtures under `tests/herdr/fixtures/`; `herdr/references/safe-send.md` is not edited, because it already states the pasted-rule gap, and only a test reads it; step module `tests/herdr/steps/h01.py`.
  - Red: `tests/herdr/test_profiles.py::test_every_profile_is_pinned_by_a_captured_fixture`.
  - Gate: the standard gate on `tests/herdr/test_profiles.py`; Reuse: r2:H/profiles.py; r2:skills/herdr/assets/tui-profiles.yaml (convert to JSON); r2:tests/herdr/fixtures/* (49 captures); r2:tests/herdr/test_profiles.py.

Hold point: start wave 8 units only when every wave 7 unit they follow has passed its gate and review.

### Wave 8

These 7 units run at the same time: L06, L08, L11, L13, L22, H02, L23.

- [ ] **L06 Locks and Atomic Writes** (after: F05, L04)
  - Satisfies: R-LIB-053; Spec: lib: Locked Writes.
  - Create: `LIB/locked_file.py` (`locked`, lock states), `LIB/fileio.py` (`write_text_atomic`), last-good copy in `dump_checked`, which takes the `Tool` and writes through `yaml_header.stamp`, so the copy carries the comment; step module `tests/lib/steps/l06.py`.
  - Carry-over from L09: `envelope.save` (front-matter kinds), `envelope.update` (its front-matter and YAML writes), and `envelope.save_records` write with `write_text` or `dump_file`; switch each to `write_text_atomic`.
  - Red: `tests/lib/test_locked_file.py::test_second_writer_times_out_with_lock_timeout_and_changes_nothing`.
  - Gate: the standard gate on `tests/lib/test_locked_file.py`; Reuse: r2:L/locked_file.py, fileio.py (no r2 lock tests: new).
- [ ] **L08 Emit and Long Output** (after: F03, L04, L07)
  - Satisfies: R-LIB-020, R-LIB-023; Spec: lib: Output (document, long output).
  - Create: `LIB/output.py` (`emit`), `LIB/long_output.py`, `LIB/single_line.py`; step module `tests/lib/steps/l08.py`.
  - Red: `tests/lib/test_long_output.py::test_document_over_200_lines_is_saved_and_announced_as_a_record`.
  - Gate: the standard gate on `tests/lib/test_long_output.py`; Reuse: r2:L/output.py, long_output.py, single_line.py; r2:tests/test_output.py, test_long_output.py, test_single_line.py.
- [ ] **L11 Derived Values and Caller** (after: F06, L10, G05)
  - Satisfies: R-LIB-067; Spec: lib: Derived Values.
  - Create: `LIB/identity.py` (`caller`, `resolve`), `LIB/caller.py`; step module `tests/lib/steps/l11.py`.
  - Red: `tests/lib/test_identity.py::test_conflicting_caller_sources_refuse_naming_each_source`.
  - Gate: the standard gate on `tests/lib/test_identity.py`; Reuse: r2:L/identity.py, caller.py; r2:tests/test_identity.py.
- [ ] **L13 Tolerant Parser Rewrite** (after: F04, L12)
  - Satisfies: R-LIB-030; Spec: lib: Tolerant Input (Argument rewrite).
  - Create: `LIB/tolerant_cli.py` (`TolerantParser`, position-independent switches, no prefix expansion); step module `tests/lib/steps/l13.py`.
  - Red: `tests/lib/test_tolerant_cli.py::test_switch_relocates_to_the_level_that_declares_it`.
  - Gate: the standard gate on `tests/lib/test_tolerant_cli.py`; Reuse: r2:L/tolerant_cli.py; r2:tests/test_tolerant_cli.py.
- [ ] **L22 Seat State** (after: L16)
  - Satisfies: R-LIB-061; Spec: lib: State Machines (Seat state).
  - Create: `LIB/seat_state.py` (`SEAT_STATE`, `normalize`); step module `tests/lib/steps/l22.py`.
  - Red: `tests/lib/test_seat_state.py::test_ready_watcher_with_in_progress_task_is_blocked_idle_with_work`.
  - Gate: the standard gate on `tests/lib/test_seat_state.py`; Reuse: r2:L/seat_state.py; r2:tests/test_seat_state.py.
- [ ] **H02 Frame and Input Box Detection** (after: H01)
  - Satisfies: R-SEND-001, R-SEND-002, R-SEND-003, R-SEND-019; Spec: herdr: Checks.
  - Create: `HRD/detect.py`; step module `tests/herdr/steps/h02.py`.
  - Red: `tests/herdr/test_detect.py::test_top_rule_wider_than_bottom_rule_is_no_input_frame`.
  - Gate: the standard gate on `tests/herdr/test_detect.py`; Reuse: r2:H/detect.py; r2:tests/herdr/test_detect.py.
- [ ] **L23 Schema Drift Guard** (after: L09)
  - Satisfies: R-LIB-070; Spec: lib: File Envelope (generated schemas); The Gate (step 6).
  - Create: test only: no production change, because `scripts/check_contracts.py` and `just check-contracts` already exist; the test runs the check over a copy of a schema edited by hand.
  - Red: `tests/scripts/test_check_contracts.py::test_hand_edited_schema_fails_just_check_contracts` (a characterization test of the existing check; show its red by running it against a copy of the check with the comparison removed).
  - Gate: the standard gate on `tests/scripts/test_check_contracts.py`; Reuse: existing `scripts/check_contracts.py`, `scripts/gen_schemas.py`.

Hold point: start wave 9 units only when every wave 8 unit they follow has passed its gate and review.

### Wave 9

These 9 units run at the same time: L20, L21, L15, L17, H03, D01, W01, T01, A01.

- [ ] **L20 Listing Helpers** (after: F03, L08)
  - Satisfies: R-LIB-023; Spec: lib: Output (listing helper set).
  - Create: `LIB/check_report.py` (`cap`, `triage`, `summary`, `--all`); step module `tests/lib/steps/l20.py`.
  - Red: `tests/lib/test_check_report.py::test_cap_shows_first_twenty_and_reports_left_out_with_rerun`.
  - Gate: the standard gate on `tests/lib/test_check_report.py`; Reuse: r2:L/check_report.py; r2:tests/test_check_report.py.
- [ ] **L21 Switch Aliases and Usage Errors** (after: L13)
  - Satisfies: R-LIB-033, R-LIB-036; Spec: lib: Tolerant Input (Switch aliases, usage errors).
  - Create: `LIB/tolerant_cli.py` (alias table, did-you-mean), `agent-fleet-lib/assets/aliases.yaml`; step module `tests/lib/steps/l21.py`.
  - Red: `tests/lib/test_tolerant_cli.py::test_alias_matching_two_switches_is_refused_as_ambiguous`.
  - Gate: the standard gate on `tests/lib/test_tolerant_cli.py`; Reuse: r2:L/tolerant_cli.py; r2:assets/aliases.yaml.
- [ ] **L15 File Repair** (after: F05, L06, L09, L02)
  - Satisfies: R-LIB-040; Spec: lib: Tool-Maintained File Repair.
  - Create: `LIB/file_repair.py` (`load_repaired`, `editing`, `save_copy`), `LIB/repair_copy.py`; step module `tests/lib/steps/l15.py`.
  - Red: `tests/lib/test_file_repair.py::test_differing_duplicate_keys_fail_without_writing`.
  - Gate: the standard gate on `tests/lib/test_file_repair.py`; Reuse: r2:L/file_repair.py, repair_copy.py.
- [ ] **L17 Live Configuration** (after: F06, L06, L09, L07)
  - Satisfies: R-LIB-064; Spec: lib: Live Configuration.
  - Create: `LIB/live_config.py` (check mtime and size before an action, one generation, last good kept); step module `tests/lib/steps/l17.py`.
  - Red: `tests/lib/test_live_config.py::test_invalid_edit_keeps_last_good_generation_and_reports_degraded`.
  - Gate: the standard gate on `tests/lib/test_live_config.py`; Reuse: partial: r2:F/daemon_policy.py (reload logic).
- [ ] **H03 Targets, Senders, and Header** (after: F07, F08, L10, L11, G05)
  - Satisfies: R-SEND-010, R-SEND-011, R-SEND-018, R-SEND-021, R-SEND-024, R-SEND-032 to R-SEND-035; Spec: herdr: Sender and Header (one slash command per send; shell commands, `--shell`, the host-shell note); Profile Fields for Sending (`shell_prefixes`, `literal_escapes`); Tiers (--kind).
  - Create: `HRD/target.py`, `HRD/targets.py`, `HRD/senders.py`, `HRD/message.py`; appended rows `shell_not_supported` and `shell_not_one_line` in `agent-fleet-lib/assets/error-codes.yaml` (owned by L07) with their `STATED` entries in `LIB/errors.py`; step module `tests/herdr/steps/h03.py`.
  - Red: `tests/herdr/test_senders.py::test_reserved_sender_name_is_refused_ignoring_case` and `tests/herdr/test_senders.py::test_a_slash_command_is_sent_alone_and_two_commands_are_two_sends`.
  - Gate: the standard gate on `tests/herdr/test_senders.py`; Reuse: r2:H/target.py, targets.py, senders.py, message.py; r2:tests/herdr/test_senders.py, test_target.py, test_targets.py, test_message.py.
- [ ] **D01 Decision Log Store and Caller** (after: F09, L04, L06, L09, L11)
  - Satisfies: R-DL-001, R-DL-002; Spec: decision-log: Storage.
  - Create: `DLG/store.py`, `DLG/session.py`; step module `tests/decision_log/steps/d01.py`.
  - Red: `tests/decision_log/test_store.py::test_default_path_search_order_prefers_fleet_log_then_xdg_data`.
  - Gate: the standard gate on `tests/decision_log/test_store.py`; Reuse: r2:D/store.py, session.py; r2:tests/decision_log/test_store.py.
- [ ] **W01 Work Log Root and Time Zone** (after: F10, L02, L04, L06, L09)
  - Satisfies: R-WL-004; Spec: work-log: Time Zone; Storage.
  - Create: `WLG/zones.py`, `WLG/cldr.py`, `WLG/refresh.py`, `work-log/assets/timezone-codes.yaml`, `work-log/scripts/refresh_timezone_codes.py`, root file in `WLG/store.py`; step module `tests/work_log/steps/w01.py`.
  - Red: `tests/work_log/test_work_log_zones.py::test_root_zone_is_stored_and_never_follows_the_host`.
  - Gate: the standard gate on `tests/work_log/test_work_log_zones.py`; Reuse: r2:W/zones.py, cldr.py, refresh.py, store.py; r2:skills/work-log/assets/timezone-codes.yaml; r2:tests/test_work_log_zones.py, test_work_log_store.py.
- [ ] **T01 Task File, Init, and Validation** (after: F11, L04, L06, L09)
  - Satisfies: R-TASK-003, R-TASK-004; Spec: task-management: File and Validation.
  - Create: `TSK/models.py`, `TSK/store.py`, `TSK/session.py`, `TSK/problems.py`; step module `tests/task_management/steps/t01.py`.
  - Red: `tests/task_management/test_todos_files.py::test_init_does_not_overwrite_and_missing_file_is_named`.
  - Gate: the standard gate on `tests/task_management/test_todos_files.py`; Reuse: r2:T/models.py, store.py, session.py, problems.py; r2:tests/test_todos_files.py, test_todos_schema.py.
- [ ] **A01 Configuration Folder, Fleets File, and Paths** (after: F13, L09, L06, L11)
  - Satisfies: R-CFG-001, R-CFG-026, R-CFG-027, R-CFG-028, R-CFG-029, R-CFG-030, R-CFG-034; Spec: fleet-config: Configuration Folder; File Format; Fleet Workspaces (the `workspaces` key and the label resolver).
  - Create: `LIB/fleet_config.py` (folders, `fleets.yaml`, `paths` block, `host_load` block, `workspaces` key, and the shared `resolve_labels` resolver, with the `workspaces` field added to `contracts/fleet_config.py` and its schema regenerated), `AFS/state_paths.py`; step module `tests/agent_fleet/steps/a01.py`.
  - Red: `tests/lib/test_fleet_config.py::test_fleets_yaml_points_to_fleet_folder_and_holds_nothing_else` and `tests/lib/test_fleet_config.py::test_workspaces_key_takes_one_label_or_a_list_and_defaults_to_the_fleet_name`.
  - Gate: the standard gate on `tests/lib/test_fleet_config.py`; Reuse: r2:L/fleet_config.py; r2:F/state_paths.py; r2:tests/test_fleet_config.py.

Hold point: start wave 10 units only when every wave 9 unit they follow has passed its gate and review.

### Wave 10

These 8 units run at the same time: L14, H04, D02, W02, T02, A02, M01, X01.

- [ ] **L14 Command Input** (after: F04, L21, L08)
  - Satisfies: R-LIB-035; Spec: lib: Command Input.
  - Create: `LIB/command_input.py` (`run_with_input`); step module `tests/lib/steps/l14.py`.
  - Red: `tests/lib/test_command_input.py::test_batch_stops_at_first_failure_and_skips_the_rest`.
  - Gate: the standard gate on `tests/lib/test_command_input.py`; Reuse: r2:F/cli_run.py; r2:L/tolerant_cli.py.
- [ ] **H04 Send Tiers** (after: H02, H03)
  - Satisfies: R-SEND-005, R-SEND-023, R-SEND-028 to R-SEND-031; Spec: herdr: Tiers; Post-Send Check; Read-Back and Paste; Profile Fields for Sending (`delivery`, `box_rows`, `clear_key`).
  - Create: `HRD/sending.py`, `HRD/context.py`, `HRD/runner.py`, `HRD/readback.py` (read-back compare, clear key, `not_sent`), `HRD/paste.py` (bracketed paste, pieces under 128 KB, end-mark removal repeated until none is left); appended rows `readback_failed` and `readback_mismatch` in `agent-fleet-lib/assets/error-codes.yaml` (owned by L07) with their `STATED` entries in `LIB/errors.py`; the profile fields in `herdr/assets/tui-profiles.json`; step module `tests/herdr/steps/h04.py`.
  - Red: `tests/herdr/test_sending.py::test_tier_two_runs_only_after_a_tier_one_profile_refusal`, `tests/herdr/test_readback.py::test_incomplete_readback_presses_no_enter_clears_the_box_and_reports_not_sent`, and `tests/herdr/test_paste.py::test_long_text_goes_in_pieces_inside_one_bracket_pair`.
  - Gate: the standard gate on `tests/herdr/test_sending.py`; Reuse: r2:H/sending.py, context.py, runner.py; r2:tests/herdr/test_sending.py, test_runner_context.py.
- [ ] **D02 Card Model and Add** (after: D01, L10)
  - Satisfies: R-DL-003, R-DL-004; Spec: decision-log: Card.
  - Create: `DLG/cards.py`, `DLG/opening.py`, `DLG/options.py`; step module `tests/decision_log/steps/d02.py`.
  - Red: `tests/decision_log/test_opening.py::test_add_decision_stores_hex_id_options_and_no_silent_default`.
  - Gate: the standard gate on `tests/decision_log/test_opening.py`; Reuse: r2:D/cards.py, opening.py, options.py; r2:tests/decision_log/test_opening.py.
- [ ] **W02 Day Files and Entries** (after: W01, L10)
  - Satisfies: R-WL-002, R-WL-005, R-WL-006; Spec: work-log: Storage; Entry.
  - Create: `WLG/days.py`, `WLG/entries.py`; step module `tests/work_log/steps/w02.py`.
  - Red: `tests/work_log/test_work_log_days.py::test_entry_ids_restart_each_day_and_cite_as_date_code_id`.
  - Gate: the standard gate on `tests/work_log/test_work_log_days.py`; Reuse: r2:W/days.py, entries.py; r2:tests/test_work_log_days.py.
- [ ] **T02 Task Ids and Structure** (after: T01, L10)
  - Satisfies: R-TASK-005, R-TASK-006, R-TASK-022, R-TASK-024; Spec: task-management: IDs and Structure.
  - Create: `TSK/edit.py`, `TSK/vocabulary.py`; step module `tests/task_management/steps/t02.py`.
  - Red: `tests/task_management/test_todos_ids.py::test_subtask_ids_are_flat_and_drawn_from_one_counter` and `tests/task_management/test_todos_ids.py::test_id_given_with_add_id_or_new_id_is_cut_after_its_fifth_word_with_a_note`.
  - Gate: the standard gate on `tests/task_management/test_todos_ids.py`; Reuse: r2:T/edit.py, vocabulary.py; r2:tests/test_todos_commands.py.
- [ ] **A02 Configuration Schema, Selection, and Names** (after: A01)
  - Satisfies: R-CFG-002, R-CFG-004, R-CFG-005, R-CFG-006; Spec: fleet-config: Configuration Schema; Names, Paths, and Discovery.
  - Create: `LIB/fleet_config.py` (validation, precedence, discovery, case-collision refusal); step module `tests/agent_fleet/steps/a02.py`.
  - Red: `tests/lib/test_fleet_config.py::test_unknown_key_is_refused_before_any_use`.
  - Gate: the standard gate on `tests/lib/test_fleet_config.py`; Reuse: r2:L/fleet_config.py.
- [ ] **M01 Policy Schema and Policy Tool** (after: F15, L05, L09, L15, A01)
  - Satisfies: R-MON-001, R-MON-002, R-MON-048; Spec: fleet-monitor: Daemon and Policy; Policy Format; Captain Workspaces (list keys).
  - Create: `AFS/policy_cli.py`, `AFS/policy_edit.py`, `AFS/policy_schema.py`, `AFS/policy_check.py`, `agent-fleet/scripts/fleet_monitor_policy.py`, with the list-valued captain keys in `contracts/policy.py` and its schema regenerated, a single string read as a list of one, and a comma-separated `set` value; step module `tests/agent_fleet/steps/m01.py`.
  - Red: `tests/agent_fleet/test_policy_cli.py::test_unset_of_an_absent_key_changes_nothing_and_succeeds` and `tests/agent_fleet/test_policy_cli.py::test_a_single_worker_workspace_string_loads_as_a_list_of_one_and_the_file_is_not_rewritten`.
  - Gate: the standard gate on `tests/agent_fleet/test_policy_cli.py`; Reuse: r2:F/policy_*.py; r2:skills/agent-fleet/references/policy-schema.yaml; r2:tests/agent_fleet/test_policy_cli.py.
- [ ] **X01 Meta Configuration, Tool, and Inventory** (after: F21, A01)
  - Satisfies: R-META-001, R-META-002, R-META-003; Spec: meta-repos: Fleet and Configuration; Meta Tool; Inventory.
  - Create: `AFS/meta_cli.py`, `AFS/meta_inventory.py`, `agent-fleet/scripts/fleet_meta.py`; step module `tests/agent_fleet/steps/x01.py`.
  - Red: `tests/agent_fleet/test_meta_inventory.py::test_inventory_comes_from_the_submodules`.
  - Gate: the standard gate on `tests/agent_fleet/test_meta_inventory.py`; Reuse: r2:F/meta_cli.py, meta_inventory.py; r2:tests/agent_fleet/test_meta_inventory.py, test_meta_tool.py.

Hold point: start wave 11 units only when every wave 10 unit they follow has passed its gate and review.

### Wave 11

These 14 units run at the same time: H05, H06, D03, W03, T03, T06, A03, A05, M02, M03, M26, B01, X02, X03.

- [ ] **H05 Steering** (after: H04)
  - Satisfies: R-SEND-006, R-SEND-007; Spec: herdr: Steering.
  - Create: `HRD/steer.py`; step module `tests/herdr/steps/h05.py`.
  - Red: `tests/herdr/test_steer.py::test_second_enter_only_when_confirmed_and_queued_followup_refuses`.
  - Gate: the standard gate on `tests/herdr/test_steer.py`; Reuse: r2:H/steer.py; r2:tests/herdr/test_steer.py.
- [ ] **H06 Send Outcomes and Output** (after: H04, L01, L16)
  - Satisfies: R-SEND-013, R-SEND-014, R-SEND-022; Spec: herdr: Send Outcomes.
  - Create: `HRD/outcomes.py` (`SEND_OUTCOME`), one JSON line by default and `--yaml` on request; step module `tests/herdr/steps/h06.py`.
  - Red: `tests/herdr/test_outcomes.py::test_dead_message_is_not_a_target_error_and_says_whether_delivery_was_attempted`.
  - Gate: the standard gate on `tests/herdr/test_outcomes.py`; Reuse: r2:H/outcomes.py; r2:tests/herdr/test_outcomes.py.
- [ ] **D03 Card Status Machine and Lifecycle** (after: D02, L16)
  - Satisfies: R-DL-006, R-DL-008; Spec: decision-log: Card Status; Commands (close, set-status).
  - Create: `DLG/states.py` (`CARD`), `DLG/lifecycle.py` (close, set-status, defer, archive as a dated field); step module `tests/decision_log/steps/d03.py`.
  - Red: `tests/decision_log/test_lifecycle.py::test_answered_card_cannot_be_answered_again_transition_refused`.
  - Gate: the standard gate on `tests/decision_log/test_lifecycle.py`; Reuse: r2:D/states.py, lifecycle.py; r2:tests/decision_log/test_lifecycle.py.
- [ ] **W03 Add, Append, and Show** (after: W02)
  - Satisfies: R-WL-001, R-WL-003, R-WL-007; Spec: work-log: Commands; Purpose and Fleet Use.
  - Create: `WLG/commands.py` (add, append, show), `WLG/refs.py`, `WLG/host.py`, `WLG/place.py`; step module `tests/work_log/steps/w03.py`.
  - Red: `tests/work_log/test_work_log_commands.py::test_append_never_rewrites_text_and_unforced_delete_is_refused`.
  - Gate: the standard gate on `tests/work_log/test_work_log_commands.py`; Reuse: r2:W/commands.py, refs.py, host.py, place.py; r2:tests/test_work_log_commands.py.
- [ ] **T03 Field Edits** (after: T02, F11)
  - Satisfies: R-TASK-007, R-TASK-008, R-TASK-017, R-TASK-020; Spec: task-management: Updating Fields.
  - Create: `TSK/fields.py`, `TSK/assignee.py`, `TSK/when.py`; step module `tests/task_management/steps/t03.py`.
  - Red: `tests/task_management/test_todos_fields.py::test_description_append_adds_blank_line_and_refuses_with_description`.
  - Gate: the standard gate on `tests/task_management/test_todos_fields.py`; Reuse: r2:T/fields.py, assignee.py, when.py.
- [ ] **T06 Task References** (after: T02, L01)
  - Satisfies: R-TASK-013; Spec: task-management: Refs.
  - Create: `TSK/refs.py`; step module `tests/task_management/steps/t06.py`.
  - Red: `tests/task_management/test_todos_refs.py::test_unknown_ref_type_is_refused_with_unknown_ref_type`.
  - Gate: the standard gate on `tests/task_management/test_todos_refs.py`; Reuse: r2:T/refs.py; r2:tests/test_todos_refs.py.
- [ ] **A03 Agent Folders, Lanes, and Inboxes** (after: A02)
  - Satisfies: R-CFG-003, R-CFG-007, R-CFG-008, R-CFG-009, R-CFG-023, R-CFG-025; Spec: fleet-config: Agent Folders and Lanes; Inboxes.
  - Create: `AFS/entries.py`, `AFS/inbox.py` (the one inbox helper), `AFS/entry_cli.py`; step module `tests/agent_fleet/steps/a03.py`.
  - Red: `tests/agent_fleet/test_entries.py::test_lane_conversion_with_add_creates_peers_and_leaves_shared_agents_md_and_repeat_changes_nothing`.
  - Gate: the standard gate on `tests/agent_fleet/test_entries.py`; Reuse: r2:F/entries.py, inbox.py, entry_cli.py; r2:tests/agent_fleet/test_entries.py, test_inbox.py.
- [ ] **A05 Harness Definitions and Generated Commands** (after: F14, A02)
  - Satisfies: R-CFG-012, R-CFG-013, R-CFG-022, R-CFG-024, R-CFG-031, R-CFG-032, R-CFG-033; Spec: fleet-config: Harness Definitions; Generated Commands and Harness Definitions.
  - Create: `agent-fleet/assets/agent-harnesses.yaml` (data only, with `model_command` and `effort_command` for pi and grok and the two fields with their patterns in `contracts/agent_harnesses.py`, schema regenerated), `AFS/tuis.py`, `AFS/seat_ports.py` (read-only subagent reader); step module `tests/agent_fleet/steps/a05.py`.
  - Red: `tests/agent_fleet/test_harnesses.py::test_launch_command_is_generated_from_entry_and_harness_never_stored` and `tests/agent_fleet/test_harnesses.py::test_model_command_without_a_leading_slash_or_its_placeholder_is_refused`.
  - Gate: the standard gate on `tests/agent_fleet/test_harnesses.py`; Reuse: r2:skills/agent-fleet/references/agent-tuis.yaml (reshape to the harness contract); r2:F/tuis.py, seat_ports.py; r2:tests/agent_fleet/test_tuis_roles.py, test_seat_ports.py.
- [ ] **M02 Hot Reload** (after: M01, L17)
  - Satisfies: R-MON-027; Spec: fleet-monitor: Hot Reload.
  - Create: `AFS/daemon_policy.py`; step module `tests/agent_fleet/steps/m02.py`.
  - Red: `tests/agent_fleet/test_daemon_loop.py::test_invalid_policy_edit_keeps_last_good_and_restart_only_key_is_reported_pending`.
  - Gate: the standard gate on `tests/agent_fleet/test_daemon_loop.py`; Reuse: r2:F/daemon_policy.py.
- [ ] **M03 Monitor State** (after: M01, L09, L06, L16)
  - Satisfies: R-MON-021, R-MON-022; Spec: fleet-monitor: Monitor State.
  - Create: `AFS/monitor_state.py`, `AFS/owned_state.py`, `AFS/state_access.py`; step module `tests/agent_fleet/steps/m03.py`.
  - Red: `tests/agent_fleet/test_monitor_state.py::test_each_state_key_has_one_owner`.
  - Gate: the standard gate on `tests/agent_fleet/test_monitor_state.py`; Reuse: r2:F/monitor_state.py, owned_state.py, state_access.py; r2:tests/agent_fleet/test_monitor_state.py.
- [ ] **B01 Pools in Policy** (after: F18, M01)
  - Satisfies: R-BUD-001, R-BUD-002, R-BUD-003; Spec: fleet-budget: Tool and Files; Pools in Policy.
  - Create: `AFS/budget_policy.py`, `AFS/budget_pool.py`, `AFS/budget_cli.py` (skeleton), `agent-fleet/scripts/fleet_budget.py`; step module `tests/agent_fleet/steps/b01.py`.
  - Red: `tests/agent_fleet/test_budget_pool.py::test_coordination_only_is_derived_from_the_members`.
  - Gate: the standard gate on `tests/agent_fleet/test_budget_pool.py`; Reuse: r2:F/budget_policy.py, budget_pool.py, budget_cli.py; r2:skills/agent-fleet/scripts/fleet_budget.py; r2:tests/agent_fleet/test_budget_pool.py, test_budget_policy.py.
- [ ] **X02 Landing, Pin, and Gate Evidence** (after: X01)
  - Satisfies: R-META-004, R-META-005, R-META-006, R-META-007, R-META-008; Spec: meta-repos: Landing and Pin Order; Pin Tool; Gate Evidence.
  - Create: `AFS/meta_pin.py`, `AFS/meta_evidence.py`, `AFS/meta_board.py`, `AFS/git_run.py`; step module `tests/agent_fleet/steps/x02.py`.
  - Red: `tests/agent_fleet/test_meta_pin.py::test_pin_is_refused_without_gate_evidence_for_exactly_the_pinned_commit`.
  - Gate: the standard gate on `tests/agent_fleet/test_meta_pin.py`; Reuse: r2:F/meta_pin.py, meta_evidence.py, meta_board.py, git_run.py; r2:tests/agent_fleet/test_meta_pin.py, test_git_run.py.
- [ ] **X03 Meta Checks, Layout, and Hygiene** (after: X01)
  - Satisfies: R-META-009, R-META-010, R-META-013, R-META-015, R-META-016; Spec: meta-repos: Checks on Worktrees; Worktree Layout; Hygiene Checks; Meta Repository Needs.
  - Create: `AFS/meta_check.py`, `AFS/meta_findings.py`, `AFS/meta_worktree.py`, `AFS/meta_hygiene.py`, `agent-fleet/scripts/meta_check_template.py`; step module `tests/agent_fleet/steps/x03.py`.
  - Red: `tests/agent_fleet/test_meta_check.py::test_check_command_runs_without_a_shell_within_a_time_limit_and_does_not_stop_the_run`.
  - Gate: the standard gate on `tests/agent_fleet/test_meta_check.py`; Reuse: r2:F/meta_check.py, meta_findings.py, meta_worktree.py, meta_hygiene.py; r2:tests/agent_fleet/test_meta_check.py.
- [ ] **M26 Captain Workspace Sets** (after: F15, M01, A01, G05)
  - Satisfies: R-MON-049, R-MON-050, R-MON-051, R-MON-052; Spec: fleet-monitor: Captain Workspaces; fleet-config: Fleet Workspaces (label resolver).
  - Create: `AFS/captain_spaces.py` (each captain's worker workspace set from ids and resolved labels, the claimed-workspace and duplicate-captain-name conflicts, the missing-label and unreadable-list notes), the warning codes `workspace_label_missing`, `worker_workspace_label_missing`, and `workspace_list_unreadable`, the error codes `worker_workspace_claimed` and `captain_name_duplicate`, and the tick-line detail keys `workspaces` and `captains` appended to the closed lists; step module `tests/agent_fleet/steps/m26.py`.
  - Red: `tests/agent_fleet/test_captain_spaces.py::test_a_workspace_two_captains_claim_is_an_error_for_those_captains_only`.
  - Gate: the standard gate on `tests/agent_fleet/test_captain_spaces.py`; Reuse: new; r2:F/herdr_watch.py for the workspace listing shape.

Hold point: start wave 12 units only when every wave 11 unit they follow has passed its gate and review.

### Wave 12

These 14 units run at the same time: H07, H08, H09, H14, D04, D07, W04, T04, T07, A04, A10, M17, B02, B10.

- [ ] **H07 Post-Send Check** (after: H06, L22)
  - Satisfies: R-SEND-023; Spec: herdr: Post-Send Check.
  - Create: `HRD/sending.py` (one re-read after the send), outcome `unconfirmed`; step module `tests/herdr/steps/h07.py`.
  - Red: `tests/herdr/test_sending.py::test_open_prompt_after_send_reports_unconfirmed_and_never_resends`.
  - Gate: the standard gate on `tests/herdr/test_sending.py`; Reuse: new; r2:H/sending.py as base.
- [ ] **H08 Long Messages** (after: H06, A03)
  - Satisfies: R-SEND-012; Spec: herdr: Sender and Header (long message).
  - Create: `HRD/long_message.py`, `HRD/handoff.py`; step module `tests/herdr/steps/h08.py`.
  - Red: `tests/herdr/test_long_message.py::test_long_message_goes_to_recipients_verified_home_inbox_with_a_pointer`.
  - Gate: the standard gate on `tests/herdr/test_long_message.py`; Reuse: r2:H/long_message.py, handoff.py; r2:tests/herdr/test_long_message.py, test_handoff.py.
- [ ] **H09 Saved Message Store and Machine** (after: F08, L09, L06, L16, H06)
  - Satisfies: R-SEND-015, R-SEND-017; Spec: herdr: Saved Message.
  - Create: `HRD/pending.py` (`SAVED_MESSAGE`, NDJSON store); `herdr/assets/saved-message-schema.yaml` already exists and is not regenerated; step module `tests/herdr/steps/h09.py`.
  - Red: `tests/herdr/test_pending.py::test_claim_older_than_60_seconds_becomes_interrupted_during_send`.
  - Gate: the standard gate on `tests/herdr/test_pending.py`; Reuse: r2:H/pending.py; r2:tests/herdr/test_pending.py.
- [ ] **D04 Answer and Revise** (after: D03)
  - Satisfies: R-DL-012, R-DL-008; Spec: decision-log: Card Status (answer --revise); Commands (answer).
  - Create: `DLG/answering.py` (`revisions` list); step module `tests/decision_log/steps/d04.py`.
  - Red: `tests/decision_log/test_answering.py::test_revise_keeps_replaced_values_in_revisions_and_status_and_ruling_id`.
  - Gate: the standard gate on `tests/decision_log/test_answering.py`; Reuse: shipped:decision-log/scripts/decision_log_lib/answers.py and store.py (`revisions` already present); r2:D/answering.py; r2:tests/decision_log/test_answering.py.
- [ ] **D07 Check and Overdue** (after: D03, L02)
  - Satisfies: R-DL-007; Spec: decision-log: Card Status (check).
  - Create: `DLG/checks.py`, `DLG/when.py`; step module `tests/decision_log/steps/d07.py`.
  - Red: `tests/decision_log/test_edges.py::test_check_flags_overdue_deferred_card_and_refuses_backdated_card`.
  - Gate: the standard gate on `tests/decision_log/test_edges.py`; Reuse: r2:D/checks.py, when.py; r2:tests/decision_log/test_edges.py.
- [ ] **W04 List, Search, Export, and Zone Notes** (after: W03, L19, L20)
  - Satisfies: R-WL-007, R-WL-008, R-WL-011; Spec: work-log: Commands; Time Zone.
  - Create: `WLG/commands.py` (list), `WLG/export.py`; step module `tests/work_log/steps/w04.py`.
  - Scenario: W04 makes pass "Export with a search holds only the matching entries" (`features/work_log/work_log.feature`, R-WL-008), in its step module.
  - Red: `tests/work_log/test_work_log_commands.py::test_list_states_log_zone_and_converts_time_only_when_reader_zone_differs`.
  - Gate: the standard gate on `tests/work_log/test_work_log_commands.py`; Reuse: r2:W/export.py, commands.py; r2:tests/test_work_log_commands.py.
- [ ] **T04 Status Machine** (after: T03, L16)
  - Satisfies: R-TASK-009, R-TASK-010, R-TASK-011, R-TASK-018; Spec: task-management: Status.
  - Create: `TSK/status.py`, `TSK/models.py` (`TASK` machine); step module `tests/task_management/steps/t04.py`.
  - Red: `tests/task_management/test_todos_status.py::test_reason_with_blocked_target_sets_blocked_reason_in_one_call`.
  - Gate: the standard gate on `tests/task_management/test_todos_status.py`; Reuse: r2:T/status.py, models.py.
- [ ] **T07 Trackers and Settings** (after: T06)
  - Satisfies: R-TASK-014; Spec: task-management: Refs (trackers, settings, config).
  - Create: `TSK/settings.py`, `TSK/config_command.py`; step module `tests/task_management/steps/t07.py`.
  - Red: `tests/task_management/test_todos_settings.py::test_ref_inherits_tracker_from_board_settings`.
  - Gate: the standard gate on `tests/task_management/test_todos_settings.py`; Reuse: r2:T/settings.py, config_command.py.
- [ ] **A04 Agents Map and Temporary Agents** (after: A03, F20)
  - Satisfies: R-CFG-010, R-CFG-011, R-CFG-035, R-CFG-036, R-CFG-037, R-ROLE-006; Spec: fleet-config: Agents Map; Fleet Workspaces.
  - Create: `AFS/detected_agents.py`, `AFS/temp_agents.py`, `AFS/agent_temp.py` (registration from every listed workspace, the `workspace_not_found` note code appended to the closed list, and the refusal of a name found in two listed workspaces); step module `tests/agent_fleet/steps/a04.py`.
  - Red: `tests/agent_fleet/test_temp_agents.py::test_detected_agent_gets_a_temporary_row_and_is_never_written_to_the_map` and `tests/agent_fleet/test_temp_agents.py::test_a_detected_name_in_two_listed_workspaces_is_a_usage_error_and_writes_nothing`.
  - Gate: the standard gate on `tests/agent_fleet/test_temp_agents.py`; Reuse: r2:F/detected_agents.py, temp_agents.py, agent_temp.py.
- [ ] **A10 Agent Mail Core** (after: F12, A03, L14, L10)
  - Satisfies: R-MAIL-001, R-MAIL-002, R-MAIL-003, R-MAIL-004; Spec: agent-fleet: Agent Mail.
  - Create: `AFS/mail.py`, `AFS/mail_cli.py`, `agent-fleet/scripts/agent_mail.py`; step module `tests/agent_fleet/steps/a10.py`.
  - Red: `tests/agent_fleet/test_mail.py::test_read_does_not_move_message_and_reply_carries_in_reply_to_id`.
  - Gate: the standard gate on `tests/agent_fleet/test_mail.py`; Reuse: r2:F/mail.py, mail_cli.py; r2:skills/agent-fleet/scripts/agent_mail.py; r2:tests/agent_fleet/test_mail.py.
- [ ] **M17 Hygiene Feature** (after: M03)
  - Satisfies: R-MON-004; Spec: fleet-monitor: Features (hygiene); Quartermaster.
  - Create: `AFS/hygiene_cli.py`, `AFS/hygiene_repos.py`, `agent-fleet/scripts/repo_hygiene.py`; step module `tests/agent_fleet/steps/m17.py`.
  - Red: `tests/agent_fleet/test_hygiene.py::test_stale_branches_and_worktrees_are_listed_per_repository`.
  - Gate: the standard gate on `tests/agent_fleet/test_hygiene.py`; Reuse: r2:F/hygiene_cli.py, hygiene_repos.py; r2:tests/agent_fleet/test_hygiene.py.
- [ ] **B02 Budget Records** (after: B01, L06, L15)
  - Satisfies: R-BUD-004, R-BUD-005, R-BUD-006, R-BUD-007; Spec: fleet-budget: Budget Records; Writing Records.
  - Create: `AFS/budget_records.py`; step module `tests/agent_fleet/steps/b02.py`.
  - Red: `tests/agent_fleet/test_budget_records.py::test_record_without_operator_words_is_refused_and_store_is_append_only`.
  - Gate: the standard gate on `tests/agent_fleet/test_budget_records.py`; Reuse: r2:F/budget_records.py; r2:tests/agent_fleet/test_budget_records.py.
- [ ] **B10 Grant State Machine** (after: B01, L16)
  - Satisfies: R-LIB-062; Spec: lib: State Machines (Grants).
  - Create: `AFS/grants.py` (`GRANT`, status kept only in the monitor state `grants` map); step module `tests/agent_fleet/steps/b10.py`.
  - Red: `tests/agent_fleet/test_grants.py::test_expired_and_revoked_are_final_and_granted_starts_on_first_use`.
  - Gate: the standard gate on `tests/agent_fleet/test_grants.py`; Reuse: r2:F/grant_state.py.
- [ ] **H14 Target Lookup Across Workspaces** (after: H03, H06, A01)
  - Satisfies: R-SEND-025, R-SEND-027; Spec: herdr: Target Lookup; fleet-config: Fleet Workspaces.
  - Create: `HRD/workspaces.py` (the listed workspaces from `LIB/fleet_config.py`) and the lane-address check placed first in `HRD/targets.py`; step module `tests/herdr/steps/h14.py`.
  - Red: `tests/herdr/test_workspaces.py::test_a_name_is_found_among_the_seats_of_every_listed_workspace`.
  - Gate: the standard gate on `tests/herdr/test_workspaces.py`; Reuse: new; r2:H/targets.py for the lookup shape.

Hold point: start wave 13 units only when every wave 12 unit they follow has passed its gate and review.

### Wave 13

These 10 units run at the same time: H10, D05, W05, T05, T09, A06, A14, B03, K01, R01.

- [ ] **H10 Deliverer and No Resend** (after: H09, H05)
  - Satisfies: R-SEND-008, R-SEND-009; Spec: herdr: Retries and Saved Messages.
  - Create: `HRD/deliverer.py`, `HRD/waiting.py`, `HRD/stamps.py`; step module `tests/herdr/steps/h10.py`.
  - Red: `tests/herdr/test_deliverer.py::test_failed_send_is_never_resent`.
  - Gate: the standard gate on `tests/herdr/test_deliverer.py`; Reuse: r2:H/deliverer.py, waiting.py, stamps.py; r2:tests/herdr/test_deliverer.py, test_waiting.py.
- [ ] **D05 Rulings and Export** (after: D04)
  - Satisfies: R-DL-010; Spec: decision-log: Card (ruling); Commands (ruling add, export).
  - Create: `DLG/cards.py` (ruling card, `U-` counter), `DLG/export.py`; step module `tests/decision_log/steps/d05.py`.
  - Red: `tests/decision_log/test_rulings.py::test_rulings_export_lists_answered_and_direct_rulings_in_id_order`.
  - Gate: the standard gate on `tests/decision_log/test_rulings.py`; Reuse: r2:D/export.py; ruling cards new.
- [ ] **W05 Redact** (after: W04)
  - Satisfies: R-WL-010; Spec: work-log: Commands (redact).
  - Create: `WLG/commands.py` (redact, dry run unless forced); step module `tests/work_log/steps/w05.py`.
  - Red: `tests/work_log/test_work_log_commands.py::test_redact_is_dry_run_unless_forced_and_keeps_entry_and_time`.
  - Gate: the standard gate on `tests/work_log/test_work_log_commands.py`; Reuse: r2:W/commands.py.
- [ ] **T05 Claims and Lanes** (after: T04, L10, L11)
  - Satisfies: R-TASK-012, R-TASK-021; Spec: task-management: Claims.
  - Create: `TSK/claims.py` (`CLAIM`); step module `tests/task_management/steps/t05.py`.
  - Red: `tests/task_management/test_todos_claims.py::test_captain_releases_dead_peer_claim_and_lane_peer_can_claim`.
  - Gate: the standard gate on `tests/task_management/test_todos_claims.py`; Reuse: r2:T/claims.py.
- [ ] **T09 Owner-Directed Work** (after: T04)
  - Satisfies: R-TASK-023; Spec: task-management: Owner-Directed Work.
  - Create: `TSK/fields.py` (`directed_by`); step module `tests/task_management/steps/t09.py`.
  - Red: `tests/task_management/test_todos_directed.py::test_directed_by_needs_a_quote_from_the_user`.
  - Gate: the standard gate on `tests/task_management/test_todos_directed.py`; Reuse: new.
- [ ] **A06 Agent Tool Core and Permitted Callers** (after: A04, A05, G05, L22)
  - Satisfies: R-CFG-014; Spec: fleet-config: Agent Tool.
  - Create: `AFS/agent_cli.py`, `AFS/agent_auth.py`, `AFS/agent_options.py`, `AFS/fleet_agents_cli.py`, `agent-fleet/scripts/fleet_agents.py`; step module `tests/agent_fleet/steps/a06.py`.
  - Red: `tests/agent_fleet/test_agent_auth.py::test_agent_commands_run_only_for_permitted_callers`.
  - Gate: the standard gate on `tests/agent_fleet/test_agent_auth.py`; Reuse: r2:F/agent_cli.py, agent_auth.py, agent_options.py, fleet_agents_cli.py; r2:skills/agent-fleet/scripts/fleet_agents.py; r2:tests/agent_fleet/test_agent_launch.py.
- [ ] **A14 Setup Check Core** (after: F12, A04, A05)
  - Satisfies: R-SETUP-001, R-SETUP-005; Spec: agent-fleet: Setup Check.
  - Create: `AFS/setup_check.py`, `AFS/setup_cli.py`, `AFS/setup_report.py`, `AFS/setup_context.py`, `agent-fleet/scripts/fleet_setup_check.py`; step module `tests/agent_fleet/steps/a14.py`.
  - Red: `tests/agent_fleet/test_setup_check.py::test_check_prints_one_yaml_document`.
  - Gate: the standard gate on `tests/agent_fleet/test_setup_check.py`; Reuse: r2:F/setup_check.py, setup_cli.py, setup_report.py, setup_context.py; r2:tests/agent_fleet/test_setup_check.py, test_setup_report.py.
- [ ] **B03 Windows and Readings** (after: B02)
  - Satisfies: R-BUD-008, R-BUD-009; Spec: fleet-budget: Windows and Readings.
  - Create: `AFS/budget_windows.py`, `AFS/budget_readings.py`; step module `tests/agent_fleet/steps/b03.py`.
  - Red: `tests/agent_fleet/test_budget_readings.py::test_stale_meter_is_loud_never_zero`.
  - Gate: the standard gate on `tests/agent_fleet/test_budget_readings.py`; Reuse: r2:F/budget_windows.py, budget_readings.py; r2:tests/agent_fleet/test_budget_windows.py, test_budget_readings.py.
- [ ] **K01 Backend Registry and Classification** (after: F19, L05, L09, A04)
  - Satisfies: R-BND-001, R-BND-002, R-BND-003; Spec: fleet-budget: Backend Registry; Agent Classification.
  - Create: `AFS/backend_registry.py`, `AFS/backend_policy.py`; step module `tests/agent_fleet/steps/k01.py`.
  - Red: `tests/agent_fleet/test_backend_registry.py::test_local_versus_cloud_is_decided_in_one_function`.
  - Gate: the standard gate on `tests/agent_fleet/test_backend_registry.py`; Reuse: r2:F/backend_registry.py, backend_policy.py; r2:tests/agent_fleet/test_backend_registry.py.
- [ ] **R01 Role List, Terms, and Templates** (after: F20, A04)
  - Satisfies: R-ROLE-001, R-ROLE-002, R-ROLE-003, R-ROLE-004, R-ROLE-005, R-ROLE-007; Spec: fleet-roles: Terms; The Role List; Name, Harness, and Lifetime; Standalone Captain.
  - Create: `AFS/roles.py` (closed fleet role list), `agent-fleet/references/fleet-lifetimes.md` and the role templates under `agent-fleet/references/meta-repo-examples/` (checked, not rewritten); step module `tests/agent_fleet/steps/r01.py`.
  - Red: `tests/agent_fleet/test_roles.py::test_fleet_roles_are_the_closed_list_and_every_other_role_is_a_work_role`.
  - Gate: the standard gate on `tests/agent_fleet/test_roles.py`; Reuse: r2:F/roles.py; r2:skills/agent-fleet/references/roles.yaml; r2:tests/agent_fleet/test_tuis_roles.py.

Hold point: start wave 14 units only when every wave 13 unit they follow has passed its gate and review.

### Wave 14

These 18 units run at the same time: H11, D06, W06, T08, A20, A15, A19, M04, M10, B04, K02, K04, H13, B11, K06, A23, A24, A25.

- [ ] **H11 Profile Drift Warning** (after: H10)
  - Satisfies: R-SEND-020; Spec: herdr: Retries and Saved Messages (profile drift).
  - Create: `HRD/events.py` (`profile_drift` after `send.profile_drift_seconds`); step module `tests/herdr/steps/h11.py`.
  - Red: `tests/herdr/test_events.py::test_repeated_chrome_refusal_on_idle_pane_raises_profile_drift_and_clears_on_success`.
  - Gate: the standard gate on `tests/herdr/test_events.py`; Reuse: r2:H/events.py and r2:tests/herdr/test_events.py as base; the drift warning is new (no old code).
- [ ] **D06 Follows and Blocks** (after: D05, L01)
  - Satisfies: R-DL-011; Spec: decision-log: Card (follows, blocks).
  - Create: `DLG/cards.py` (typed references, `card_ref_types`); step module `tests/decision_log/steps/d06.py`.
  - Red: `tests/decision_log/test_cards_refs.py::test_card_with_non_empty_blocks_is_blocking`.
  - Gate: the standard gate on `tests/decision_log/test_cards_refs.py`; Reuse: new.
- [ ] **W06 Work Log CLI and Skill Text** (after: W05, L14, L21, L15)
  - Satisfies: R-WL-009; Spec: work-log: Skill Instructions; Commands.
  - Create: `WLG/cli.py`, `work-log/scripts/work_log.py`; tests only on `work-log/SKILL.md` (wording changes need approved wording first); step module `tests/work_log/steps/w06.py`.
  - Red: `tests/work_log/test_skill_text.py::test_skill_says_what_to_log_and_how_to_add_history`.
  - Gate: the standard gate on `tests/work_log/test_skill_text.py`; Reuse: r2:W/cli.py; r2:skills/work-log/scripts/work_log.py.
- [ ] **T08 Listing** (after: T05, T07, L19, L20)
  - Satisfies: R-TASK-015, R-TASK-019; Spec: task-management: Listing.
  - Create: `TSK/queries.py`; step module `tests/task_management/steps/t08.py`.
  - Red: `tests/task_management/test_todos_listing.py::test_list_unassigned_assignee_type_lists_tasks_with_no_assignee`.
  - Gate: the standard gate on `tests/task_management/test_todos_listing.py`; Reuse: r2:T/queries.py.
- [ ] **A20 Trust** (after: A06)
  - Satisfies: R-CFG-017; Spec: fleet-config: Trust, Relaunch Into Home, and Rename.
  - Create: `AFS/trust_file.py`, `AFS/trust_grant.py`, `AFS/trust_records.py`, `AFS/trust_repo.py`; step module `tests/agent_fleet/steps/a20.py`.
  - Red: `tests/agent_fleet/test_trust.py::test_trust_switch_proves_main_checkout_trust_before_granting_new_home`.
  - Gate: the standard gate on `tests/agent_fleet/test_trust.py`; Reuse: r2:F/trust_file.py, trust_grant.py, trust_records.py, trust_repo.py; r2:tests/agent_fleet/test_trust.py.
- [ ] **A15 Setup Names and Roles** (after: A14)
  - Satisfies: R-SETUP-003; Spec: agent-fleet: Setup Check.
  - Create: `AFS/setup_names.py`, `AFS/setup_name_repair.py`; step module `tests/agent_fleet/steps/a15.py`.
  - Red: `tests/agent_fleet/test_setup_name_repair.py::test_policy_captain_names_are_compared_with_the_agents_map`.
  - Gate: the standard gate on `tests/agent_fleet/test_setup_name_repair.py`; Reuse: r2:F/setup_names.py, setup_name_repair.py; r2:tests/agent_fleet/test_setup_name_repair.py.
- [ ] **A19 Fleet Rename** (after: F12, A03, L06, A06, M26)
  - Satisfies: R-FLEET-008, R-FLEET-012; Spec: agent-fleet: Fleet Rename.
  - Create: `AFS/fleet_rename.py` (resumable plan, checks first, by-hand steps listed), command in `agent-fleet/scripts/fleet_agents.py`; step module `tests/agent_fleet/steps/a19.py`.
  - Red: `tests/agent_fleet/test_fleet_rename.py::test_rename_resumes_after_interruption_and_lists_by_hand_steps` and `tests/agent_fleet/test_fleet_rename.py::test_rename_refuses_on_an_unreadable_workspace_list_or_a_workspace_two_captains_claim`.
  - Gate: the standard gate on `tests/agent_fleet/test_fleet_rename.py`; Reuse: new; r2:F/agent_rename.py for plan and check shape.
- [ ] **M04 Hang Watch** (after: M03, L22, G05, T05, A05, M26)
  - Satisfies: R-MON-003, R-MON-029, R-MON-049; Spec: fleet-monitor: Hang Watch; Captain Workspaces (seat ownership).
  - Create: `AFS/hang_watch.py`, `AFS/hang_watch_file.py`; step module `tests/agent_fleet/steps/m04.py`.
  - Red: `tests/agent_fleet/test_hang_watch.py::test_seat_with_in_progress_claim_past_stall_limit_is_listed_with_task_id` and `tests/agent_fleet/test_hang_watch.py::test_seat_belongs_to_the_captain_whose_worker_workspaces_hold_its_workspace`.
  - Gate: the standard gate on `tests/agent_fleet/test_hang_watch.py`; Reuse: r2:F/hang_watch.py, hang_watch_file.py; r2:tests/agent_fleet/test_hang_watch.py, test_watch_list.py.
- [ ] **M10 Hierarchy and Quartermaster** (after: M01, R01, A05, H03)
  - Satisfies: R-MON-017, R-MON-018, R-MON-019, R-MON-020, R-MON-047; Spec: fleet-monitor: Roles and Hierarchy Resolution; Quartermaster (seat model and effort).
  - Create: `AFS/roles.py` (hierarchy resolution), `AFS/pool_tasks.py`, `AFS/pool_board.py`, `AFS/seat_settings.py` (fills `model_command` or `effort_command`, sends it as one slash command between turns, and reads the pane to confirm); step module `tests/agent_fleet/steps/m10.py`.
  - Red: `tests/agent_fleet/test_pool.py::test_quartermaster_is_first_live_agent_of_list_else_admiral_else_captain` and `tests/agent_fleet/test_pool.py::test_model_change_is_one_slash_command_sent_between_turns_and_confirmed_from_the_pane`.
  - Gate: the standard gate on `tests/agent_fleet/test_pool.py`; Reuse: r2:F/roles.py, pool_tasks.py, pool_board.py; r2:tests/agent_fleet/test_pool.py.
- [ ] **B04 Lines and Projections** (after: B03)
  - Satisfies: R-BUD-011, R-BUD-012; Spec: fleet-budget: Lines and Projections.
  - Create: `AFS/budget_lines.py`; step module `tests/agent_fleet/steps/b04.py`.
  - Red: `tests/agent_fleet/test_budget_lines.py::test_day_lines_rebase_at_midnight_and_projection_respects_meter_step`.
  - Gate: the standard gate on `tests/agent_fleet/test_budget_lines.py`; Reuse: r2:F/budget_lines.py; r2:tests/agent_fleet/test_budget_lines.py.
- [ ] **K02 Allocation and Seats With No Entry** (after: K01, A06, L22, M26)
  - Satisfies: R-BND-004, R-BND-005, R-BND-006, R-MON-049, R-MON-052; Spec: fleet-budget: Allocation at Seat Start; Seats With No Entry; fleet-monitor: Captain Workspaces (seat-start chooser).
  - Create: `AFS/backend_start.py`, `AFS/backend_seats.py`, `AFS/backend_roster.py`; step module `tests/agent_fleet/steps/k02.py`.
  - Red: `tests/agent_fleet/test_backend_start.py::test_allocation_is_enforced_at_seat_start_and_an_override_is_recorded` and `tests/agent_fleet/test_backend_start.py::test_unreadable_workspace_list_refuses_a_backend_with_an_allocation_and_a_chooser_with_no_warning_channel`.
  - Gate: the standard gate on `tests/agent_fleet/test_backend_start.py`; Reuse: r2:F/backend_start.py, backend_seats.py, backend_roster.py; r2:tests/agent_fleet/test_backend_start.py, test_backend_seats.py, test_backend_roster.py.
- [ ] **K04 Registry Tool** (after: K01)
  - Satisfies: R-BND-009, R-BND-010; Spec: fleet-budget: Registry Tool.
  - Create: `AFS/backend_cli.py`, `AFS/backend_edit.py`, `agent-fleet/scripts/fleet_backends.py`; step module `tests/agent_fleet/steps/k04.py`.
  - Red: `tests/agent_fleet/test_backend_edit.py::test_an_agent_outside_the_quartermaster_list_cannot_change_the_registry`.
  - Gate: the standard gate on `tests/agent_fleet/test_backend_edit.py`; Reuse: r2:F/backend_cli.py, backend_edit.py; r2:skills/agent-fleet/scripts/fleet_backends.py; r2:tests/agent_fleet/test_backend_cli.py, test_backend_edit.py.
- [ ] **H13 Duplicate Prompt Suppression** (after: H10)
  - Satisfies: R-SEND-008; Spec: herdr: Retries and Saved Messages; lib: Tolerant Input (retried commands).
  - Create: `HRD/pending.py` (match on `from_name` and `text` within the window); step module `tests/herdr/steps/h13.py`.
  - Red: `tests/herdr/test_pending.py::test_identical_prompt_within_window_is_not_saved_twice`.
  - Gate: the standard gate on `tests/herdr/test_pending.py`; Reuse: r2:H/pending.py.
- [ ] **B11 Meter Allowlist** (after: B03)
  - Satisfies: R-BUD-010; Spec: fleet-budget: Windows and Readings (meter command).
  - Create: `AFS/meter.py`, `AFS/meter_allowlist.py`, `AFS/meter_cli.py`, `agent-fleet/scripts/meter_reader.py`; step module `tests/agent_fleet/steps/b11.py`.
  - Red: `tests/agent_fleet/test_meter_allowlist.py::test_command_outside_the_allowlist_is_refused`.
  - Gate: the standard gate on `tests/agent_fleet/test_meter_allowlist.py`; Reuse: r2:F/meter.py, meter_allowlist.py, meter_cli.py; r2:skills/agent-fleet/references/meter-allowlist.yaml; r2:tests/agent_fleet/test_meter_allowlist.py, test_meter.py.
- [ ] **K06 Backend Load Reading** (after: K01)
  - Satisfies: R-BND-012; Spec: fleet-budget: Backend Registry (load and health checks).
  - Create: `AFS/backend_load.py`, `AFS/backend_live.py`; step module `tests/agent_fleet/steps/k06.py`.
  - Red: `tests/agent_fleet/test_backend_load.py::test_load_check_reads_the_status_endpoint_not_the_journal`.
  - Gate: the standard gate on `tests/agent_fleet/test_backend_load.py`; Reuse: r2:F/backend_load.py, backend_live.py; r2:tests/agent_fleet/test_backend_load.py.
- [ ] **A23 Setup Areas** (after: A14)
  - Satisfies: R-SETUP-002, R-CFG-035; Spec: agent-fleet: Setup Check; fleet-config: Fleet Workspaces (seat scope).
  - Create: `AFS/setup_data.py`, `AFS/setup_layout.py`, `AFS/setup_herdr.py`, `AFS/setup_daemon.py`; step module `tests/agent_fleet/steps/a23.py`.
  - Red: `tests/agent_fleet/test_setup_areas.py::test_check_covers_the_listed_areas_scopes_seats_to_the_fleet_and_reports_error_summary` and `tests/agent_fleet/test_setup_areas.py::test_seat_scope_takes_every_listed_workspace_and_every_worker_workspace`.
  - Gate: the standard gate on `tests/agent_fleet/test_setup_areas.py`; Reuse: r2:F/setup_data.py, setup_layout.py, setup_herdr.py, setup_daemon.py; r2:tests/agent_fleet/test_setup_areas.py.
- [ ] **A24 Agent Launch and Stop** (after: A06)
  - Satisfies: R-CFG-014; Spec: fleet-config: Agent Tool; Generated Commands.
  - Create: `AFS/agent_launch.py`; step module `tests/agent_fleet/steps/a24.py`.
  - Red: `tests/agent_fleet/test_agent_launch.py::test_launch_reports_needs_trust_and_prints_the_remaining_command`.
  - Gate: the standard gate on `tests/agent_fleet/test_agent_launch.py`; Reuse: r2:F/agent_launch.py; r2:tests/agent_fleet/test_agent_launch.py.
- [ ] **A25 Agent Check** (after: A06)
  - Satisfies: R-CFG-016, R-CFG-035, R-CFG-037; Spec: fleet-config: Agent Tool (check); Fleet Workspaces.
  - Create: `AFS/agent_check.py`; step module `tests/agent_fleet/steps/a25.py`.
  - Red: `tests/agent_fleet/test_agent_check.py::test_check_lists_unmapped_folder_as_a_problem_before_fine_rows` and `tests/agent_fleet/test_agent_check.py::test_check_finds_a_seat_across_listed_workspaces_and_refuses_a_name_in_two_of_them`.
  - Gate: the standard gate on `tests/agent_fleet/test_agent_check.py`; Reuse: r2:F/agent_check.py; r2:tests/agent_fleet/test_agent_check.py.

Hold point: start wave 15 units only when every wave 14 unit they follow has passed its gate and review.

### Wave 15

These 13 units run at the same time: H12, D08, T10, A07, A16, M05, B08, B09, K05, R02, M18, A21, A22.

- [ ] **H12 Safe Send CLI** (after: H11, H07, H08, L14, L11, H13, H14)
  - Satisfies: R-SEND-016; Spec: herdr: Tolerant Input; Send Outcomes.
  - Create: `HRD/cli.py`, `HRD/commands.py`, `herdr/scripts/herdr_send.py` (`check`, `prompt`, `run`, `pending list`, `pending drop`); step module `tests/herdr/steps/h12.py`.
  - Red: `tests/herdr/test_cli.py::test_caller_name_mismatch_is_refused_as_a_mistake_guard_not_a_boundary`.
  - Gate: the standard gate on `tests/herdr/test_cli.py`; Reuse: r2:H/cli.py, commands.py; r2:skills/herdr/scripts/herdr_send.py; r2:tests/herdr/test_cli.py, test_commands.py.
- [ ] **D08 List, Show, and Search** (after: D07, D06, L19, L20)
  - Satisfies: R-DL-008; Spec: decision-log: Commands (list, show).
  - Create: `DLG/queries.py`; step module `tests/decision_log/steps/d08.py`.
  - Red: `tests/decision_log/test_queries.py::test_list_default_hides_deferred_until_revisit_at_passes`.
  - Gate: the standard gate on `tests/decision_log/test_queries.py`; Reuse: r2:D/queries.py; r2:tests/decision_log/test_queries.py.
- [ ] **T10 Task CLI, Dry Run, and Repair** (after: T08, T09, L14, L21, L15)
  - Satisfies: R-TASK-001, R-TASK-002, R-TASK-016; Spec: task-management: Command Flow; Dry Run and Output.
  - Create: `TSK/cli.py`, `TSK/commands.py`, `TSK/repair.py`, `TSK/seams.py`, `task-management/scripts/todos.py`; step module `tests/task_management/steps/t10.py`.
  - Red: `tests/task_management/test_todos_commands.py::test_dry_run_writes_nothing_and_reports_the_change`.
  - Gate: the standard gate on `tests/task_management/test_todos_commands.py`; Reuse: r2:T/cli.py, commands.py, repair.py, seams.py; r2:skills/task-management/scripts/todos.py.
- [ ] **A07 Seat Session and Relaunch** (after: A06, A24)
  - Satisfies: R-CFG-015, R-CFG-018; Spec: fleet-config: Seat Session; Trust, Relaunch Into Home, and Rename.
  - Create: `AFS/seat_session.py`, `AFS/seat_restore.py`, `AFS/herdr_restore.py`, `AFS/agent_relaunch.py`; step module `tests/agent_fleet/steps/a07.py`.
  - Red: `tests/agent_fleet/test_agent_relaunch.py::test_relaunch_continues_session_by_default_and_clean_starts_fresh`.
  - Gate: the standard gate on `tests/agent_fleet/test_agent_relaunch.py`; Reuse: r2:F/seat_session.py, seat_restore.py, herdr_restore.py, agent_relaunch.py; r2:tests/agent_fleet/test_agent_relaunch.py, test_seat_restore.py.
- [ ] **A16 Setup Goal Probe and Push Offer** (after: A15, M01, F16, A23)
  - Satisfies: R-SETUP-007, R-MON-045; Spec: agent-fleet: Setup Check; fleet-monitor: Setup Guide.
  - Create: `AFS/setup_probe.py`, `AFS/setup_policy.py`, `agent-fleet/references/push-setups.md` (existing text); step module `tests/agent_fleet/steps/a16.py`.
  - Red: `tests/agent_fleet/test_setup_probe.py::test_goal_without_probe_is_unverified_not_failed`.
  - Gate: the standard gate on `tests/agent_fleet/test_setup_probe.py`; Reuse: r2:F/setup_probe.py, setup_policy.py.
- [ ] **M05 Wake Reasons** (after: M04)
  - Satisfies: R-MON-005, R-MON-006; Spec: fleet-monitor: Wake Preconditions and Reasons.
  - Create: `AFS/duty_wakes.py`, `AFS/duty_flags.py`, `AFS/duties.py`; step module `tests/agent_fleet/steps/m05.py`.
  - Red: `tests/agent_fleet/test_wakes.py::test_routine_duties_wake_goes_at_once_even_to_a_busy_captain`.
  - Gate: the standard gate on `tests/agent_fleet/test_wakes.py`; Reuse: r2:F/duty_wakes.py, duty_flags.py, duties.py; r2:tests/agent_fleet/test_wakes.py, test_duty_flags.py.
- [ ] **B08 Reset Plan** (after: B04)
  - Satisfies: R-BUD-022; Spec: fleet-budget: Budget Records; Windows and Readings; The Watch (reset plan).
  - Create: `AFS/budget_reset.py`; step module `tests/agent_fleet/steps/b08.py`.
  - Red: `tests/agent_fleet/test_budget_reset.py::test_pace_follows_the_reset_plan_until_a_reading_shows_the_reset_used`.
  - Gate: the standard gate on `tests/agent_fleet/test_budget_reset.py`; Reuse: new.
- [ ] **B09 Notional Gate** (after: B03, K02, B10, F16)
  - Satisfies: R-BUD-018, R-BUD-019, R-MON-025, R-MON-052; Spec: fleet-budget: Notional Work Gate; fleet-monitor: Notional Gate; Captain Workspaces (the gate's standard error as the chooser's warning channel).
  - Create: `AFS/notional_gate.py`, `AFS/notional_gate_live.py`; step module `tests/agent_fleet/steps/b09.py`.
  - Red: `tests/agent_fleet/test_notional_gate.py::test_burn_tracking_pauses_while_a_task_is_blocked` and `tests/agent_fleet/test_notional_gate.py::test_gate_passes_its_standard_error_as_the_chooser_warning_channel_on_an_unreadable_workspace_list`.
  - Gate: the standard gate on `tests/agent_fleet/test_notional_gate.py`; Reuse: r2:F/notional_gate.py, notional_gate_live.py; r2:tests/agent_fleet/test_notional_gate.py, test_notional_gate_live.py.
- [ ] **K05 Backend Status and Suspect Check** (after: K02, K04, M04)
  - Satisfies: R-BND-011, R-BND-013; Spec: fleet-budget: Backend Status; Suspect Backend Check.
  - Create: `AFS/backend_targets.py`, status in the seats file; `AFS/backends.py` (the `backends.BACKEND` machine, registered in the published tables); step module `tests/agent_fleet/steps/k05.py`.
  - Red: `tests/agent_fleet/test_backend_seats.py::test_suspect_backend_recheck_does_not_disturb_a_working_seat`.
  - Gate: the standard gate on `tests/agent_fleet/test_backend_seats.py`; Reuse: r2:F/backend_targets.py; r2:tests/agent_fleet/test_backend_live_board.py.
- [ ] **R02 Relays, Fleet Identity, and Channels** (after: R01, H03, M10, A06)
  - Satisfies: R-ROLE-008, R-ROLE-009, R-ROLE-010, R-ROLE-011, R-ROLE-012; Spec: fleet-roles: Trusted Relays; Fleet Identity and Sender Names; Channels.
  - Create: `AFS/roles.py` (relay map), `AFS/agent_options.py` (sender and fleet checks); step module `tests/agent_fleet/steps/r02.py`.
  - Red: `tests/agent_fleet/test_roles.py::test_relayed_message_is_not_an_approval_and_a_relay_grants_none`.
  - Gate: the standard gate on `tests/agent_fleet/test_roles.py`; Reuse: r2:F/roles.py.
- [ ] **M18 Seat Watch and Subagent Count** (after: M04, A05, M26)
  - Satisfies: R-MON-004, R-MON-028, R-MON-049, R-MON-050, R-MON-053; Spec: fleet-monitor: Hang Watch; Features (seat_watch); Captain Workspaces (seat watch).
  - Create: `AFS/seat_watch.py`, `AFS/seat_watch_cli.py`, `agent-fleet/scripts/seat_watch.py`; step module `tests/agent_fleet/steps/m18.py`.
  - Red: `tests/agent_fleet/test_seat_watch.py::test_unreadable_subagents_count_is_unknown_never_zero` and `tests/agent_fleet/test_seat_watch.py::test_seat_watch_reconciles_when_its_workspace_map_changes_and_keeps_its_lease_on_a_claimed_workspace`.
  - Gate: the standard gate on `tests/agent_fleet/test_seat_watch.py`; Reuse: r2:F/seat_watch.py, seat_watch_cli.py; r2:tests/agent_fleet/test_seat_watch.py, test_seat_watch_cli.py.
- [ ] **A21 Setup Relaunch Offer** (after: A15)
  - Satisfies: R-SETUP-004; Spec: agent-fleet: Setup Check.
  - Create: `AFS/setup_names.py` (the optional `agent-relaunch` offer and the remembered refusal); step module `tests/agent_fleet/steps/a21.py`.
  - Red: `tests/agent_fleet/test_setup_check.py::test_refused_relaunch_install_is_remembered`.
  - Gate: the standard gate on `tests/agent_fleet/test_setup_check.py`; Reuse: r2:F/setup_names.py.
- [ ] **A22 Setup Gitignore Repair** (after: A23)
  - Satisfies: R-SETUP-006; Spec: agent-fleet: Setup Check.
  - Create: `agent-fleet/assets/gitignore`, `AFS/setup_layout.py` (missing entries added as a safe fix); step module `tests/agent_fleet/steps/a22.py`.
  - Red: `tests/agent_fleet/test_setup_areas.py::test_missing_gitignore_entry_is_added_as_a_safe_fix`.
  - Gate: the standard gate on `tests/agent_fleet/test_setup_areas.py`; Reuse: r2:F/setup_layout.py.

Hold point: start wave 16 units only when every wave 15 unit they follow has passed its gate and review.

### Wave 16

These 12 units run at the same time: D09, A08, A09, A11, A12, A13, M06, M15, K03, M19, M20, B12.

- [ ] **D09 Decision Log CLI** (after: D08, L14, L21, L15)
  - Satisfies: R-DL-008; Spec: decision-log: Commands; Storage.
  - Create: `DLG/cli.py`, `DLG/fixes.py`, `DLG/repair.py`, `decision-log/scripts/decision_log.py`; step module `tests/decision_log/steps/d09.py`.
  - Red: `tests/decision_log/test_inputs.py::test_unknown_switch_on_add_is_refused_before_any_write`.
  - Gate: the standard gate on `tests/decision_log/test_inputs.py`; Reuse: r2:D/cli.py, fixes.py, repair.py; r2:skills/decision-log/scripts/decision_log.py; r2:tests/decision_log/test_inputs.py, test_schema.py.
- [ ] **A08 Self Relaunch** (after: A07)
  - Satisfies: R-CFG-020, R-CFG-021; Spec: fleet-config: Self Relaunch.
  - Create: `AFS/agent_relaunch.py` (the `! agent-relaunch` path, one line before the quit); step module `tests/agent_fleet/steps/a08.py`.
  - Red: `tests/agent_fleet/test_agent_relaunch.py::test_bang_relaunch_keeps_model_and_effort_and_prints_one_line`.
  - Gate: the standard gate on `tests/agent_fleet/test_agent_relaunch.py`; Reuse: r2:F/agent_relaunch.py.
- [ ] **A09 Agent Rename** (after: A07)
  - Satisfies: R-CFG-019; Spec: fleet-config: Trust, Relaunch Into Home, and Rename.
  - Create: `AFS/agent_rename.py`; step module `tests/agent_fleet/steps/a09.py`.
  - Red: `tests/agent_fleet/test_agent_rename.py::test_rename_plans_and_checks_everything_before_any_change`.
  - Gate: the standard gate on `tests/agent_fleet/test_agent_rename.py`; Reuse: r2:F/agent_rename.py; r2:tests/agent_fleet/test_agent_rename.py.
- [ ] **A11 Mail Notice and Content Placement** (after: A10, H12)
  - Satisfies: R-MAIL-005, R-MAIL-006, R-FLEET-003; Spec: agent-fleet: Agent Mail; Content Placement and Delivery.
  - Create: `AFS/mail.py` (safe-send notice), `AFS/delegate.py`; step module `tests/agent_fleet/steps/a11.py`.
  - Red: `tests/agent_fleet/test_mail.py::test_mail_send_also_sends_safe_send_notice_but_not_to_an_envoy_without_the_flag`.
  - Gate: the standard gate on `tests/agent_fleet/test_mail.py`; Reuse: r2:F/mail.py, delegate.py.
- [ ] **A12 Kickoff** (after: F12, A10, A04, T08, D08)
  - Satisfies: R-FLEET-005, R-FLEET-011; Spec: agent-fleet: Kickoff.
  - Create: `AFS/kickoff_cli.py`, `AFS/kickoff_audit.py`, `AFS/kickoff_instructions.py`, `AFS/kickoff_policy.py`, `AFS/kickoff_rules.py`, `agent-fleet/scripts/kickoff.py`; step module `tests/agent_fleet/steps/a12.py`.
  - Red: `tests/agent_fleet/test_kickoff.py::test_sections_print_in_one_fixed_order`.
  - Gate: the standard gate on `tests/agent_fleet/test_kickoff.py`; Reuse: r2:F/kickoff_*.py; r2:skills/agent-fleet/scripts/kickoff.py; r2:tests/agent_fleet/test_kickoff.py.
- [ ] **A13 Fleet Search** (after: F12, A10, D08, T08, W04)
  - Satisfies: R-FLEET-007, R-FLEET-010; Spec: agent-fleet: Fleet Search.
  - Create: `AFS/fleet_search_cli.py`, `AFS/search_hits.py`, `AFS/search_items.py`, `AFS/search_places.py`, `agent-fleet/scripts/fleet_search.py`; step module `tests/agent_fleet/steps/a13.py`.
  - Red: `tests/agent_fleet/test_fleet_search.py::test_hits_are_ranked_across_logs_boards_and_inboxes_in_one_document`.
  - Gate: the standard gate on `tests/agent_fleet/test_fleet_search.py`; Reuse: r2:F/fleet_search_cli.py, search_*.py; r2:tests/agent_fleet/test_fleet_search.py.
- [ ] **M06 Wake Delivery** (after: M05, H12, A10)
  - Satisfies: R-MON-008, R-MON-009; Spec: fleet-monitor: Wake Delivery.
  - Create: `AFS/wake_files.py`, `AFS/wake_log.py`, `AFS/daemon_ports.py`; step module `tests/agent_fleet/steps/m06.py`.
  - Red: `tests/agent_fleet/test_wake_files.py::test_wake_has_unique_id_and_inert_evidence`.
  - Gate: the standard gate on `tests/agent_fleet/test_wake_files.py`; Reuse: r2:F/wake_files.py, wake_log.py, daemon_ports.py; r2:tests/agent_fleet/test_wake_files.py.
- [ ] **M15 Host Load Holds** (after: M05, A01)
  - Satisfies: R-MON-033, R-MON-034, R-MON-035; Spec: fleet-monitor: Wake Preconditions and Reasons; fleet-config: File Format (host_load).
  - Create: `AFS/fleet_capacity.py`; step module `tests/agent_fleet/steps/m15.py`.
  - Red: `tests/agent_fleet/test_fleet_capacity.py::test_work_hours_limit_lifts_outside_work_hours`.
  - Gate: the standard gate on `tests/agent_fleet/test_fleet_capacity.py`; Reuse: r2:F/fleet_capacity.py; r2:tests/agent_fleet/test_fleet_capacity.py.
- [ ] **K03 Counting and Backend Wake Section** (after: K02, M05)
  - Satisfies: R-BND-007, R-BND-008, R-MON-049, R-MON-052; Spec: fleet-budget: Counting and Wake Section; fleet-monitor: Captain Workspaces (backend views).
  - Create: `AFS/backend_capacity.py`, `AFS/backend_usage.py`, `AFS/backend_wake.py`, `AFS/backend_board.py`; step module `tests/agent_fleet/steps/k03.py`.
  - Red: `tests/agent_fleet/test_backend_wake.py::test_unknown_reading_is_never_shown_as_zero_and_limits_come_first` and `tests/agent_fleet/test_backend_usage.py::test_label_only_worker_workspaces_are_counted_and_an_unreadable_list_is_noted`.
  - Gate: the standard gate on `tests/agent_fleet/test_backend_wake.py` and `tests/agent_fleet/test_backend_usage.py`; Reuse: r2:F/backend_capacity.py, backend_usage.py, backend_wake.py, backend_board.py; r2:tests/agent_fleet/test_backend_capacity.py, test_backend_wake.py, test_backend_usage.py.
- [ ] **M19 Stuck Draft Card** (after: M05)
  - Satisfies: R-MON-007; Spec: fleet-monitor: Wake Preconditions and Reasons.
  - Create: `AFS/captain_cards.py`; step module `tests/agent_fleet/steps/m19.py`.
  - Red: `tests/agent_fleet/test_captain_cards.py::test_stuck_draft_opens_operator_card_and_is_not_a_wake_reason`.
  - Gate: the standard gate on `tests/agent_fleet/test_captain_cards.py`; Reuse: r2:F/captain_cards.py; r2:tests/agent_fleet/test_captain_cards.py.
- [ ] **M20 Wake Timer and Cooldown** (after: M05)
  - Satisfies: R-MON-031; Spec: fleet-monitor: Wake Preconditions and Reasons.
  - Create: `AFS/duty_schedule.py`, `AFS/duty_alerts.py`; step module `tests/agent_fleet/steps/m20.py`.
  - Red: `tests/agent_fleet/test_duty_schedule.py::test_one_wake_timer_and_cooldown_alone_limit_captain_wakes`.
  - Gate: the standard gate on `tests/agent_fleet/test_duty_schedule.py`; Reuse: r2:F/duty_schedule.py, duty_alerts.py; r2:tests/agent_fleet/test_duty_schedule.py, test_duty_alerts.py.
- [ ] **B12 Seat Start and Cost Hints** (after: B09)
  - Satisfies: R-BUD-020, R-BUD-021; Spec: fleet-budget: Seat Start; Cost Hints.
  - Create: `AFS/budget_seat_start.py`; step module `tests/agent_fleet/steps/b12.py`.
  - Red: `tests/agent_fleet/test_budget_seat_start.py::test_seat_start_honors_holds_and_allowed_models`.
  - Gate: the standard gate on `tests/agent_fleet/test_budget_seat_start.py`; Reuse: r2:F/budget_seat_start.py; r2:tests/agent_fleet/test_budget_seat_start.py.

Hold point: start wave 17 units only when every wave 16 unit they follow has passed its gate and review.

### Wave 17

These 6 units run at the same time: A18, M07, S01, X04, D10, M21.

- [ ] **A18 Multi-Repo Fleets** (after: A12, T06)
  - Satisfies: R-FLEET-006; Spec: agent-fleet: Multi-Repo Fleets.
  - Create: `AFS/kickoff_repos.py`, `AFS/board.py`; step module `tests/agent_fleet/steps/a18.py`.
  - Red: `tests/agent_fleet/test_kickoff.py::test_task_without_repository_name_is_flagged_in_a_multi_repo_fleet`.
  - Gate: the standard gate on `tests/agent_fleet/test_kickoff.py`; Reuse: r2:F/kickoff_repos.py, board.py.
- [ ] **M07 Daemon Loop** (after: M06, M02)
  - Satisfies: R-MON-010; Spec: fleet-monitor: Daemon and Policy.
  - Create: `AFS/daemon_loop.py`, `AFS/daemon_health.py`, `AFS/server_instance.py`, `AFS/cli_run.py`, `AFS/fleet_monitor_cli.py`, `agent-fleet/scripts/fleet_monitor.py`; step module `tests/agent_fleet/steps/m07.py`.
  - Red: `tests/agent_fleet/test_daemon_loop.py::test_failure_is_classified_skip_backoff_or_config_fatal`.
  - Gate: the standard gate on `tests/agent_fleet/test_daemon_loop.py`; Reuse: r2:F/daemon_loop.py, daemon_health.py, server_instance.py, cli_run.py, fleet_monitor_cli.py; r2:tests/agent_fleet/test_daemon_loop.py, test_daemon_parts.py, test_fleet_monitor_cli.py.
- [ ] **S01 Dispatch Checks** (after: F17, T05, M15, M10, B09, K02)
  - Satisfies: R-DISP-001, R-DISP-002, R-DISP-004, R-DISP-007; Spec: fleet-monitor: Dispatch and Queue.
  - Create: `agent-fleet/scripts/fleet_dispatch.py`, `AFS/dispatch_cli.py`, `AFS/dispatch_checks.py`; step module `tests/agent_fleet/steps/s01.py`.
  - Red: `tests/agent_fleet/test_dispatch_checks.py::test_a_holding_limit_queues_the_task_instead_of_refusing`.
  - Gate: the standard gate on `tests/agent_fleet/test_dispatch_checks.py`; Reuse: new; r2:F/pool_tasks.py and r2:F/board.py for task reads.
- [ ] **X04 Meta Writes, Instruction Order, and Tracked Folder** (after: X01, A12)
  - Satisfies: R-META-011, R-META-012, R-META-014, R-META-017; Spec: meta-repos: Meta Writes; Instruction Files; Tracked Fleet Folder.
  - Create: `AFS/meta_cli.py` (commit helper under the meta lock, no trailer), `AFS/kickoff_instructions.py`; step module `tests/agent_fleet/steps/x04.py`.
  - Red: `tests/agent_fleet/test_meta_tool.py::test_commit_helper_takes_the_meta_lock_and_adds_no_trailer`.
  - Gate: the standard gate on `tests/agent_fleet/test_meta_tool.py`; Reuse: r2:F/meta_cli.py, kickoff_instructions.py.
- [ ] **D10 Decision Log Skill Text** (after: D09)
  - Satisfies: R-DL-009; Spec: decision-log: Commands (sole record of operator provenance).
  - Create: test only on `decision-log/SKILL.md`; wording changes need approved wording first.
  - Red: `tests/decision_log/test_skill_text.py::test_skill_names_decision_log_as_sole_operator_provenance_record` (red shown by running it against a copy of the text with that sentence removed).
  - Gate: the standard gate on `tests/decision_log/test_skill_text.py`; Reuse: new.
- [ ] **M21 Wake Prepend and Append Text** (after: M06)
  - Satisfies: R-MON-037; Spec: fleet-monitor: Wake Delivery.
  - Create: `AFS/prompt_texts.py`; step module `tests/agent_fleet/steps/m21.py`.
  - Red: `tests/agent_fleet/test_wakes.py::test_global_prepend_text_is_outermost`.
  - Gate: the standard gate on `tests/agent_fleet/test_wakes.py`; Reuse: r2:F/prompt_texts.py.

Hold point: start wave 18 units only when every wave 17 unit they follow has passed its gate and review.

### Wave 18

These 8 units run at the same time: M08, M11, M12, S02, S03, R03, M22, M23.

- [ ] **M08 Captain Wake Procedure and No-Idle Ladder** (after: M07)
  - Satisfies: R-MON-011, R-MON-012, R-MON-013; Spec: fleet-monitor: Captain Wake Procedure; No-Idle Protocol.
  - Create: `AFS/noidle.py`, `AFS/daemon_ladder.py`, `AFS/escalation_ports.py`, `AFS/hung_notice.py`; step module `tests/agent_fleet/steps/m08.py`.
  - Red: `tests/agent_fleet/test_noidle.py::test_missed_outcome_escalates_by_the_ladder`.
  - Gate: the standard gate on `tests/agent_fleet/test_noidle.py`; Reuse: r2:F/noidle.py, daemon_ladder.py, escalation_ports.py, hung_notice.py; r2:tests/agent_fleet/test_noidle.py, test_daemon_ladder.py, test_hung_notice.py.
- [ ] **M11 Liveness and Heartbeat** (after: M07, F16)
  - Satisfies: R-MON-023, R-MON-043; Spec: fleet-monitor: Liveness.
  - Create: `AFS/fleet_monitor_watchdog_cli.py`, `agent-fleet/scripts/fleet_monitor_watchdog.py`; step module `tests/agent_fleet/steps/m11.py`.
  - Red: `tests/agent_fleet/test_watchdog.py::test_heartbeat_stale_by_more_than_two_ticks_is_an_emergency`.
  - Gate: the standard gate on `tests/agent_fleet/test_watchdog.py`; Reuse: r2:F/fleet_monitor_watchdog_cli.py; r2:tests/agent_fleet/test_watchdog.py.
- [ ] **M12 Notifications and Windows** (after: M07, M10, F16, M26)
  - Satisfies: R-MON-024, R-MON-032, R-MON-036, R-MON-049; Spec: fleet-monitor: Liveness (notifications); Alert Levels; Captain Workspaces (note sender worker check).
  - Create: `AFS/notifier.py`, `AFS/notice_policy.py`, `AFS/desk_notes.py`, `AFS/notify_notes.py`, `AFS/notify_cli.py`, `agent-fleet/scripts/fleet_notify.py`; step module `tests/agent_fleet/steps/m12.py`.
  - Red: `tests/agent_fleet/test_notifier.py::test_blocked_desktop_note_is_dropped_and_blocked_note_is_held_until_a_window_allows` and `tests/agent_fleet/test_notify_notes.py::test_a_seat_in_a_label_only_worker_workspace_is_a_worker_of_its_captain`.
  - Gate: the standard gate on `tests/agent_fleet/test_notifier.py` and `tests/agent_fleet/test_notify_notes.py`; Reuse: r2:F/notifier.py, notice_policy.py, desk_notes.py, notify_notes.py, notify_cli.py; r2:tests/agent_fleet/test_notifier.py, test_notify_notes.py, test_notify_cli.py, test_desk_notes.py.
- [ ] **S02 Dispatch Start and Send** (after: S01, H12, F12)
  - Satisfies: R-DISP-003, R-DISP-009, R-FLEET-004; Spec: fleet-monitor: Dispatch and Queue; agent-fleet: Content Placement and Delivery.
  - Create: `AFS/dispatch_send.py`; step module `tests/agent_fleet/steps/s02.py`.
  - Red: `tests/agent_fleet/test_dispatch_send.py::test_goal_is_sent_whole_without_header_and_unsupported_harness_gets_goal_unsupported_note`.
  - Gate: the standard gate on `tests/agent_fleet/test_dispatch_send.py`; Reuse: new.
- [ ] **S03 Dispatch Queue Machine** (after: S01, M03)
  - Satisfies: R-DISP-005; Spec: fleet-monitor: Dispatch and Queue; Monitor State.
  - Create: `AFS/dispatch_queue.py` (queue machine kept in monitor state); step module `tests/agent_fleet/steps/s03.py`.
  - Red: `tests/agent_fleet/test_dispatch_queue.py::test_queued_item_names_its_target_and_table_matches_the_spec`.
  - Gate: the standard gate on `tests/agent_fleet/test_dispatch_queue.py`; Reuse: new.
- [ ] **R03 Envoy** (after: R01, S01, A15, A21)
  - Satisfies: R-ENVOY-001, R-ENVOY-002, R-ENVOY-003; Spec: fleet-roles: Envoy.
  - Create: `AFS/dispatch_checks.py` (envoy refusal), `AFS/setup_names.py` (envoy question), envoy template check; step module `tests/agent_fleet/steps/r03.py`.
  - Red: `tests/agent_fleet/test_dispatch_checks.py::test_dispatch_to_an_envoy_is_refused_unless_the_owner_said_to`.
  - Gate: the standard gate on `tests/agent_fleet/test_dispatch_checks.py`; Reuse: new.
- [ ] **M22 Feature Scheduler** (after: M07)
  - Satisfies: R-MON-030; Spec: fleet-monitor: Features.
  - Create: `AFS/daemon_features.py` (extracted from r2:F/daemon_loop.py); step module `tests/agent_fleet/steps/m22.py`.
  - Red: `tests/agent_fleet/test_daemon_features.py::test_feature_still_running_when_due_is_skipped_not_run_twice`.
  - Gate: the standard gate on `tests/agent_fleet/test_daemon_features.py`; Reuse: r2:F/daemon_loop.py (feature part).
- [ ] **M23 Service Units and Setup Guide** (after: M07, F16)
  - Satisfies: R-MON-026; Spec: fleet-monitor: Liveness; Setup Guide.
  - Create: `AFS/unit_templates.py`, `agent-fleet/assets/units/*`; `agent-fleet/references/fleet-monitor-setup.md` is checked by a test and not rewritten; step module `tests/agent_fleet/steps/m23.py`.
  - Red: `tests/agent_fleet/test_unit_templates.py::test_unit_restart_settings_match_the_spec`.
  - Gate: the standard gate on `tests/agent_fleet/test_unit_templates.py`; Reuse: r2:F/unit_templates.py; r2:skills/agent-fleet/assets/units/*; r2:tests/agent_fleet/test_unit_templates.py.

Hold point: start wave 19 units only when every wave 18 unit they follow has passed its gate and review.

### Wave 19

These 7 units run at the same time: M09, M13, M14, S04, S05, B05, M24.

- [ ] **M09 Degraded Captain, Lookup, and Seat Names** (after: M08, M26)
  - Satisfies: R-MON-014, R-MON-015, R-MON-016, R-MON-050, R-MON-051, R-MON-052; Spec: fleet-monitor: No-Idle Protocol; Captain Lookup and Seat Names; Captain Workspaces (lookup, conflicts, notes).
  - Create: `AFS/herdr_names.py`, `AFS/herdr_live.py`, `AFS/herdr_watch.py`, `AFS/herdr_ports.py`; step module `tests/agent_fleet/steps/m09.py`.
  - Red: `tests/agent_fleet/test_herdr_names.py::test_lost_seat_name_is_restored` and `tests/agent_fleet/test_herdr_names.py::test_a_captain_name_in_two_workspaces_is_an_error_for_that_captain_only_and_a_conflicted_captain_skips_its_checks`.
  - Gate: the standard gate on `tests/agent_fleet/test_herdr_names.py`; Reuse: r2:F/herdr_names.py, herdr_live.py, herdr_watch.py, herdr_ports.py; r2:tests/agent_fleet/test_herdr_names.py, test_herdr_live.py.
- [ ] **M13 Alert Levels and Emergencies** (after: M12, F16)
  - Satisfies: R-MON-038, R-MON-039, R-MON-040, R-MON-041, R-MON-044; Spec: fleet-monitor: Alert Levels.
  - Create: `AFS/notify_cards.py`, `AFS/event_names.py`, `AFS/event_writer.py`, `AFS/event_cli.py`; step module `tests/agent_fleet/steps/m13.py`.
  - Red: `tests/agent_fleet/test_notify_cards.py::test_emergency_bypasses_notify_fire_and_fires_once_at_start_and_once_at_clear`.
  - Gate: the standard gate on `tests/agent_fleet/test_notify_cards.py`; Reuse: r2:F/notify_cards.py, event_names.py, event_writer.py, event_cli.py; r2:tests/agent_fleet/test_notify_cards.py, test_event_*.py.
- [ ] **M14 Notifier Health** (after: M12, F16)
  - Satisfies: R-MON-042; Spec: fleet-monitor: Liveness.
  - Create: `AFS/notifier_health.py`; step module `tests/agent_fleet/steps/m14.py`.
  - Red: `tests/agent_fleet/test_notifier_health.py::test_notifier_failing_after_two_failed_sends_in_a_row`.
  - Gate: the standard gate on `tests/agent_fleet/test_notifier_health.py`; Reuse: r2:F/notifier_health.py; r2:tests/agent_fleet/test_notifier_health.py.
- [ ] **S04 Queue Delivery by the Daemon** (after: S03, M07)
  - Satisfies: R-DISP-006; Spec: fleet-monitor: Dispatch and Queue.
  - Create: `AFS/daemon_queue.py`; step module `tests/agent_fleet/steps/s04.py`.
  - Red: `tests/agent_fleet/test_daemon_queue.py::test_lane_item_goes_to_an_idle_peer_lowest_priority_number_first_then_oldest`.
  - Gate: the standard gate on `tests/agent_fleet/test_daemon_queue.py`; Reuse: new.
- [ ] **S05 Wake Fields for the Queue** (after: S03, M05)
  - Satisfies: R-DISP-008; Spec: fleet-monitor: Wake Preconditions and Reasons.
  - Create: `AFS/duty_wakes.py` (`fleet full: N queued`, `undispatched_work`); step module `tests/agent_fleet/steps/s05.py`.
  - Red: `tests/agent_fleet/test_wakes.py::test_full_fleet_reports_n_queued_and_flags_undispatched_work`.
  - Gate: the standard gate on `tests/agent_fleet/test_wakes.py`; Reuse: r2:F/duty_wakes.py.
- [ ] **B05 Check-In** (after: B04, M12)
  - Satisfies: R-BUD-013; Spec: fleet-budget: Check-In.
  - Create: `AFS/budget_report.py`; step module `tests/agent_fleet/steps/b05.py`.
  - Red: `tests/agent_fleet/test_budget_cli.py::test_check_in_reports_every_pool_and_every_active_record`.
  - Gate: the standard gate on `tests/agent_fleet/test_budget_cli.py`; Reuse: r2:F/budget_report.py; r2:tests/agent_fleet/test_budget_cli.py.
- [ ] **M24 Push Alert Level** (after: M12, F16)
  - Satisfies: R-MON-046; Spec: fleet-monitor: Policy Format; Liveness.
  - Create: `AFS/notifier.py` (`FLEET_ALERT_LEVEL` in the push command environment); step module `tests/agent_fleet/steps/m24.py`.
  - Red: `tests/agent_fleet/test_notifier.py::test_push_command_gets_fleet_alert_level_in_its_environment`.
  - Gate: the standard gate on `tests/agent_fleet/test_notifier.py`; Reuse: r2:F/notifier.py.

Hold point: start wave 20 units only when every wave 19 unit they follow has passed its gate and review.

### Wave 20

These 2 units run at the same time: B06, M25.

- [ ] **B06 Watch and Watch State** (after: B05, B10, M26)
  - Satisfies: R-BUD-014, R-BUD-015, R-BUD-016, R-BUD-017, R-BUD-026, R-MON-049; Spec: fleet-budget: The Watch; Watch State; fleet-monitor: Captain Workspaces (budget audience).
  - Create: `AFS/budget_watch.py`, `AFS/budget_tick.py`, with the optional `notes` field added to `contracts/budget_watch.py` and its schema regenerated; step module `tests/agent_fleet/steps/b06.py`.
  - Red: `tests/agent_fleet/test_budget_watch.py::test_alert_fires_once_per_window_and_failed_tick_keeps_outage_open` and `tests/agent_fleet/test_budget_watch.py::test_a_distinct_audience_note_is_reported_once_across_ticks`.
  - Gate: the standard gate on `tests/agent_fleet/test_budget_watch.py`; Reuse: r2:F/budget_watch.py, budget_tick.py; r2:tests/agent_fleet/test_budget_watch.py, test_budget_state.py.
- [ ] **M25 Push Command Holds No Secret** (after: M24)
  - Satisfies: R-MON-045; Spec: fleet-monitor: Policy Format.
  - Create: `AFS/policy_check.py` (a push command holds no token, webhook URL, or password); step module `tests/agent_fleet/steps/m25.py`.
  - Red: `tests/agent_fleet/test_policy_cli.py::test_push_command_with_a_token_is_refused`.
  - Gate: the standard gate on `tests/agent_fleet/test_policy_cli.py`; Reuse: r2:F/policy_check.py.

Hold point: start wave 21 units only when every wave 20 unit they follow has passed its gate and review.

### Wave 21

One unit, B07, runs in this wave.

- [ ] **B07 Percent Warnings and Alert Levels** (after: B06, M13)
  - Satisfies: R-BUD-023, R-BUD-024, R-BUD-025; Spec: fleet-budget: The Watch.
  - Create: `AFS/budget_watch.py` (levels, breach definition); step module `tests/agent_fleet/steps/b07.py`.
  - Red: `tests/agent_fleet/test_budget_watch.py::test_breach_is_past_100_percent_of_the_window_not_past_the_pace_line`.
  - Gate: the standard gate on `tests/agent_fleet/test_budget_watch.py`; Reuse: r2:F/budget_watch.py.

Hold point: start wave 22 units only when every wave 21 unit they follow has passed its gate and review.

### Wave 22

One unit, Z01, runs in this wave.

- [ ] **Z01 Wire the Full Gate** (after: every build unit)
  - Satisfies: R-LIB-006; Spec: lib: The Gate.
  - Create: `justfile` `ci` recipe running the checks in the order of `agent-fleet-lib.md`, The Gate, steps 1 to 8: (1) `lint-python`; (2) `lint-md` with links; (3) `check-bootstrap`; (4) `scan-private`; (5) the published-table test; (6) `check-contracts` with `check-public-contracts` and `check-crosshair`; (7) `check-traceability --strict`; (8) `test` on Python 3.11 and the latest release at 100 percent coverage; plus the `.github/workflows/ci.yml` matrix for both versions (D6).
  - Red: `tests/scripts/test_ci_recipe.py::test_ci_runs_every_spec_check_in_the_spec_order`.
  - Gate: the standard gate on `tests/scripts/test_ci_recipe.py`, and `just --dry-run ci` lists the checks in the spec order; Reuse: r2:justfile; r2:.github/workflows/ci.yml.

Hold point: start wave 23 units only when every wave 22 unit they follow has passed its gate and review.

### Wave 23

One unit, Z02, runs in this wave.

- [ ] **Z02 Coverage and Contract Sweep** (after: Z01)
  - Satisfies: none (closeout); Spec: lib: The Gate (steps 6 and 8).
  - Create: list each uncovered line and branch from `coverage report --show-missing` and each public function without a contract from `just check-public-contracts`, then add one revision step per item; add or remove no behavior.
  - Red: the coverage report shows a line below 100 percent, or `check_public_contracts.py` lists a function (this unit starts only when one does).
  - Gate: `coverage report --fail-under=100` and `just check-public-contracts` both report nothing missing; Reuse: new.

Hold point: start wave 24 units only when every wave 23 unit they follow has passed its gate and review.

### Wave 24

One unit, Z03, runs in this wave.

- [ ] **Z03 Skill Text and Reference Sync** (after: Z02)
  - Satisfies: none (closeout); Spec: all specs; each `SKILL.md`.
  - Create: compare each `SKILL.md` and `references/` file with the built tools; record each mismatch as a finding; change skill wording only after the owner approves the proposed text.
  - Red: `tests/scripts/test_skill_text_links.py::test_every_skill_script_and_reference_named_in_skill_md_exists`.
  - Gate: the standard gate on `tests/scripts/test_skill_text_links.py`; Reuse: new.

Hold point: start wave 25 units only when every wave 24 unit they follow has passed its gate and review.

### Wave 25

One unit, Z04, runs in this wave.

- [ ] **Z04 Push, Pull Request, and GitHub Checks** (after: Z03)
  - Satisfies: none (closeout); Spec: lib: The Gate.
  - Create: push the tests repository branch and open its pull request (D1), then push the build branch and open the one build pull request; watch `gh pr checks` until green and fix each failure on the branch.
  - Red: a failing hosted check or a missing `PRIVATE_PATTERNS` secret is the red; there is no local full `just ci` run before the push.
  - Gate: the hosted checks pass on the pull request (`gh pr checks`); Reuse: new.

Hold point: the plan is complete when the build pull request is merged by the owner.

## Requirement Coverage

Each line names the feature unit that writes the scenarios, then the build units that satisfy the requirement; every requirement has both.

### Library Coverage

- R-LIB-001: F01; G07
- R-LIB-002: F01; G04, L18
- R-LIB-003: F01; G07
- R-LIB-004: F01; G07
- R-LIB-005: F01; G07
- R-LIB-006: F01; Z01
- R-LIB-010: F02; L09
- R-LIB-011: F02; L09
- R-LIB-012: F02; L02
- R-LIB-013: F02; L10
- R-LIB-014: F02; L10
- R-LIB-015: F02; L10
- R-LIB-020: F03; L08
- R-LIB-021: F03; L07
- R-LIB-022: F03; L07
- R-LIB-023: F03; L08, L20
- R-LIB-024: F03; L01
- R-LIB-030: F04; L13
- R-LIB-031: F04; L12
- R-LIB-032: F04; L12
- R-LIB-033: F04; L21
- R-LIB-034: F04; L12
- R-LIB-035: F04; L14
- R-LIB-036: F04; L21
- R-LIB-040: F05; L15
- R-LIB-041: F05; L09
- R-LIB-050: F05; L03, L04
- R-LIB-051: F05; L05
- R-LIB-052: F05; L03
- R-LIB-053: F05; L06
- R-LIB-054: F05; L04, L06
- R-LIB-060: F06; L16
- R-LIB-061: F06; L22
- R-LIB-062: F06; B10
- R-LIB-063: F06; L16
- R-LIB-064: F06; L17
- R-LIB-066: F06; L12
- R-LIB-067: F06; L11
- R-LIB-068: F01; G07
- R-LIB-070: F01; L23
- R-LIB-071: F01; G06, G08
- R-LIB-065: F06; L16

### Safe Send Coverage

- R-SEND-001: F07; H02
- R-SEND-002: F07; H02
- R-SEND-003: F07; H02
- R-SEND-004: F07; H01
- R-SEND-005: F07; H04
- R-SEND-006: F07; H05
- R-SEND-007: F07; H05
- R-SEND-008: F08; H10, H13
- R-SEND-009: F08; H10
- R-SEND-010: F08; H03
- R-SEND-011: F08; H03
- R-SEND-012: F08; H08
- R-SEND-013: F08; H06
- R-SEND-014: F08; H06
- R-SEND-015: F08; H09
- R-SEND-016: F08; H12
- R-SEND-017: F08; H09
- R-SEND-018: F08; H03
- R-SEND-019: F07; H02
- R-SEND-020: F08; H11
- R-SEND-021: F07; H03
- R-SEND-022: F08; H06
- R-SEND-023: F07; H07
- R-SEND-024: F08; H03
- R-SEND-025: F08; H14
- R-SEND-027: F08; H14

### Decision Log Coverage

- R-DL-001: F09; D01
- R-DL-002: F09; D01
- R-DL-003: F09; D02
- R-DL-004: F09; D02
- R-DL-006: F09; D03
- R-DL-007: F09; D07
- R-DL-008: F09; D03, D04, D08, D09
- R-DL-010: F09; D05
- R-DL-009: F09; D10
- R-DL-011: F09; D06
- R-DL-012: F09; D04

### Work Log Coverage

- R-WL-001: F10; W03
- R-WL-002: F10; W02
- R-WL-003: F10; W03
- R-WL-004: F10; W01
- R-WL-005: F10; W02
- R-WL-006: F10; W02
- R-WL-007: F10; W03, W04
- R-WL-008: F10; L19, W04
- R-WL-009: F10; W06
- R-WL-010: F10; W05
- R-WL-011: F10; W04

### Task Management Coverage

- R-TASK-001: F11; T10
- R-TASK-002: F11; T10
- R-TASK-003: F11; T01
- R-TASK-004: F11; T01
- R-TASK-005: F11; T02
- R-TASK-006: F11; T02
- R-TASK-007: F11; T03
- R-TASK-008: F11; T03
- R-TASK-009: F11; T04
- R-TASK-010: F11; T04
- R-TASK-011: F11; T04
- R-TASK-012: F11; T05
- R-TASK-013: F11; T06
- R-TASK-014: F11; T07
- R-TASK-015: F11; T08
- R-TASK-016: F11; T10
- R-TASK-017: F11; T03
- R-TASK-018: F11; T04
- R-TASK-019: F11; T08
- R-TASK-020: F11; T03
- R-TASK-021: F11; T05
- R-TASK-022: F11; T02
- R-TASK-023: F11; T09
- R-TASK-024: F11; T02

### Agent Fleet, Mail, and Setup Coverage

- R-FLEET-001: F12; A17
- R-FLEET-002: F12; A17
- R-FLEET-003: F12; A11
- R-FLEET-004: F12; S02
- R-FLEET-005: F12; A12
- R-FLEET-006: F12; A18
- R-FLEET-007: F12; A13
- R-FLEET-008: F12; A19
- R-FLEET-009: F12; A17
- R-FLEET-010: F12; A13
- R-FLEET-011: F12; A12
- R-FLEET-012: F12; A19
- R-MAIL-001: F12; A10
- R-MAIL-002: F12; A10
- R-MAIL-003: F12; A10
- R-MAIL-004: F12; A10
- R-MAIL-005: F12; A11
- R-MAIL-006: F12; A11
- R-SETUP-001: F12; A14
- R-SETUP-002: F12; A23
- R-SETUP-003: F12; A15
- R-SETUP-004: F12; A21
- R-SETUP-005: F12; A14
- R-SETUP-006: F12; A22
- R-SETUP-007: F12; A16

### Configuration Coverage

- R-CFG-001: F13; A01
- R-CFG-002: F13; A02
- R-CFG-003: F13; A03
- R-CFG-004: F13; A02
- R-CFG-005: F13; A02
- R-CFG-006: F13; A02
- R-CFG-007: F13; A03
- R-CFG-008: F13; A03
- R-CFG-009: F13; A03
- R-CFG-010: F13; A04
- R-CFG-011: F13; A04
- R-CFG-012: F13; A05
- R-CFG-013: F14; A05
- R-CFG-014: F14; A06, A24
- R-CFG-015: F14; A07
- R-CFG-016: F14; A25
- R-CFG-017: F14; A20
- R-CFG-018: F14; A07
- R-CFG-019: F14; A09
- R-CFG-020: F14; A08
- R-CFG-021: F14; A08
- R-CFG-022: F14; A05
- R-CFG-023: F13; A03
- R-CFG-024: F14; A05
- R-CFG-025: F13; A03
- R-CFG-026: F13; A01
- R-CFG-027: F13; A01
- R-CFG-028: F13; A01
- R-CFG-029: F13; A01
- R-CFG-030: F13; A01
- R-CFG-031: F14; A05
- R-CFG-032: F14; A05
- R-CFG-033: F14; A05
- R-CFG-034: F13; A01
- R-CFG-035: F13; A04, A23, A25
- R-CFG-036: F13; A04
- R-CFG-037: F13; A04, A25

### Monitor Coverage

- R-MON-001: F15; M01
- R-MON-002: F15; M01
- R-MON-003: F15; M04
- R-MON-004: F15; M17, M18
- R-MON-005: F15; M05
- R-MON-006: F15; M05
- R-MON-007: F15; M19
- R-MON-008: F15; M06
- R-MON-009: F15; M06
- R-MON-010: F15; M07
- R-MON-011: F15; M08
- R-MON-012: F15; M08
- R-MON-013: F15; M08
- R-MON-014: F15; M09
- R-MON-015: F15; M09
- R-MON-016: F15; M09
- R-MON-017: F15; M10
- R-MON-018: F15; M10
- R-MON-019: F15; M10
- R-MON-020: F15; M10
- R-MON-021: F15; M03
- R-MON-022: F15; M03
- R-MON-023: F16; M11
- R-MON-024: F16; M12
- R-MON-025: F16; B09
- R-MON-026: F16; M23
- R-MON-027: F15; M02
- R-MON-028: F15; M18
- R-MON-030: F15; M22
- R-MON-029: F15; M04
- R-MON-031: F15; M20
- R-MON-032: F16; M12
- R-MON-033: F15; M15
- R-MON-034: F15; M15
- R-MON-035: F15; M15
- R-MON-036: F16; M12
- R-MON-037: F15; M21
- R-MON-038: F16; M13
- R-MON-039: F16; M13
- R-MON-040: F16; M13
- R-MON-041: F16; M13
- R-MON-042: F16; M14
- R-MON-043: F16; M11
- R-MON-044: F16; M13
- R-MON-045: F16; A16, M25
- R-MON-046: F16; M24
- R-MON-047: F15; M10
- R-MON-048: F15; M01
- R-MON-049: F15; M26, M04, M18, K02, K03, B06, M12
- R-MON-050: F15; M26, M09, M18
- R-MON-051: F15; M26, M09
- R-MON-052: F15; M26, M09, K02, K03, B09
- R-MON-053: F15; M18

### Dispatch Coverage

- R-DISP-001: F17; S01
- R-DISP-002: F17; S01
- R-DISP-003: F17; S02
- R-DISP-004: F17; S01
- R-DISP-005: F17; S03
- R-DISP-006: F17; S04
- R-DISP-007: F17; S01
- R-DISP-008: F17; S05
- R-DISP-009: F17; S02

### Budget and Backends Coverage

- R-BUD-001: F18; B01
- R-BUD-002: F18; B01
- R-BUD-003: F18; B01
- R-BUD-004: F18; B02
- R-BUD-005: F18; B02
- R-BUD-006: F18; B02
- R-BUD-007: F18; B02
- R-BUD-008: F18; B03
- R-BUD-009: F18; B03
- R-BUD-010: F18; B11
- R-BUD-011: F18; B04
- R-BUD-012: F18; B04
- R-BUD-013: F18; B05
- R-BUD-014: F18; B06
- R-BUD-015: F18; B06
- R-BUD-016: F18; B06
- R-BUD-017: F18; B06
- R-BUD-018: F18; B09
- R-BUD-019: F18; B09
- R-BUD-020: F18; B12
- R-BUD-021: F18; B12
- R-BUD-022: F18; B08
- R-BUD-023: F18; B07
- R-BUD-024: F18; B07
- R-BUD-025: F18; B07
- R-BUD-026: F18; B06
- R-BND-001: F19; K01
- R-BND-002: F19; K01
- R-BND-003: F19; K01
- R-BND-004: F19; K02
- R-BND-005: F19; K02
- R-BND-006: F19; K02
- R-BND-007: F19; K03
- R-BND-008: F19; K03
- R-BND-009: F19; K04
- R-BND-010: F19; K04
- R-BND-011: F19; K05
- R-BND-012: F19; K06
- R-BND-013: F19; K05

### Roles and Envoy Coverage

- R-ROLE-001: F20; R01
- R-ROLE-002: F20; R01
- R-ROLE-003: F20; R01
- R-ROLE-004: F20; R01
- R-ROLE-005: F20; R01
- R-ROLE-006: F20; A04
- R-ROLE-007: F20; R01
- R-ROLE-008: F20; R02
- R-ROLE-009: F20; R02
- R-ROLE-010: F20; R02
- R-ROLE-011: F20; R02
- R-ROLE-012: F20; R02
- R-ENVOY-001: F20; R03
- R-ENVOY-002: F20; R03
- R-ENVOY-003: F20; R03

### Meta Repositories Coverage

- R-META-001: F21; X01
- R-META-002: F21; X01
- R-META-003: F21; X01
- R-META-004: F21; X02
- R-META-005: F21; X02
- R-META-006: F21; X02
- R-META-007: F21; X02
- R-META-008: F21; X02
- R-META-009: F21; X03
- R-META-010: F21; X03
- R-META-011: F21; X04
- R-META-012: F21; X04
- R-META-013: F21; X03
- R-META-014: F21; X04
- R-META-015: F21; X03
- R-META-016: F21; X03
- R-META-017: F21; X04

## Completion Report

The final report of the plan lists, for each unit, its commit hash, the red failure text, the gate result, and any deviation, then the hosted check result and the findings still open.

- [ ] Write the plan completion report from the unit reports once Z04 passes, and mark each finished unit `- [x]` in this file.
