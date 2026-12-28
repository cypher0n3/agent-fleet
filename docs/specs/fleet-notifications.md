# Desktop Notifications

## Overview

This specification defines the desktop notifications the fleet daemon and the outside watchdog send, the notifier module, the notify policy, and how a failed notification is recorded.
The requirements live in [Agent Fleet Coordination Requirements](../requirements/agent-fleet-requirements.md), and those of [Agent Notes](#agent-notes) are in [Agent Note Requirements](../requirements/agent-notes-requirements.md).

Traces To: R-FLEET-063, R-FLEET-162 through R-FLEET-171

## Triggers

The daemon and the outside watchdog send one desktop notification whenever they raise any operator card or alert, once per episode and never per tick, so a new type of card or alert is covered by default.
The current types, as examples, are:

- the escalation ladder's operator rung for a captain;
- a hung or missing captain episode, including `ambiguous_captain`;
- a `stuck-input` card;
- the quartermaster ladder's operator alert;
- the outside watchdog's stale-heartbeat, daemon-down, and herdr-unreachable alerts.

The end of a missing-captain episode and the end of a watchdog episode each send one `recovered` notification.
The card stays the record of truth.
Changed: a notification carries real detail, as [Notifications Carry Detail](#notifications-carry-detail) describes, and does not only point to the card.

The notifier's result is recorded for each card or alert as a `notify` event with `data.key`, the key of the card or alert, and `data.result` of `sent`, `failed`, or `skipped`, with the cause as a code in `data.cause` and the text in `detail`, because the decision log has no command to annotate an existing card.
A failed notification is never treated as delivered, and a skipped one is not either.
`notify.quiet_hours` (mapping, optional, with `start` and `end` as local `HH:MM` strings) suppresses notifications, recorded as a `skipped` result with the cause `quiet_hours`, except those for the daemon-down and herdr-unreachable alerts.

## Notifier Module

One notifier module in the agent-fleet library, used by the daemon and the watchdog, builds and runs the platform command:

- Linux, on KDE Plasma, GNOME, or Omarchy's Hyprland with mako, which all implement the freedesktop notification specification over the session D-Bus: `notify-send`, with `--urgency` from `notify.urgency` when set.
- macOS: `osascript` with a fixed script read by `on run argv`, and the title and body passed as separate arguments and never interpolated into the script.
- Windows under WSL, detected by `WSL_DISTRO_NAME` or `microsoft` in `/proc/sys/kernel/osrelease`, when no freedesktop server is reachable: a toast through WSL interop, `powershell.exe -NoProfile -NonInteractive -Command <fixed script>`, where the fixed script uses the built-in `Windows.UI.Notifications` toast API and decodes the title and body from UTF-8 base64 arguments, so untrusted text is never interpolated into PowerShell.
- Native Windows without WSL is out of scope, and so is a desktop with no freedesktop notification server outside WSL: no desktop notification, and `auto` quietly resolves to off.
  Under WSL, disabled interop or a missing `powershell.exe` also resolves `auto` to off, with the reason in the status output.

Every platform command runs as an argv list without a shell and is killed after a short timeout of 5 seconds.
The title names the fleet, and the body names the captain and the card's one-line reason and says where the card is, for example the fleet's decision log and the card's key.
Changed: the title and body follow [Notifications Carry Detail](#notifications-carry-detail).
Every value passes through the same `one_line` sanitizer as the wake and is capped at 200 characters for the title and 400 for the body.
For `notify-send`, `&`, `<`, and `>` in the title and body are written as `&amp;`, `&lt;`, and `&gt;`, because desktops such as KDE Plasma render body markup; `osascript` and the WSL toast take the text as it is.

## Policy and Environment

The policy key `notify` is an optional mapping with these keys:

- `desktop`: string, one of `auto`, `on`, or `off`, default `auto`.
  `off` sends nothing.
  `on` sends and treats a missing or failing notifier as a degraded state.
  `auto` sends when a notifier command exists and the session is reachable from the service, and otherwise resolves to off, with the reason shown in `fleet-monitor status`.
- `urgency`: string, optional, one of `low`, `normal`, or `critical`, used only by `notify-send`; absent means the notifier's default.
- `hung_excerpt`: boolean, default `true`; `false` leaves a hung captain's pane output out of its notification, as [Notifications Carry Detail](#notifications-carry-detail) describes.

A systemd user service has no session bus by default, so the unit templates for the daemon and the watchdog set `Environment=DBUS_SESSION_BUS_ADDRESS=unix:path=%t/bus`, which is where the user manager's bus socket lives, and the daemon treats the session as reachable only when that socket exists.
A macOS launchd agent runs in the user's GUI session, so it needs no bus setup.

## Failure

Notifications are best-effort.
A missing or failing notifier never blocks or delays the card, and the card is written first.
The first failure in an episode writes one `degraded` event with `data.component` set to `notifier` and `data.condition` set to its condition to the event log through the event log writer, and the episode's end or the next success writes a `recovered` event with the same component and condition, with no entry per attempt (R-FLEET-041).
The conditions of the component `notifier` are these.

- `notifier_missing`: `desktop` is `on` and no notifier command exists.
- `notifier_failing`: a notifier command exists and exits non-zero or times out when it sends.
- `notifier_session_unreachable`: `desktop` is `on` and the session bus socket does not exist.

A condition recovers when a later send succeeds, or when its cause no longer holds on a tick, and `desktop` set to `off` or to `auto` resolving to off ends all three.
They are recorded in the `degraded` map with the other conditions.
`fleet-monitor status` shows the resolved mode, `auto` resolving to off with its reason, and any active notifier degraded state.

## Agent Notes

A fleet captain, quartermaster, or admiral sends the operator a desktop note through the notifier above, and every fleet notification carries real detail instead of only pointing to a card.
The rest of this specification stays authoritative for the notifier module, platforms, quiet hours, and failure handling.

### Sending a Note

A command, `fleet_notify.py note`, sends one note:

```text
fleet_notify.py note --fleet <fleet> --level urgent|fyi --title <text> --body <text> [--link <url-or-path>]
```

The note can also come from a file or from standard input:

```text
fleet_notify.py note --input note.yaml
fleet_notify.py note --input note.json
cat <<'EOF' | fleet_notify.py note
fleet: alpha
level: urgent
title: "alpha: push blocked by failing CI"
body: |
  CI fails on test_budget after the rebase. I need you to approve
  dropping the old clock-fix commit before I can push.
link: /home/me/.local/share/fleet/alpha/ci.log
EOF
```

The file or stream is one YAML mapping with the keys `fleet`, `level`, `title`, `body`, and `link`, the same names as the flags.
JSON is accepted as YAML, so a `.json` file needs no other option.
`--input` and piped input follow [Command Input](cli-tolerance.md#command-input), the shared rule for every tool.
A flag given together with a file overrides that key, in the fixed order of [Document Shape](cli-tolerance.md#document-shape): runtime flag, then the document given for this call, then environment variable, then configuration file, then built-in default.
An unknown key, a file that does not parse, or input that is not a mapping is refused with a usage error that names the problem, and nothing is written.
A value of another type, such as a number, is read as its text, as for every tool.
Piped plain text that is not such a mapping is the body, as the [`fleet_notify.py` table](cli-tolerance.md#fleet_notifypy) declares.
Multi-line bodies are allowed in the file, and the notifier shows them as they are, still within `body_max`.

The command writes the card first, then sends the notification, then reports the result.
The card goes to the fleet's decision log and holds the full title, body, link, level, and sender.
The card is the record, and a failed or skipped notification never removes it.

The card is a `question` card with owner `operator`.
Its question is the title, and its context is the body followed by a blank line, `Level: <level>`, `Link: <url>` when a link is given, and, for a coder, `Captain: <captain> is <missing|hung>`.
Its requester is the sender, and its key is `note:<fleet>:<sender>:<stamp>`, where `<sender>` is the sender's name with each run of characters outside `[A-Za-z0-9_.-]` replaced by `-`, so the key holds no space, and `<stamp>` is the local send time as a compact time with its offset and microseconds, such as `20261227T150405123456-0500` (R-FMT-035).
A card whose key does not end in such a stamp, whose level is not `urgent` or `fyi`, or whose `created` is not a timestamp is not read as a note, so one damaged card never stops a send or a daemon tick.
It goes to the fleet log of the sender's captain; the quartermaster's or admiral's card goes to the first captain's log, as the watchdog's cards do.
The tool creates that log with `init --fleet` when it is missing, as the daemon does.
The notification result is not written to the card, because the card is written before the notification is sent and the decision log has no command to annotate a card; the result is the `notify` event of [Note Recording](#note-recording).

### Who May Send

Only the fleet's captain, quartermaster, and admiral may send a note.
A coder seat may send only while the daemon reports its captain missing or hung, and the note then names the captain's state.
Any other caller is refused with a usage error, and no card is written.
The sender is identified the same way as the agent tool's caller check: it is the live herdr seat whose pane is `HERDR_PANE_ID`.
A caller with no pane, or whose pane is no live seat, is refused, and so is any caller when herdr cannot list its seats.
A seat whose name is a captain's in the policy is that captain; a seat named by `quartermaster.name` or `admiral.name` is that role, all compared without regard to case.
An admiral holding the quartermaster duties keeps its admiral role in the note's record.
Any other seat is a coder seat; its captain is the captain whose `worker_workspace_id` is the seat's workspace, or else the fleet's only captain.
An open card keyed `captain-missing:<captain>`, with or without a re-fire count, in the captain's fleet log counts as the daemon reporting the captain missing, and an open `no-idle:<captain>` card counts as it reporting the captain hung.

### Levels

There are two levels:

- `urgent`: critical urgency, so the notification stays on screen until the operator dismisses it.
  By default it is sent during quiet hours.
  By default each sender may send at most one urgent note every 15 minutes.
- `fyi`: normal urgency, so the notification closes on its own after the desktop's usual time.
  By default it is held during quiet hours and sent when they end.
  By default the fleet may send at most one FYI note per hour, across all senders.

A note over its limit is still written as a card but is not shown.
The next note that is shown adds a line that says how many notes were held since the last one, for example `+3 more since 14:05; see the decision log`.
On macOS, an `urgent` note stays on screen only when the alert style for Script Editor is set to Alerts in System Settings.

A note's quiet hours are the policy's `notify.quiet_hours`, and its level's `quiet_hours` key decides what happens in them, so the notifier's own quiet-hours rule does not apply to a note again.
Only a note that was shown counts against a rate limit, measured from the level's `last_shown` time in the `notes` key of the monitor state file, which this host wrote when the note was shown, and the `notify` event is only the audit copy.
A held note counts on the held line from its `at` time in the `held` list of the `notes` key, which the notifier writes when it holds the note, so a note held while another is shown in the same tick is still counted on the next note shown.
A note's own time, which orders held notes and dates any other note, is its card's `created`, also this host's clock; the stamp in the key is only part of the key and is never read as a time.
The `recent` list of the `notes` key holds the notes of the last 24 hours, so the rate limits and the status count read the stored lists and never the event log or a rotated backup of it.
The held line counts the notes held by a rate limit or for quiet hours since the last note shown, and its time is that note's local `HH:MM`, or the first held note's when none was shown; a dropped or failed note is not counted.
The daemon sends the notes held for quiet hours at its first tick after they end: it takes them oldest first and passes each through its level's rate limit again, showing a note that passes and recording each other one as `skipped: rate limit`, so it is counted on the next note shown.

### Note Content

A note carries real detail, so the operator can act on it without opening the card:

- `--title`: what happened, at most 60 characters by default, for example `alpha: push blocked by failing CI`.
- `--body`: what is wrong and what the sender needs from the operator, at most 300 characters by default.
- `--link`: optional, at most 1000 characters.
  A local path is turned into an absolute `file://` URL, so the operator can click it.
  Anything else must be an `https://` URL.

An empty or over-long title or body, or a link that is neither an existing local path nor an `https://` URL, is refused with a usage error and the limit that was broken.
The tool never truncates a note.
The title has each control character replaced by a space before the card is written, so the card and the notification show the same one line; the link passes through the notifier's existing `one_line` sanitizer, and the body keeps its line breaks but has every other control character removed.
Each limit applies to the text as it is shown, after sanitizing and with surrounding whitespace trimmed.

The notification's body is the note's body, then the captain line of a coder's note, then the held line, then the link on its own last line.
A note's title fits the notifier's title cap, since `title_max` is at most 200, and a note's body uses a cap of 1600 characters instead of 400, which fits the longest allowed body, captain line, held line, and link, so a note is never cut.

### Note Configuration

Every limit and behavior above is set in the fleet policy, under `notify.notes`, and each key is optional with the default shown:

```yaml
notify:
  notes:
    title_max: 60            # characters
    body_max: 300            # characters
    urgent:
      per_sender_seconds: 900   # one urgent note per sender per interval; 0 turns the limit off
      quiet_hours: send         # send or hold
    fyi:
      per_fleet_seconds: 3600   # one FYI note per fleet per interval; 0 turns the limit off
      quiet_hours: hold         # hold, send, or drop
```

Intervals are in seconds, like the policy's other `_seconds` keys.
`title_max` is between 1 and 200 and `body_max` between 1 and 400, the notifier's caps, and each interval is 0 or more.
`fleet-monitor-policy set` validates these keys like any other policy key, and an unknown key or a value out of range is refused.
Who may send and the two level names are fixed, because they are rules, not tuning.

### Result for the Sender

The command prints a YAML result with the card key, the level, and the notification outcome, and it exits with a reason of the shared [exit-code table](output-contracts.md#exit-codes):

- `0`, `success`: the note was shown.
- `1`, `general_error`: the note was not shown, and the result's `card_written` says whether the card was written and its `cause` says why, from the closed list `no_session_bus`, `notifier_missing`, `desktop_off`, `quiet_hours`, `rate_limit`, `content`, `sender`, `policy_invalid`, and `card_failed`.
- `2`, `usage_error`: the parser refused the command line, or a document had a problem, as [Running a Batch](cli-tolerance.md#running-a-batch) orders; nothing was written.

The result is a mapping with `key`, `level`, `outcome`, the notifier's outcome or the gate's, and `shown`, `true` or `false`.

The sender always learns whether the operator saw the note.
A note that was not shown is never reported as delivered, and the tool takes no other action; the sender, already a captain, quartermaster, or admiral, decides what to do next.

### Notifications Carry Detail

The daemon and watchdog notifications move to the same title, body, and link format.
Each one states what is wrong and what the operator can do, not only where the card is.
For example, a hung captain becomes `alpha: captain not responding` with the body `alpha-captain has not responded for 20 min; last output "running tests". Check its pane, or run agent relaunch alpha-captain.` They keep their current triggers, episode handling, quiet-hours exceptions, and the policy's `notify.urgency`.
The title is `<fleet>: <what happened>`, and the body is what is wrong, then what the operator can do, then `Card <key> in <where>`.
A hung captain's body carries the last two lines of its pane's output when the herdr read finishes within 1 second, and leaves them out otherwise, so a slow herdr never delays the notification by more.
Lines that are blank, made only of box-drawing characters, or a bare prompt such as `>` or `❯` are skipped, the two lines are joined by ` / `, and the excerpt is cut to at most 120 characters ending in `…`.
The formatter reserves space for the actual action, card key, and complete card path in the 400-character body, then reduces or omits the excerpt to fit the remaining space.
Before it is shown, the excerpt masks anything that looks like a secret: common token and key forms such as `sk-`, `ghp_`, `gho_`, `github_pat_`, `glpat-`, `xoxa-`, `xoxb-`, `xoxp-`, and `AKIA` keys, `Bearer` tokens, `-----BEGIN ... KEY-----` blocks, base64 or hex runs of 32 characters or more, and the value of a `NAME=value` or `NAME: value` whose name holds `KEY`, `TOKEN`, `SECRET`, `PASSWORD`, or `PASSWD`, keeping the name.
The policy's `notify.hung_excerpt` set to `false` leaves the excerpt out.

### Note Recording

Each note writes a `notify` event with `data.result` of `sent`, `failed`, or `skipped` to the event log, as card notifications already do.
A note held for quiet hours is a `skipped` result with the cause `quiet_hours`, a dropped one has the cause `quiet_hours_dropped`, and one over its rate limit has the cause `rate_limit`; the current outcome of a key is its record in the `notifications` map of the monitor state file, and the `notify` events are the audit copy.
`fleet-monitor status` counts the notes sent and held in the last 24 hours from the `recent` and `held` lists of the `notes` key, under `notify.notes` as `sent` and `held`.

### Out of Scope

- Agents outside a fleet: they have no decision log, and a shared notifier for them, is a later proposal.
- Any channel other than the desktop, such as a phone push or email.

### Agent Notes Traceability

- [R-FLEET-162: Note Command Writes the Card First](../requirements/agent-notes-requirements.md#r-fleet-162-note-command-writes-the-card-first)
- [R-FLEET-163: Note Input](../requirements/agent-notes-requirements.md#r-fleet-163-note-input)
- [R-FLEET-164: Who May Send a Note](../requirements/agent-notes-requirements.md#r-fleet-164-who-may-send-a-note)
- [R-FLEET-165: Note Levels](../requirements/agent-notes-requirements.md#r-fleet-165-note-levels)
- [R-FLEET-166: Held Notes Are Recorded and Counted](../requirements/agent-notes-requirements.md#r-fleet-166-held-notes-are-recorded-and-counted)
- [R-FLEET-167: Note Content](../requirements/agent-notes-requirements.md#r-fleet-167-note-content)
- [R-FLEET-168: Note Configuration](../requirements/agent-notes-requirements.md#r-fleet-168-note-configuration)
- [R-FLEET-169: The Sender Learns the Outcome](../requirements/agent-notes-requirements.md#r-fleet-169-the-sender-learns-the-outcome)
- [R-FLEET-170: Fleet Notifications Carry Detail](../requirements/agent-notes-requirements.md#r-fleet-170-fleet-notifications-carry-detail)
- [R-FLEET-171: Note Recording](../requirements/agent-notes-requirements.md#r-fleet-171-note-recording)
