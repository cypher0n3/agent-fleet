# Fleet Monitor Daemon Setup

## Overview

This document gives the steps to install, start, check, read, and stop the fleet-monitor daemon, the fleet's one service, as a systemd or launchd user service.
The budget watch, budget check-in, hygiene count, and seat watch run inside it as features the policy turns on and off.

A fleet that runs without the monitor on purpose records `setup.fleet_monitor: declined` in its fleet configuration, and the setup check stops reporting the unit until that setting is removed.
Rules behind these steps: [Fleet Daemon Rules](fleet-daemon-rules.md) and [Quartermaster Interfaces](quartermaster-interfaces.md).

## Paths

The fleet name comes from `--fleet <fleet>` or the `FLEET_MONITOR_FLEET` environment variable.

- Policy: `$XDG_CONFIG_HOME/agent-fleet/fleets/<fleet>/policy.yaml` (default `~/.config`), with the hang watch list `hang_watch.yaml` beside it.
- State: `state.yaml`, `wake_log.yaml`, `event_log.yaml`, and the default result files under `$XDG_STATE_HOME/fleet-monitor/<fleet>/` (default `~/.local/state`).
- Policy schema: `skills/agent-fleet/references/policy-schema.yaml`.

## Install

Write the policy first, then install the one daemon unit for your platform: the systemd user unit on Linux, or the [macOS user agent](#macos-user-agents).
No tool installs, starts, or enables the unit.

### Create the Policy

Start each captain with its work area, an absolute path.
That fills in the captain's name, the first of `captain`, `captain2`, and so on that no captain uses; its inbox, the work area's `layout.inbox`, by default `<work_area>/agents/<name>/_inbox`; and its `workspace_id` and `worker_workspace_id`, each the first of `w1`, `w2`, and so on that no captain uses.
No two captains may share a `worker_workspace_id`.
Renaming the captain with `set captains.0.name <name>` moves an inbox still at the derived default to the inbox of the new name; an inbox set by hand is kept.
Set a derived `captains.0.*` key afterward only to override it, then set the remaining keys:

```bash
export FLEET_MONITOR_FLEET=<fleet>
python3 ~/.agents/skills/agent-fleet/scripts/fleet_monitor_policy.py set captains.0.work_area /path/to/your/project
python3 ~/.agents/skills/agent-fleet/scripts/fleet_monitor_policy.py set work.todos agents/_data/todos.yaml
python3 ~/.agents/skills/agent-fleet/scripts/fleet_monitor_policy.py set gates.min_other_agents_working 1
```

Every other key has a default; set only what you change.

The `captains` list holds one entry per captain, addressed by index (`captains.0`, `captains.1`), and the `todos` path is relative to each captain's `work_area`.
Set `quartermaster` and `quartermaster_inbox` together in one call; a partial pair is refused:

```bash
python3 ~/.agents/skills/agent-fleet/scripts/fleet_monitor_policy.py set captains.0.quartermaster NAME captains.0.quartermaster_inbox PATH
```

The `prompt.*` keys are optional overrides of the wake body's pointer lines, and the fixed instructions live in the captain's `AGENTS.md` (see [`example-agents-md.md`](./example-agents-md.md)).
Set multi-line text from a file, one key at a time, and print the text a wake body carries:

```bash
python3 ~/.agents/skills/agent-fleet/scripts/fleet_monitor_policy.py set prompt.running_review --file running_review.txt
python3 ~/.agents/skills/agent-fleet/scripts/fleet_monitor_policy.py prompt
```

An existing policy keeps the text of every `prompt.*` key it already sets, so it does not pick up a newer default, such as the short "No idleness" rule, until you clear the key with `set prompt.<key> ''`.

Validate the policy:

```bash
python3 ~/.agents/skills/agent-fleet/scripts/fleet_monitor_policy.py check
```

### Install the Systemd User Unit

The daemon is one unit, `fleet-monitor@<fleet>.service`, and its instance name is the fleet name.
Install nothing else: the budget watch, budget check-in, hygiene count, and seat watch are features of that unit, switched in the policy's `features` block ([Features](#features)).
Render the unit from the template in `skills/agent-fleet/assets/units/` with `unit_templates.py`, which fills `__FLEET__`, `__HOME__`, `__XDG_STATE_HOME__`, and `__WATCHDOG_SECONDS__` from the policy and refuses an unknown or leftover placeholder.
Show the operator the rendered unit and the `systemctl --user` commands, and enable it only when the operator chooses.
Place it in `$XDG_CONFIG_HOME/systemd/user/` (default `~/.config/systemd/user/`).
The unit must see the same `XDG_STATE_HOME` as your shell; when the shell sets it, run `systemctl --user import-environment XDG_STATE_HOME` or set it in the unit.
The unit must also use the same `XDG_CONFIG_HOME` as the running herdr server; when they differ, set `HERDR_SOCKET_PATH` in the unit to the server's socket.
Never set `HERDR_ENV` in a unit; the daemon sends as an external caller, as [Safe-Send Integration](fleet-rules.md#safe-send-integration) describes.

The unit is `Type=notify`: the daemon reports `READY=1` once its policy and state load, and `WATCHDOG=1` after every tick and every 30 seconds through a planned wait.
`WatchdogSec` comes from `liveness.watchdog_seconds` (default three ticks, at least 60), and systemd restarts a daemon silent for that long.
A changed `watchdog_seconds` takes effect only on restart: re-render the unit, run `systemctl --user daemon-reload`, and restart the daemon with the operator's agreement.
There is no separate watchdog unit or timer.

Reload the user manager after placing the unit:

```bash
systemctl --user daemon-reload
```

#### Features

The policy's `features` block switches the jobs that run inside the daemon, each with `enabled` and, where it applies, an interval in minutes:

- `budget_watch`: runs `fleet-budget watch` every 5 minutes by default; on by default when the policy declares pools.
- `budget_check_in`: runs `fleet-budget check-in` every 60 minutes by default; on by default when the policy declares pools.
- `hygiene`: runs the repository hygiene count every 60 minutes by default.
- `seat_watch`: runs the seat watcher for the daemon's whole life.

A budget-only policy leaves `hygiene` and `seat_watch` off, and a policy that turns either on is refused at validation.
The setup check reports a policy that declares pools with `budget_watch` off as `wrong`.
Change a feature with `fleet_monitor_policy.py set features.<name>.enabled true`; the daemon applies the change at its next tick.

#### Replace Old Separate Units

A host that still runs the old separate units (`fleet-monitor-watchdog@`, `quartermaster-budget-watch@`, `quartermaster-budget-check-in@`, `quartermaster-hygiene@`, `quartermaster-seat-watch@`, or their launchd jobs) shows the operator the commands to stop, disable, and remove each, and runs them only when the operator agrees.
Stop an old budget watch before the daemon's `budget_watch` runs, so only one watch sends alerts.

#### Boot Order

The daemon unit orders itself after `herdr.service` and is wanted by `default.target`, so a herdr unit must not order itself after `default.target` (no `After=default.target` in `herdr.service`).
That forms an ordering cycle, and systemd breaks it at boot by dropping the start of herdr or of the daemon, which only the journal records.
The setup check's `daemon` area runs `systemd-analyze --user verify` and reports such a cycle.

The daemon finds `herdr_send.py` and `decision_log.py` under the first of `--agents-root <path>`, `$AGENTS_HOME`, the checkout `fleet_monitor.py` belongs to when its `skills/` holds both the herdr and decision-log skills, and `~/.agents`.
A tool missing from that root stops the daemon with exit status 78.

## Start and Enable

Start the daemon by hand:

```bash
systemctl --user start fleet-monitor@<fleet>.service
```

Starting it at login is a separate choice, made with `systemctl --user enable fleet-monitor@<fleet>.service`.

## macOS User Agents

One operator-installed user agent runs the daemon, with label `fleet-monitor.<fleet>`, `KeepAlive.SuccessfulExit=false`, and `ThrottleInterval=30`; the daemon's own stall guard ends the process with exit 1 when one tick's work runs longer than `liveness.watchdog_seconds`, so launchd restarts it.
[Liveness](fleet-daemon-rules.md#liveness) describes what the daemon reports and raises.
The agent runs the daemon with `--launchd`, so errors that normally exit 11 or 16 become exit 0.
The budget watch, check-in, hygiene count, and seat watch are [features](#features) of that one agent.

Render the plists outside `~/Library/LaunchAgents`, for example beside the fleet's policy.
The loop takes the XDG directories from your shell, so the jobs use the same `XDG_CONFIG_HOME` as a herdr server started from it; when they differ, set `HERDR_SOCKET_PATH` in the job to the server's socket.

```bash
set -eu
fleet=example
config_home="${XDG_CONFIG_HOME:-$HOME/.config}"
state_home="${XDG_STATE_HOME:-$HOME/.local/state}"
data_home="${XDG_DATA_HOME:-$HOME/.local/share}"
cache_home="${XDG_CACHE_HOME:-$HOME/.cache}"
jobs="$config_home/agent-fleet/fleets/$fleet/launchd"
fleet_state="$state_home/fleet-monitor/$fleet"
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
for job in fleet-monitor; do
  sed -e "s|@HOME@|$home_value|g" -e "s|@FLEET@|$fleet_value|g" \
      -e "s|@CONFIG_HOME@|$config_value|g" -e "s|@STATE_HOME@|$state_value|g" \
      -e "s|@DATA_HOME@|$data_value|g" -e "s|@CACHE_HOME@|$cache_value|g" \
      "$HOME/.agents/skills/agent-fleet/references/launchd/$job.plist" > "$jobs/$job.$fleet.plist"
  plutil -lint "$jobs/$job.$fleet.plist"
done
```

For a checkout outside `~/.agents`, adjust the template script paths before running the loop.
Never set `HERDR_ENV`; the daemon sends as an external caller.
Bootstrap the agent after its plist passes lint, then check the daemon and read its log:

```bash
launchctl bootstrap "gui/$(id -u)" "$jobs/fleet-monitor.$fleet.plist"
launchctl print "gui/$(id -u)/fleet-monitor.$fleet"
python3 "$HOME/.agents/skills/agent-fleet/scripts/fleet_monitor.py" status --fleet "$fleet"
tail -n 100 "$fleet_state/fleet-monitor.stderr.log"
```

To start the agent at login, keep its plist at `~/Library/LaunchAgents/fleet-monitor.<fleet>.plist`; bootstrap that path to start now, or leave it for the next login.
To move the agent between locations, boot its label out first, and never load two daemon instances for one fleet.
`launchctl bootout` returns before the job is gone, so wait until `launchctl print` no longer finds it before you bootstrap again.
This wait uses `/bin/sh` and BSD tools, gives up after 10 tries, and names the label that stayed loaded:

```sh
fleet=example
jobs="${XDG_CONFIG_HOME:-$HOME/.config}/agent-fleet/fleets/$fleet/launchd"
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

When a folder move hands a job to its helper and the helper fails, the move is put back and the next fleet tool writes `Note: could not finish moving ...`.
The manual fallback below supports only loaded jobs that are running and enabled; it refuses loaded idle or disabled jobs before any unload or folder move.
For a loaded idle job, use an operational fleet command so the maintained mover can perform the permitted RunAtLoad run and verify its return to idle at the new plist path.
An unreadable state also stops this fallback; only an explicit missing-service reply means unloaded.
The commands run in a subshell, so a stop ends the subshell and never the terminal.
Each attempted unload is recorded before calling bootout, since a failed or interrupted call may still unload its job.
On failure, restoration leaves an already running job alone, waits within the same bound for a terminating job to disappear, then bootstraps it from the old folder before the move or the new one after it.
An unreadable state, exhausted wait, or failed bootstrap reports that restoration failed:

```sh
(
set -eu
fleet=example
config="${XDG_CONFIG_HOME:-$HOME/.config}"
old="$config/fleet-monitor/$fleet"
new="$config/agent-fleet/fleets/$fleet"
domain="gui/$(id -u)"
disabled=$(launchctl print-disabled "$domain")
running=""
for plist in "$old"/launchd/*.plist; do
  label=$(basename "$plist" .plist)
  [ -f "$plist" ] || continue
  if state=$(launchctl print "$domain/$label" 2>&1); then
    case "$disabled" in *"\"$label\" => disabled"*|*"\"$label\" => true"*)
      echo "$label is loaded and disabled; use the fleet tool" >&2
      exit 1 ;;
    esac
    if printf '%s\n' "$state" | grep -q "$(printf '^\tstate = running$')"; then
      running="$running $label"
    else
      echo "$label is loaded but not running; use the fleet tool" >&2
      exit 1
    fi
  else
    code=$?
    if [ "$code" -ne 113 ] || ! printf '%s\n' "$state" | grep -q 'Could not find service'; then
      echo "cannot read $label; use the fleet tool" >&2
      exit 1
    fi
  fi
done
attempted=""
from="$old"
restore() {
  failed=0
  for done in $attempted; do
    tries=0
    while :; do
      if state=$(launchctl print "$domain/$done" 2>&1); then
        if printf '%s\n' "$state" | grep -q "$(printf '^\tstate = running$')"; then break; fi
      else
        code=$?
        if [ "$code" -eq 113 ] && printf '%s\n' "$state" | grep -q 'Could not find service'; then
          if ! launchctl bootstrap "$domain" "$from/launchd/$done.plist"; then
            echo "could not restore $done from $from" >&2
            failed=1
          fi
        else
          echo "cannot read $done during restoration" >&2
          failed=1
        fi
        break
      fi
      tries=$((tries + 1))
      if [ "$tries" -ge 30 ]; then
        echo "could not restore $done: it stayed loaded without running" >&2
        failed=1
        break
      fi
      sleep 1
    done
  done
  return "$failed"
}
trap restore EXIT
for label in $running; do
  attempted="$attempted $label"
  launchctl bootout "$domain/$label"
  tries=0
  while launchctl print "$domain/$label" >/dev/null 2>&1; do
    tries=$((tries + 1))
    if [ "$tries" -ge 30 ]; then
      echo "launchctl bootout left $label loaded; loading the stopped jobs again from $from" >&2
      exit 1
    fi
    sleep 1
  done
done
mkdir -p "$config/agent-fleet/fleets"
mv -n "$old" "$new"
[ ! -e "$old" ] || exit 1
[ -d "$new" ] || exit 1
from="$new"
for label in $running; do
  launchctl bootstrap "$domain" "$new/launchd/$label.plist"
done
trap - EXIT
)
```

For a move that already reached the new folder, use the maintained mover's recovery record rather than rerunning this old-folder fallback.

## Rename a Fleet

Stop the fleet's units and agents, look at the plan, then rename it:

```bash
python3 ~/.agents/skills/agent-fleet/scripts/fleet_agents.py fleet rename <old> <new> --dry-run
python3 ~/.agents/skills/agent-fleet/scripts/fleet_agents.py fleet rename <old> <new>
```

Then do each item of the printed `by_hand` list; it holds the unit commands for this host.
A rename that stops partway prints one command that finishes it and one that undoes it.
[Fleet Rename](../../../docs/specs/fleet-rename.md) lists what the command changes.

## Budget Watch and Check-In

The budget watch and the budget check-in are the daemon's `budget_watch` and `budget_check_in` [features](#features); they need no unit of their own.
Run them on the quartermaster's fleet, whose policy declares the shared pools.
The watch runs every five minutes by default; the check-in runs hourly and replaces the old pace result.
Both commands return 3 when a pool is stale or unknown, and keep that pool visible in their YAML output.
The setup check reports declared pools with `budget_watch` off.
On a host with no fleet, use the quartermaster's name as `<fleet>`; its policy holds only the `quartermaster` section and the budget, as [Budget-Only Policies](../../../docs/specs/fleet-budget.md#budget-only-policies) states, and the same one service runs under it with only the budget features on.

Turn them on, or change an interval:

```bash
python3 ~/.agents/skills/agent-fleet/scripts/fleet_monitor_policy.py set features.budget_watch.enabled true features.budget_check_in.enabled true
python3 ~/.agents/skills/agent-fleet/scripts/fleet_monitor_policy.py set features.budget_watch.every_minutes 5
```

Inspect a run in the daemon's journal, `journalctl --user -u fleet-monitor@<fleet>.service`, where each feature run logs `feature_start` and `feature_end` with the feature name.
A failed feature run is logged and reported without stopping the daemon or the other features.

### Switch Over From Another Watcher

Keep the existing watcher active while comparing a preview:

```bash
python3 ~/.agents/skills/agent-fleet/scripts/fleet_budget.py --fleet <fleet> watch --dry-run
```

Compare each pool's values, alert text, and recipients with the existing watcher, including a pool at its day's line.
The preview writes meter readings needed for the day line, sends nothing, and changes neither budget records nor watch markers or samples.
An alert already logged by this watch is marked `already_sent: true`.
Resolve discrepancies before switching.

Stop and disable the old watch and its hourly pace job using their own scheduler names.
Then turn on the budget features above, run a live tick by hand, and inspect delivery outcomes:

```bash
python3 ~/.agents/skills/agent-fleet/scripts/fleet_budget.py --fleet <fleet> watch
python3 ~/.agents/skills/agent-fleet/scripts/fleet_budget.py --fleet <fleet> check-in
```

Read `budget-watch.yaml` under `$XDG_STATE_HOME/quartermaster/` (default `~/.local/state/quartermaster/`) for delivery outcomes.
Blocked prompts and failed urgent pushes are retried on the next tick until settled or the local day ends.
Configure the role holder's `operator_inbox` before a live run; `urgent_push` is optional and runs without a shell with a 30-second timeout.
For a rollback, set `features.budget_watch.enabled` and `features.budget_check_in.enabled` to false before restoring the old jobs, so only one watch sends alerts.

## Check Status

Check the service and the daemon's heartbeat:

```bash
systemctl --user status fleet-monitor@<fleet>.service
python3 ~/.agents/skills/agent-fleet/scripts/fleet_monitor.py status --fleet <fleet>
```

`status` prints YAML with the heartbeat, its age, whether it is stale, the herdr unit's state, and, under `notify`, the resolved notification mode and any notifier problem, and, under `notes`, the agent notes sent and held in the last 24 hours.
It exits 0 when the heartbeat is fresh, 3 when it is stale, absent, or unreadable, and 1 on a bad fleet name or policy; [Heartbeat](fleet-daemon-rules.md#heartbeat) defines stale.

Set desktop notifications to `auto`, `on`, or `off`; the other `notify` keys and the note limits are in `policy-schema.yaml`:

```bash
python3 ~/.agents/skills/agent-fleet/scripts/fleet_monitor_policy.py set notify.desktop auto
```

## Read Logs

Read the service journal, recent or live:

```bash
journalctl --user -u fleet-monitor@<fleet>.service -n 50
journalctl --user -f -u fleet-monitor@<fleet>.service
```

Read the daemon's per-tick decisions, a YAML list whose keys [Tick Log](fleet-daemon-rules.md#tick-log) lists:

```bash
tail -50 "${XDG_STATE_HOME:-$HOME/.local/state}/fleet-monitor/<fleet>/wake_log.yaml"
```

The event log, `$XDG_STATE_HOME/fleet-monitor/<fleet>/event_log.yaml`, holds degraded states and notification results; [Quartermaster Interfaces](./quartermaster-interfaces.md#event-log) gives its format.
Daemon alerts (`daemon-restarted:<fleet>`, `herdr-unreachable:<fleet>`) are files in the policy's `operator_inbox`, else the `operator_inbox` of a configured quartermaster or, by default, of the admiral, else cards in the first captain's decision log, as [Liveness](fleet-daemon-rules.md#liveness) describes.
Read a long wake file named in a wake with `agent_mail.py drain` or `read`, which moves it to the inbox's `read/` directory.

## Change the Policy

Change settings with `set`; several KEY VALUE pairs in one call are validated together, and the daemon picks up the change at its next tick:

```bash
python3 ~/.agents/skills/agent-fleet/scripts/fleet_monitor_policy.py set gates.min_other_agents_working 5
python3 ~/.agents/skills/agent-fleet/scripts/fleet_monitor_policy.py set tick_seconds 300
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
5. Exit status 78 is a configuration-fatal stop, such as a missing tool, an invalid policy, or a herdr skill without `--external-caller`, and systemd does not restart it; fix the cause from the journal, then start the service again.

While herdr is down or the captain is missing, the daemon keeps running, skips ticks, and resumes by itself.
A second seat watcher that finds the fleet's lock held exits 3, as [Hang Watch and Seat Watch](fleet-daemon-rules.md#hang-watch-and-seat-watch) describes.

If wakes are not delivered:

1. Check the skip reasons in `wake_log.yaml`.
2. Check the captain is in its herdr workspace: `herdr agent list`
3. Check the cooldown and rate-limit settings.
4. Test a manual send: `python3 ~/.agents/skills/herdr/scripts/herdr_send.py check captain`

To test a wake the way the daemon sends it, run this from a shell outside any herdr pane; exit 0 means delivered:

```bash
python3 ~/.agents/skills/herdr/scripts/herdr_send.py prompt captain \
  --text 'WAKE: manual check / Wake id: smoke-test / Standing instructions: see AGENTS.md "Handling a WAKE".' \
  --external-caller --from fleet-monitor@<fleet> --wait 0 --no-handoff --yaml
```

If wakes are delivered but ignored:

1. Check the captain's input box is empty and the captain is not compacting.
2. Look up the `herdr_send.py` exit codes in `wake_log.yaml` in the exit-code list in [`herdr_send.py` Exit Codes](fleet-daemon-rules.md#herdr_sendpy-exit-codes).
3. Print the wake text: `python3 ~/.agents/skills/agent-fleet/scripts/fleet_monitor_policy.py prompt`

## Meter Command Changes

Set meter commands in the quartermaster's pool declarations with `fleet_monitor_policy.py set budget.pools.<index>.meter.command '<executable>,<switch>,<value>'`.
The operator may set any command from outside herdr.
A pane caller must be the configured quartermaster, and its command must pass the shipped [meter allowlist](meter-allowlist.yaml); executable paths resolve by base name on the installed path, and switches match exactly.
The skill ships no meter reader, so the allowlist has no entries; only the operator sets meter commands until a reader is added.
Every meter command change is recorded as `METER-COMMAND` in the quartermaster's event log.
Existing operator commands keep running without an allowlist check on reads.

### Worked Example: A Grok Pool

Grok's weekly limit fits one pool with a 168-hour window:

```yaml
budget:
  pools:
    - name: grok
      window_hours: 168
      members:
        - agent_kind: grok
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

The example sets no `meter.timeout_seconds`.
Every member names the `grok` kind, whose built-in `meter_timeout_seconds` is 70, so the watch waits 70 seconds.
`grok usage --json` takes up to about 30 seconds, and a reader that stops it at 60 still reports its own error before the watch gives up.

Use `fleet_budget.py add grant <pool> <amount> --until <time> --quartermaster-call` for a non-money grant from the quartermaster's pane.
The policy `grant` subcommands and `budget.grants` are retired; grant history lives in the budget record store.
