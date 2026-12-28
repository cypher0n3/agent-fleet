# Kickoff Script Usage

Run `kickoff.py` at the start of every task and after any compaction, long idle period, or approval dialog, instead of trusting memory.
It prints the live state of the calling agent as one YAML document with one top-level key per section.

## Invocation

Run it from the agent's own folder, or any folder below it:

```bash
python3 <skills root>/agent-fleet/scripts/kickoff.py
```

The agent is the one whose folder holds the working directory, in its standalone or lane folder.
No switch names an agent.
Outside every agent folder, the script stops and lists the known agents.

The switches are `--config` (`--fleet-config`), `--fleet` (`--fleet-name`), and `--captain-name`.
`--config` defaults from `AGENT_FLEET_CONFIG` and `--fleet` from `FLEET_MONITOR_FLEET` or the `fleet` key of the configuration, and each default used is a `defaulted` note.
`AGENT_WORK_ROOT` names the work root; without it the script walks up from the working folder.

## Sections

- `kickoff`: your name, address, fleet, role, type, TUI, lane, home, work root, the time, whether you are the captain, and `instructions`, the instruction files that exist, from least to most specific.
  Read them in that order; the later file wins a conflict.
- `liveness`: `status`, `reason`, and `agents` from `herdr agent list`, the only authoritative source of who runs.
  Outside herdr the status is `skipped`.
- `todos`: your and your lane's open board items, most urgent first, with the repositories they touch.
- `inbox`: your unread briefs; read them with `agent_mail.py drain`.
- `rules`: the standing rules, one step to an item, and `fleet_rules`, which points to the safe-send and dispatch rules.
- `repos`: for each repository, its git state, the collisions with other agents' in-progress tasks, and its branch and worktree counts.
- `relays`: for the captain, the trusted relays and the routine work.
- `evergreen`: for the captain of a fleet with seats, the pool size, the wake discipline, and the raw-herdr audit, whose hits are listed under `unexplained` and `documented_exceptions` by `path:line`.
- `decision_log`: only when the work root has no decision log; it names the missing file and the command that creates it.
- `done`: the next step.
- `errors`, `summary`, and `Summary`: each failed section as `section`, `code`, and `message`; the counts; and the same count line as text.

A list longer than 20 items is cut, and `truncated` names the command that prints all of it.
A section that fails does not stop the others: kickoff prints every section it could build and exits `1`.
