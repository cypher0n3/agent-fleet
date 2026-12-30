# Fleet Monitor Daemon Setup

## Overview

This document gives the steps to install, start, check, read, and stop the fleet-monitor daemon, the fleet's one service, as a systemd or launchd user service.
The budget watch, budget check-in, hygiene count, and seat watch run inside it as features with no switches.

A fleet that runs without the monitor on purpose records `setup.fleet_monitor: declined` in its fleet configuration, and the setup check stops reporting the unit until that setting is removed.
Rules behind these steps: [Fleet Daemon Rules](fleet-daemon-rules.md) and [Quartermaster Interfaces](quartermaster-interfaces.md).

## Paths

The fleet name comes from the `FLEET_MONITOR_FLEET` environment variable; the tools take no fleet switch.

- Policy: `policy.yaml` and `policy-schema.yaml` in the fleet's folder, beside `fleet-config.yaml` (the folder `fleets.yaml` names for the fleet).
- State: `state.yaml`, the lock files, and the policy backups under `$XDG_STATE_HOME/agent-fleet/<fleet>/` (default `~/.local/state`); history goes to the system log.
- Policy schema: `policy-schema.yaml`, seeded beside the policy.

## Install

Write the policy first, then install the one daemon unit for your platform: the systemd user unit on Linux, or the [macOS user agent](#macos-user-agents).
No tool installs, starts, or enables the unit.

### Create the Policy

Start each captain with its work area, an absolute path.
That fills in the captain's name, the first of `captain`, `captain2`, and so on that no captain uses, and its `workspace_id` and `worker_workspace_id`, each the first of `w1`, `w2`, and so on that no captain uses.
No two captains may share a `worker_workspace_id`.
Every agent inbox is resolved from its name, so renaming the captain needs no inbox key.
Set a derived `captains.0.*` key afterward only to override it, then set the remaining keys:

```bash
export FLEET_MONITOR_FLEET=<fleet>
python3 ~/.agents/skills/agent-fleet/scripts/fleet_monitor_policy.py set captains.0.work_area /path/to/your/project
python3 ~/.agents/skills/agent-fleet/scripts/fleet_monitor_policy.py set gates.min_other_agents_working 1
```

Every other key has a default; set only what you change.

The `captains` list holds one entry per captain, addressed by index (`captains.0`, `captains.1`), and the board is `agents/_data/todos.yaml` unless the fleet configuration's `paths.todos` says otherwise.
Name the agents that act as quartermaster in the `quartermasters` list.

The `prompt.*` keys add optional text before or after the wake body, and the fixed instructions live in the captain's `AGENTS.md` (see [`example-agents-md.md`](./example-agents-md.md)).
Set multi-line text from a file, one key at a time, and print the text a wake body carries:

```bash
python3 ~/.agents/skills/agent-fleet/scripts/fleet_monitor_policy.py set prompt.append --file extra.txt
python3 ~/.agents/skills/agent-fleet/scripts/fleet_monitor_policy.py prompt
```

A removed `prompt.*` key reads as empty; the built-in wake text carries the short "No idleness" rule.

Validate the policy:

```bash
python3 ~/.agents/skills/agent-fleet/scripts/fleet_monitor_policy.py check
```

### Install the Systemd User Unit

The daemon is one unit, `fleet-monitor@<fleet>.service`, and its instance name is the fleet name.
Install nothing else: the budget watch, budget check-in, hygiene count, and seat watch are features of that unit, which have no switches ([Features](#features)).
Render the unit from the template in `agent-fleet/assets/units/` with `unit_templates.py`, which fills `__FLEET__`, `__HOME__`, `__XDG_STATE_HOME__`, and `__WATCHDOG_SECONDS__` (the constant 300) and refuses an unknown or leftover placeholder.
Show the operator the rendered unit and the `systemctl --user` commands, and enable it only when the operator chooses.
Place it in `$XDG_CONFIG_HOME/systemd/user/` (default `~/.config/systemd/user/`).
The unit must see the same `XDG_STATE_HOME` as your shell; when the shell sets it, run `systemctl --user import-environment XDG_STATE_HOME` or set it in the unit.
The unit must also use the same `XDG_CONFIG_HOME` as the running herdr server; when they differ, set `HERDR_SOCKET_PATH` in the unit to the server's socket.
Never set `HERDR_ENV` in a unit; the daemon sends from outside any pane, as [Safe-Send Integration](fleet-rules.md#safe-send-integration) describes.

The unit is `Type=notify`: the daemon reports `READY=1` once its policy and state load, and `WATCHDOG=1` after every tick and every 30 seconds through a planned wait.
`WatchdogSec` is the constant 300, and systemd restarts a daemon silent for that long.
There is no separate watchdog unit or timer.
Render the notify unit `fleet-monitor-down@<fleet>.service` from the same templates and set `OnFailure=` of the daemon unit to it; it sends the emergency notification when systemd gives up restarting the daemon.

Reload the user manager after placing the unit:

```bash
systemctl --user daemon-reload
```

#### Features

The jobs that run inside the daemon have no switches and no policy block:

- `budget_watch`: runs `fleet-budget watch` every `budget.watch_minutes` (default 5) when the policy declares pools.
- `budget_check_in`: runs `fleet-budget check-in` every `budget.check_in_minutes` (default 60) when the policy declares pools.
- `hygiene`: runs the repository hygiene count every 60 minutes.
- `seat_watch`: runs the seat watcher for the daemon's whole life.

A budget-only policy runs neither `hygiene` nor `seat_watch`.

#### Boot Order

The daemon unit orders itself after `herdr.service` and is wanted by `default.target`, so a herdr unit must not order itself after `default.target` (no `After=default.target` in `herdr.service`).
That forms an ordering cycle, and systemd breaks it at boot by dropping the start of herdr or of the daemon, which only the journal records.
The setup check's `daemon` area runs `systemd-analyze --user verify` and reports such a cycle.

The daemon resolves the absolute path of each tool it runs once at start and exits with status 16 when one is missing.

## Start and Enable

Start the daemon by hand:

```bash
systemctl --user start fleet-monitor@<fleet>.service
```

Starting it at login is a separate choice, made with `systemctl --user enable fleet-monitor@<fleet>.service`.

## macOS User Agents

One operator-installed user agent runs the daemon, with label `fleet-monitor.<fleet>`, `KeepAlive.SuccessfulExit=false`, and `ThrottleInterval=30`; the daemon's own stall guard ends the process with exit 1 when one tick's work runs longer than 300 seconds, so launchd restarts it.
[Liveness](fleet-daemon-rules.md#liveness) describes what the daemon reports and raises.
The agent runs the daemon with `--launchd`, so errors that normally exit 11 or 16 become exit 0.
The budget watch, check-in, hygiene count, and seat watch are [features](#features) of that one agent.
A second small job, `fleet-monitor-check` (`StartInterval` 300), reads the heartbeat and sends the emergency notification when it is stale by more than two tick intervals.

Render the plists outside `~/Library/LaunchAgents`, into `launchd/` under the fleet's state folder.
The loop takes the XDG directories from your shell, so the jobs use the same `XDG_CONFIG_HOME` as a herdr server started from it; when they differ, set `HERDR_SOCKET_PATH` in the job to the server's socket.

```bash
set -eu
fleet=example
config_home="${XDG_CONFIG_HOME:-$HOME/.config}"
state_home="${XDG_STATE_HOME:-$HOME/.local/state}"
data_home="${XDG_DATA_HOME:-$HOME/.local/share}"
cache_home="${XDG_CACHE_HOME:-$HOME/.cache}"
fleet_state="$state_home/agent-fleet/$fleet"
jobs="$fleet_state/launchd"
mkdir -p "$jobs" "$fleet_state"
plist_value() {
  printf '%s' "$1" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g' -e 's/\\/\\\\/g' -e 's/[&|]/\\&/g'
}
home_value=$(plist_value "$HOME")
fleet_value=$(plist_value "$fleet")
config_value=$(plist_value "$config_home")
state_value=$(plist_value "$state_home")
data_value=$(plist_value "$data_home")
cache_value=$(plist_value "$cache_home")
for job in fleet-monitor fleet-monitor-check; do
  sed -e "s|@HOME@|$home_value|g" -e "s|@FLEET@|$fleet_value|g" \
      -e "s|@CONFIG_HOME@|$config_value|g" -e "s|@STATE_HOME@|$state_value|g" \
      -e "s|@DATA_HOME@|$data_value|g" -e "s|@CACHE_HOME@|$cache_value|g" \
      "$HOME/.agents/skills/agent-fleet/assets/units/$job.plist" > "$jobs/$job.$fleet.plist"
  plutil -lint "$jobs/$job.$fleet.plist"
done
```

For a checkout outside `~/.agents`, adjust the template script paths before running the loop.
Never set `HERDR_ENV`; the daemon sends from outside any pane.
Bootstrap the agent after its plist passes lint, then check the daemon and read its log:

```bash
launchctl bootstrap "gui/$(id -u)" "$jobs/fleet-monitor.$fleet.plist"
launchctl print "gui/$(id -u)/fleet-monitor.$fleet"
python3 "$HOME/.agents/skills/agent-fleet/scripts/fleet_monitor.py" status
tail -n 100 "$fleet_state/fleet-monitor.stderr.log"
```

To start the agent at login, keep its plist at `~/Library/LaunchAgents/fleet-monitor.<fleet>.plist`; bootstrap that path to start now, or leave it for the next login.
To move the agent between locations, boot its label out first, and never load two daemon instances for one fleet.
`launchctl bootout` returns before the job is gone, so wait until `launchctl print` no longer finds it before you bootstrap again.
This wait uses `/bin/sh` and BSD tools, gives up after 10 tries, and names the label that stayed loaded:

```sh
fleet=example
jobs="${XDG_STATE_HOME:-$HOME/.local/state}/agent-fleet/$fleet/launchd"
job=fleet-monitor
label="gui/$(id -u)/$job.$fleet"
launchctl bootout "$label"
tries=0
while launchctl print "$label" >/dev/null 2>&1; do
  tries=$((tries + 1))
  if [ "$tries" -ge 10 ]; then
    echo "launchctl bootout left $label loaded" >&2
    exit 1
  fi
  sleep 1
done
launchctl bootstrap "gui/$(id -u)" "$jobs/$job.$fleet.plist"
```

To stop a job and keep it unloaded, run the same bootout, then remove its login plist.
After fixing a configuration-fatal cause shown in stderr, start a daemon that is still loaded with `launchctl kickstart "gui/$(id -u)/fleet-monitor.$fleet"`.

## Rename a Fleet

Stop the fleet's units and agents, look at the plan, then rename it:

```bash
python3 ~/.agents/skills/agent-fleet/scripts/fleet_agents.py fleet rename <old> <new> --dry-run
python3 ~/.agents/skills/agent-fleet/scripts/fleet_agents.py fleet rename <old> <new>
```

Then do each item of the printed `by_hand` list; it holds the unit commands for this host.
A rename that stops partway prints one command that finishes it and one that undoes it.
[Fleet Rename](../../docs/specs/agent-fleet.md#fleet-rename) lists what the command changes.

## Budget Watch and Check-In

The budget watch and the budget check-in are the daemon's `budget_watch` and `budget_check_in` [features](#features); they need no unit of their own.
Run them on the quartermaster's fleet, whose policy declares the shared pools.
The watch runs every five minutes by default; the check-in runs hourly and replaces the old pace result.
Both commands exit 1 when a pool is stale or unknown, and keep that pool visible in their YAML output.
On a host with no fleet, use the quartermaster's name as `<fleet>`; its policy holds only `quartermasters` and the budget, as [Pools in Policy](../../docs/specs/fleet-budget.md#pools-in-policy) states, and the same one service runs under it with only the budget features on.

Change an interval:

```bash
python3 ~/.agents/skills/agent-fleet/scripts/fleet_monitor_policy.py set budget.watch_minutes 5
```

Inspect a run in the daemon's journal, `journalctl --user -u fleet-monitor@<fleet>.service`, where each feature run logs `feature_start` and `feature_end` with the feature name.
A failed feature run is logged and reported without stopping the daemon or the other features.

### Switch Over From Another Watcher

Keep the existing watcher active while comparing a preview:

```bash
python3 ~/.agents/skills/agent-fleet/scripts/fleet_budget.py watch --dry-run
```

Compare each pool's values, alert text, and recipients with the existing watcher, including a pool at its day's line.
The preview writes meter readings needed for the day line, sends nothing, and changes neither budget records nor watch markers or samples.
An alert already logged by this watch is marked `already_sent: true`.
Resolve discrepancies before switching.

Stop and disable the old watch and its hourly pace job using their own scheduler names.
Then run a live tick by hand, and inspect delivery outcomes:

```bash
python3 ~/.agents/skills/agent-fleet/scripts/fleet_budget.py watch
python3 ~/.agents/skills/agent-fleet/scripts/fleet_budget.py check-in
```

Read the `notify` events in the system log for delivery outcomes.
Configure `urgent_push` before a live run if the operator wants phone alerts ([Push Setups](push-setups.md)); it runs without a shell.
For a rollback, stop the daemon before restoring the old jobs, so only one watch sends alerts.

## Check Status

Check the service and the daemon's heartbeat:

```bash
systemctl --user status fleet-monitor@<fleet>.service
python3 ~/.agents/skills/agent-fleet/scripts/fleet_monitor.py status
```

`status` prints YAML with the heartbeat, its age, whether it is stale, the resolved notification mode and reason, any notifier problem, and the counts of agent notes shown and held in the last 24 hours.
It exits 0 when the heartbeat is fresh, 1 when it is stale, absent, or unreadable, 2 on a bad fleet name, and 16 on a bad policy; [Heartbeat](fleet-daemon-rules.md#heartbeat) defines stale.

The desktop is detected automatically; `status` shows the reason when it is off.
The channels each window allows are the `notify.fire` and `notify.emergency` keys in `policy-schema.yaml`.

## Read Logs

Read the service journal, recent or live:

```bash
journalctl --user -u fleet-monitor@<fleet>.service -n 50
journalctl --user -f -u fleet-monitor@<fleet>.service
```

Each tick logs one structured line to the same journal (on macOS, the unified log); [Tick Log](fleet-daemon-rules.md#tick-log) lists its keys.
Degraded states, notification results, and daemon alerts (`daemon_restarted`, `herdr_unreachable`) are lines there too, and urgent or emergency ones also raise a notification, as [Liveness](fleet-daemon-rules.md#liveness) describes.
No history file exists.
Read a long wake file named in a wake with `agent_mail.py drain` or `read`, which moves it to the inbox's `read/` directory.

## Change the Policy

Change settings with `set`; several KEY VALUE pairs in one call are validated together, and the daemon picks up the change at its next tick:

```bash
python3 ~/.agents/skills/agent-fleet/scripts/fleet_monitor_policy.py set gates.min_other_agents_working 5
python3 ~/.agents/skills/agent-fleet/scripts/fleet_monitor_policy.py set wake_delay_minutes 10
```

View the policy, or one key:

```bash
python3 ~/.agents/skills/agent-fleet/scripts/fleet_monitor_policy.py show
python3 ~/.agents/skills/agent-fleet/scripts/fleet_monitor_policy.py get gates.min_other_agents_working
```

## Stop

Stop the daemon, and disable start at login if you enabled it:

```bash
systemctl --user stop fleet-monitor@<fleet>.service
systemctl --user disable fleet-monitor@<fleet>.service
```

The daemon finishes the send under way, saves its state, and exits 0.

## Troubleshooting

If the service fails to start:

1. Check the policy: `python3 ~/.agents/skills/agent-fleet/scripts/fleet_monitor_policy.py check`
2. Check herdr is running: `herdr status`
3. Check the journal: `journalctl --user -u fleet-monitor@<fleet>.service -n 100`
4. Check that the work area and the todos board exist at the configured paths.
5. Exit status 16 is a configuration-fatal stop, such as a missing tool or an invalid policy, and systemd does not restart it; fix the cause from the journal, then start the service again.

While herdr is down or the captain is missing, the daemon keeps running, skips ticks, and resumes by itself.
A second seat watcher that finds the fleet's lock held exits 12, as [Hang Watch and Seat Watch](fleet-daemon-rules.md#hang-watch-and-seat-watch) describes.

If wakes are not delivered:

1. Check the skip codes in the tick lines of the journal.
2. Check the captain is in its herdr workspace: `herdr agent list`
3. Check the cooldown setting (`prompting.cooldown_seconds`).
4. Test a manual send: `python3 ~/.agents/skills/herdr/scripts/herdr_send.py check captain`

To test a wake the way the daemon sends it, run this from a shell outside any herdr pane with `AGENT_FLEET_AGENT=fleet-monitor` and `FLEET_MONITOR_FLEET` set; exit 0 means delivered:

```bash
python3 ~/.agents/skills/herdr/scripts/herdr_send.py prompt captain \
  --text 'WAKE: manual check / Wake id: smoke-test / Standing instructions: see AGENTS.md "Handling a WAKE".' \
  --wait 0 --no-handoff
```

If wakes are delivered but ignored:

1. Check the captain's input box is empty and the captain is not compacting.
2. Look up the send outcome in the tick line and in [`herdr_send.py` Outcomes](fleet-daemon-rules.md#herdr_sendpy-outcomes).
3. Print the wake text: `python3 ~/.agents/skills/agent-fleet/scripts/fleet_monitor_policy.py prompt`

## Meter Command Changes

Set meter commands in the quartermaster's pool declarations with `fleet_monitor_policy.py set budget.pools.<index>.meter.command '<executable>,<switch>,<value>'`.
The operator may set any command from outside herdr.
A pane caller must be the configured quartermaster, and its command must pass the shipped [meter allowlist](meter-allowlist.yaml); executable paths resolve by base name on the installed path, and switches match exactly.
The skill ships no meter reader, so the allowlist has no entries; only the operator sets meter commands until a reader is added.
Every meter command change is logged as a `meter_command` event.
Existing operator commands keep running without an allowlist check on reads.

### Worked Example: A Grok Pool

Grok's weekly limit fits one pool; the meter prints the window start and reset:

```yaml
budget:
  pools:
    - name: grok
      members:
        - harness: grok
      meter:
        command:
          - grok-meter
```

`grok-meter` is a small reader the operator writes and installs on the path; the skill does not ship it.
It runs Grok's own `grok usage --json` with a fixed argv, no shell, and stdin closed, and it never reads Grok's credential files, leaving sign-in to the `grok` tool.
It maps the JSON that command prints to the meter's YAML keys:

- `usedPercent` becomes `used_percent`.
- `resetsAt` becomes `resets_at`, as a UTC timestamp.
- `resetsAt` minus 168 hours becomes `window_start`.
- A `status` that does not report success, or a `partialFailure` of true, makes the reader exit non-zero, so the reading is unreadable.
- `plan` and `period` are not mapped; check them by hand when the plan changes.
- `payAsYouGo` (`mode` and `usedCents`) is not mapped; paid spend needs its own amount pool and meter.

Use `fleet_budget.py add grant <pool> <amount> --until <time>` for a non-money grant from the quartermaster's pane.
Grants are budget records; the policy holds none.
