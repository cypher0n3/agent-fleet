# Pi Plugin

## Overview

This specification defines the pi plugin: the files that make it installable, the test for an agent's folder, the kickoff run and how its output reaches the agent, and the link of the suite's skills into the user's skills folder.
The requirements are in [Requirements](../requirements/requirements.md).
The kickoff it runs is specified in [Agent Fleet](agent-fleet.md#kickoff), and the agent folders in [Fleet Configuration](fleet-config.md#agent-folders-and-lanes).

## Package Files

Traces To: R-PI-001

- `package.json` at the repository root names `plugins/pi/index.ts` as the only extension and lists no skills, so pi never loads the skills twice.
- The plugin is `plugins/pi/index.ts`, the only extension `package.json` names, plus helper modules beside it under `plugins/pi/`, with no runtime dependencies of its own, so `pi install` from this repository needs nothing beyond the repository.
- The skills reach the agent through the skills folder ([Skills Link](#skills-link)), not through the package.

## Agent Folder

Traces To: R-PI-002, R-PI-003, R-PI-009, R-PI-028

- An agent's folder is `agents/<name>/`, `agents/+<lane>/<name>/`, or any folder below either, where the `agents/` folder holds `_data/`.
  An `agents/` folder with no `_data/`, and a lane folder `agents/+<lane>/` itself, are not an agent's folder.
- No path segment below `agents/` that starts with `_` or `.`, at any depth, belongs to an agent's folder, so `agents/b/.git` is not one.
  A lane inside a lane (`agents/+l/+m/...`) is not one either.
- The test is on the session's working folder.
  Outside an agent's folder the plugin runs no kickoff and gives the agent nothing.
- The plugin knows one agent-root name, `agents`.
  A fleet that names its agents folder otherwise is outside the test and gets no kickoff from the plugin.

## Kickoff Run

Traces To: R-PI-002, R-PI-004, R-PI-009, R-PI-011, R-PI-015, R-PI-016, R-PI-019, R-PI-023, R-PI-024, R-PI-025, R-PI-029, R-PI-031

- The command is `python3 <skills folder>/agent-fleet/scripts/kickoff.py`, with the skills folder as [Skills Link](#skills-link) defines it, run in the session's working folder.
- Kickoff is due in an agent's folder at a session's start, and whenever the current branch of the session has no kickoff after its latest compaction, or, when the branch holds no compaction, none since the session's start.
  A return to an earlier point with pi's `/tree` changes the current branch, so the same test applies to it.
  On one branch, one compaction gives one run: once the branch holds a kickoff after its latest compaction, it is not due again, whichever branch the session moves to and back from.
- A reload of the session does not make kickoff due again.
- A session that is not saved (`pi --no-session`) never has kickoff due, and gets no kickoff.
- The run has a limit of 120 seconds and of 10 MB of output; a run that passes either is stopped.
  Esc stops a run that a compaction proposed at the end of a turn started; it cannot stop a run that starts before a prompt, which ends only at the limit.
- Exit codes 0 and 1 both count as output, because kickoff exits 1 when a section failed and still prints its document ([Kickoff](agent-fleet.md#kickoff)).
- Output over 40,000 characters is cut at that length, and the cut is marked in the text.
- One run serves each compaction boundary: all compactions saved at one boundary share one run.
- A run fails when the exit code is neither 0 nor 1, when the exit code is 0 or 1 and the standard output is empty (a command that fails to start appears that way), when the command cannot start, or when it passes a limit.
  A run stopped by the time limit, or by Esc, reports the signal in place of an exit code.
  On a failure the message to the agent holds the exit code or the signal (or the reason no code exists), the output so far, and the command, and the plugin warns the user in the session.
  A run the user stops with Esc gives the agent that same report but does not warn the user; a stop by the time limit still warns.
  A run stopped for another reason, such as the output cap or a forced kill, reports that cause with the signal, or "stopped (killed)" when the cause is unknown.
  When Esc stops a run that a compaction at the end of a turn started, the stop report counts as the kickoff for that compaction, so kickoff is not due again for it; the report's text tells the agent to run the kickoff command itself.

## Delivery

Traces To: R-PI-010, R-PI-017, R-PI-018, R-PI-020, R-PI-022, R-PI-023, R-PI-030

- The output goes into the session as one saved message.
- At a session start the message goes in before the run starts.
- When kickoff is due after a compaction in the middle of the agent's run, the plugin adds kickoff's output to the next request itself and saves it in the session when that turn ends.
  It never queues a message, so no extra turn starts.
  If that request fails, the next prompt runs kickoff again.
  Esc during that kickoff ends the request, so nothing is saved and the next prompt runs kickoff afresh.
- When kickoff is due after a compaction and the agent has already finished, the next prompt runs a fresh kickoff.
  Nothing is held.
- A compaction proposed at the end of a turn runs kickoff in that step and saves its output at once.
  The limit and Esc follow [Kickoff Run](#kickoff-run).

## Skills Link

Traces To: R-PI-005, R-PI-006, R-PI-007, R-PI-008, R-PI-012, R-PI-013, R-PI-014, R-PI-021, R-PI-026, R-PI-027

- The skills folder is `~/.agents/skills`.
  When it is absent, the plugin creates it before linking.
- Another installer keeps the folder when `~/.agents/.git` or `~/.agents/skills/_lib` exists.
  The plugin then links nothing, and still tells the user which of the suite's skills are missing.
- The suite's six skills are `agent-fleet`, `agent-fleet-lib`, `decision-log`, `herdr`, `task-management`, and `work-log` ([Shared Library](agent-fleet-lib.md#repository-and-loading)).
- A skill is absent only when nothing exists at its path in the skills folder; a dangling link, a file, or a folder there counts as present.
- A link is the plugin's own when its resolved target, with links and `..` followed, is the same-named skill folder inside this package.
- The plugin links its package's copies of the skills into the skills folder only when no marker exists and the package's own `agent-fleet/scripts/kickoff.py` exists, and either all six are absent or every one that is present is the plugin's own link.
  It links only the absent ones, then tells the user.
  This is the only case in which it links beside an existing entry.
- The plugin never replaces, removes, or rewrites an existing entry, and links a skill beside one that exists only as the previous item states.
- When some of the six are present and any of them is not the plugin's own link, the plugin links nothing and tells the user which are missing.
- When a link cannot be created because the path now exists, and the entry there is a link to the same target, another process made it first and the plugin counts it as success.
  An entry there with another target is a failure.
- When a link fails partway, the plugin removes only the links it made in that run that still resolve to this package's copy of the skill, never one that another process made first or one that now points elsewhere.
  A link that is already gone is tolerated, and a failed removal does not stop the removal of the others.
  The plugin then reports the failure to the user and names the skill whose link failed first.
- The links satisfy the library's lookup, because all six skills share one skills root ([Repository and Loading](agent-fleet-lib.md#repository-and-loading)).
- The kickoff run uses the skills folder whether the skills were linked by the plugin or installed another way.
