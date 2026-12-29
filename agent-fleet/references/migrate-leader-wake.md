# Replacing an Old Leader-Wake Install

## Names and Timing

Use these steps immediately after updating the checkout, because the old units' scripts are gone.
`leader_wake.py` and `leader_wake_policy.py` become `fleet_monitor.py` and `fleet_monitor_policy.py`; `leader_wake_watchdog.py` has no replacement, because the daemon reports its own liveness.
The `leader-wake` config root becomes the fleets folder `agent-fleet/fleets` under `${XDG_CONFIG_HOME:-~/.config}`; the state root and daemon unit prefix become `fleet-monitor`, and the sender name is `fleet-monitor@<fleet>`; the old watchdog unit and timer are removed and not replaced, and `LEADER_WAKE_FLEET` becomes `FLEET_MONITOR_FLEET`.

Each captain must set `quartermaster` and `quartermaster_inbox` together in one `set` call, or omit both; existing inbox-only policies now fail validation, so run `fleet_monitor_policy.py set captains.<index>.quartermaster NAME captains.<index>.quartermaster_inbox PATH` before restarting.

## Manual Systemd Replacement

Set the fleet name, omit absent units, and stop any other job writing this fleet's config or state during the move.
Remove shared old templates only after their last old fleet is stopped; the new config/state destinations must be absent.

```bash
set -eu
fleet=example
fleet_config="${XDG_CONFIG_HOME:-$HOME/.config}"
fleet_state="${XDG_STATE_HOME:-$HOME/.local/state}"
fleet_units="$fleet_config/systemd/user"
fleet_skill="$HOME/.agents/skills/agent-fleet"
systemctl --user disable --now "leader-wake-watchdog@$fleet.timer"
systemctl --user stop "leader-wake-watchdog@$fleet.service"
systemctl --user disable --now "leader-wake@$fleet.service"
if pgrep -af '[l]eader_wake.py|[l]eader_wake_watchdog.py'; then
  echo "Inspect the listed processes; stop this fleet's old processes before continuing." >&2
  exit 1
fi
test -d "$fleet_config/leader-wake/$fleet" && test ! -e "$fleet_config/agent-fleet/fleets/$fleet" &&
  test -d "$fleet_state/leader-wake/$fleet" && test ! -e "$fleet_state/fleet-monitor/$fleet" || {
  echo "An old folder is missing or a new one already exists; inspect both paths before continuing." >&2
  exit 1
}
mkdir -p "$fleet_config/agent-fleet/fleets" "$fleet_state/fleet-monitor"
mv -n "$fleet_config/leader-wake/$fleet" "$fleet_config/agent-fleet/fleets/$fleet"
mv -n "$fleet_state/leader-wake/$fleet" "$fleet_state/fleet-monitor/$fleet"
test ! -e "$fleet_config/leader-wake/$fleet" && test -d "$fleet_config/agent-fleet/fleets/$fleet" || {
  echo "Config move incomplete; inspect both paths before continuing." >&2
  exit 1
}
test ! -e "$fleet_state/leader-wake/$fleet" && test -d "$fleet_state/fleet-monitor/$fleet" || {
  echo "State move incomplete; inspect both paths before continuing." >&2
  exit 1
}
unset LEADER_WAKE_FLEET
export FLEET_MONITOR_FLEET="$fleet"
python3 "$fleet_skill/scripts/fleet_monitor_policy.py" show
# For each live policy value holding an old path, substitute its actual key and new path:
python3 "$fleet_skill/scripts/fleet_monitor_policy.py" set '<path-key>' '<new-path>'
python3 "$fleet_skill/scripts/fleet_monitor_policy.py" check
rm "$fleet_units/leader-wake@.service" "$fleet_units/leader-wake-watchdog@.service" "$fleet_units/leader-wake-watchdog@.timer"
cp "$fleet_skill/references/systemd/fleet-monitor@.service" "$fleet_units/"
systemctl --user daemon-reload
systemctl --user start "fleet-monitor@$fleet.service"
python3 "$fleet_skill/scripts/fleet_monitor.py" status --fleet "$fleet"
```

The one `fleet-monitor@<fleet>` unit also runs the budget, hygiene, and seat-watch jobs as policy features, so no other unit is installed.
Require a fresh heartbeat before leaving; enable the new daemon at login only if wanted.
After the new daemon is healthy, list open decision cards whose key starts with `leader-wake:` and close those that no longer apply; `no-idle:` and `herdr-unreachable:` keys are unchanged, and an open `daemon-stale:` card is closed, since the daemon now raises `daemon-restarted:<fleet>` itself.

## Manual macOS Replacement

Stop any manually run old daemon and other writers first; omit bootout only if the old watchdog job is already unloaded.
These commands use BSD-compatible moves, refuse existing destinations before moving either folder, and remove the old watchdog's login plist only after the move succeeds:

```bash
set -eu
fleet=example
fleet_config="${XDG_CONFIG_HOME:-$HOME/.config}"
fleet_state="${XDG_STATE_HOME:-$HOME/.local/state}"
fleet_skill="$HOME/.agents/skills/agent-fleet"
launchctl bootout "gui/$(id -u)/leader-wake-watchdog.$fleet"
test -d "$fleet_config/leader-wake/$fleet"
test ! -e "$fleet_config/agent-fleet/fleets/$fleet"
test -d "$fleet_state/leader-wake/$fleet"
test ! -e "$fleet_state/fleet-monitor/$fleet"
mkdir -p "$fleet_config/agent-fleet/fleets" "$fleet_state/fleet-monitor"
mv -n "$fleet_config/leader-wake/$fleet" "$fleet_config/agent-fleet/fleets/$fleet"
test ! -e "$fleet_config/leader-wake/$fleet"
test -d "$fleet_config/agent-fleet/fleets/$fleet"
mv -n "$fleet_state/leader-wake/$fleet" "$fleet_state/fleet-monitor/$fleet"
test ! -e "$fleet_state/leader-wake/$fleet"
test -d "$fleet_state/fleet-monitor/$fleet"
rm -f "$HOME/Library/LaunchAgents/leader-wake-watchdog.$fleet.plist"
unset LEADER_WAKE_FLEET
export FLEET_MONITOR_FLEET="$fleet"
python3 "$fleet_skill/scripts/fleet_monitor_policy.py" show
# Update any policy path values that still name the old folders before validating:
python3 "$fleet_skill/scripts/fleet_monitor_policy.py" check
```

If a move fails, leave new jobs unloaded and inspect both locations; finish the move or restore moved folders to absent old paths before restarting the old setup.
Then prepare the one [macOS user agent](fleet-monitor-setup.md#macos-user-agents) for the daemon, preserving the shell's XDG overrides and the operator's manual-start or login-start choice; replace any other saved old watchdog plist before reusing it.
Require a fresh new-daemon heartbeat and perform the old-card cleanup above.
