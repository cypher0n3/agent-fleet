# Herdr Safe-Send

## Overview

This specification covers the `herdr` skill's tool `herdr_send.py` (commands `check`, `prompt`, `run`, `pending list`, `pending drop`).
It sends text to an agent pane only when the input box is provably empty, saves what it cannot send yet, and hands it to a background deliverer.
Shared rules (envelope, output, exit table, repair, locks, state-machine form) are in the [shared library](agent-fleet-lib.md) and are not repeated here.
Each section starts with `Traces To:`, which cites ids from the [requirements](../requirements/requirements.md).

## Checks

Traces To: R-SEND-001, R-SEND-002, R-SEND-003, R-SEND-004, R-SEND-019

Each attempt refuses a target that is `blocked`, reports `interactive_ready` false, or changes state during the checks.
`--expect-kind KIND` (on `check` and `prompt`) refuses a target that runs another kind (`wrong_kind`).
A `working` target passes (each agent queues or steers what it receives while working); `--disable-working` refuses it.
The tool reads the screen through the kind's profile in `tui-profiles.json` and accepts only known empty shapes; anything else is typed text and is never typed over.
It sends only after reading the box as empty, except through the last-resort tier the caller names.

- Frame rules, footers, and status bars are matched by shape, not wording.
  A footer counts only as the trailing block below a blank line, each piece anchored to one fixed word.
  Idle prompts and placeholders are matched by exact text; typed text identical to a placeholder reads as empty.
  A profile that marks faint text as a suggestion reads the screen with styling and drops faint text before matching.
- Frame detection follows what each kind actually draws, kept in its profile (OQ-15): rule characters from that kind's observed set, width slack, label padding, and refusal of a pasted rule.
  The fallback for a kind with no profile is a line that starts in column one with a box-drawing rule character (`U+2500` or `U+2501`), ends with one, and holds an unbroken run of at least 20.
  Each profile is pinned by a fixture captured from the real agent, and a profile change comes with a new capture.
- The input box is the lines between the last two frame rules, read only when the top rule is no wider than the bottom rule and at most 5 columns narrower (wide characters count two, trailing spaces none); otherwise the send is refused `no_input_frame`.
  A rule pasted at column one within 5 columns of the pane width still passes as the top rule; the width check is not a full guard, and the skill documentation says so.
- A profile may name a signal a draft cannot fake, such as the rule's colour in the styled capture or the cursor row; when it does, a top rule without that signal is refused `no_input_frame`.
  The signal tolerates minor release changes and is pinned by a captured fixture; a profile with none keeps the documented gap.
- A framed box is empty only when it holds exactly one line, the prompt row.
  A xorc box row that starts with `!` or `!!` is typed shell text, and only a bare `>` row is empty.
  A kind without a framed box finds the last prompt row by the profile's pattern, and refuses `no_prompt_row` when there is none.
- An unknown line below an empty prompt row is refused: `typed_text` when it directly follows the prompt row, `unrecognized_chrome` after a blank line or known chrome.
- A framed-box kind that shows queued follow-ups or a send-now footer is refused `unsafe_submit` on every tier, even with an empty prompt row; the tool never presses send-now, clears queued input, or changes the agent's configuration; the caller waits for the agent to drain them.
- A profile holds two lists of refusal shapes, each with its own scope.
  `unsafe_submit` shapes are matched against every line of the screen; a match refuses `unsafe_submit` on every tier.
  `dialog` shapes are matched only against the last 3 non-blank lines, where a kind draws its status row; a match refuses `unsafe_submit` on every tier while the dialog shows, with a remedy to retry once it closes.
  A dialog drawn higher up the screen, even with its own status row, does not refuse while a ready status row shows in the last rows; the tool never sends a keypress to a dialog.

## Tiers

Traces To: R-SEND-001, R-SEND-005, R-SEND-021, R-SEND-028, R-SEND-030

Tiers are tried in order, and the next only when the one before refused for a profile or detection reason.
A report's `tier` says which passed, and `raw_fallback_reason` names the refusal that allowed tier 3.

1. `prompt TARGET`: the detected profile, through `herdr agent prompt`.
   Short multi-line text is one bracketed paste for claude, pi, and codex; every other kind and every raw tier folds line breaks to ` / ` (the one-line rule of the shared library), carriage returns become line feeds, and a later line that starts `[agent` or `[operator` takes the lookalike rule below.
2. `prompt TARGET --kind KIND`: that profile, through `herdr pane send-text` (typed, or pasted for a paste kind), the read-back, and then Enter ([Read-Back and Paste](#read-back-and-paste)); xorc always takes this tier, because `herdr agent prompt` refuses it.
3. `prompt TARGET --kind KIND --raw-fallback`: the caller opts in and the tool sends through `herdr pane run`, which types the text and presses Enter in one step, without proving the box empty and without a read-back, for every kind.
   It applies only after `no_profile`, `unrecognized_chrome`, or `target_missing` for a target given by exact pane id; every other refusal, `typed_text` included, still refuses.
   It still reads state and screen first and refuses a `blocked`, `working`, `unknown`, or not-ready agent, typed text the profile can identify, and any busy or dialog sign (interrupt hint, queued messages, yes-or-no or trust prompt).
   The report shows `input: unverified`, the message is saved and logged as usual, and older saved messages for the target go first.

A send that failed after typing may have begun is never resent by the tool.

## Post-Send Check

Traces To: R-SEND-023

Tiers 1 and 3 send the text and Enter in one step (`herdr agent prompt` or `herdr pane run`); the tool never splits them (Q-SAFE-SEND).
Tier 2 presses its one Enter only after the read-back passes ([Read-Back and Paste](#read-back-and-paste)).
Once, right after Enter and before any steering key, the tool re-reads the agent state; when the pane is now `blocked`, it reads the visible screen for the report (Q-POST-SEND-CHECK).
A blocked pane means a prompt opened after the last check, so the message may not have arrived.
The outcome is then `unconfirmed`, not `sent`; the tool resends nothing, answers no prompt, and sends no further key, the steering Enter included.
herdr's state does not say which kind of prompt is open, so every `unconfirmed` report says the text may have been entered in it, which matters for a password or key prompt or a form.
The report carries `may_have_been_entered: true`, the visible screen, and a remedy: read the pane, answer the prompt only with the user's approval, and resend only if the message is still needed.
Nothing else goes to a pane after an unconfirmed send, from the caller or the background deliverer: every message still waiting for that pane, from any sender and the caller's own included, moves to `dead/` as `not_sent_earlier_unconfirmed`.
When the unconfirmed message is an older saved one, the report is `unconfirmed` for it (`unconfirmed_message_id`) with `sent: false`, so the caller can resend after reading the pane.
The `prompt` report gives `not_sent_count`, and the deliverer logs how many.
A failed re-read cannot show a prompt, so the outcome stays `sent` and the report notes the failed read.

## Read-Back and Paste

Traces To: R-SEND-028, R-SEND-029, R-SEND-030, R-SEND-031

Tier 2 delivers the text in two steps and a check: the text goes in through `herdr pane send-text` (literal text, no Enter), the tool reads the input box, and only a passing read-back is followed by Enter, which it sends through `herdr pane send-keys`.
A send only starts on an empty box (the [checks](#checks)), so the box holds nothing but the text sent.

- A kind whose profile sets `delivery` to `paste` (xorc) receives the text as a bracketed paste: the bytes `ESC[200~` (start mark), the text, and `ESC[201~` (end mark), sent as real escape bytes.
  Every other kind types its text, folded to one line.
- A `send-text` argument holds fewer than 131072 bytes (128 KB), marks included.
  Longer text goes in consecutive `send-text` calls inside one bracket pair: the start mark leads the first piece, the end mark follows the last, pieces are cut only between characters, and no key is sent between pieces.
  A headered prompt of at most 2000 characters is far below the limit; a `--goal` send, which has no length cap, may need pieces.
- Before it is sent, a pasted text has CRLF and CR turned into LF and one final line break dropped, because xorc delivers CRLF as LF and drops a final line break.
  Every end mark inside the text is removed, and the removal repeats until no end mark is left, so a mark formed by the removal (a nested mark) goes too and the text cannot close its own paste early; the report carries a `normalized` note `paste_end_mark_removed` with the total count removed.
  The inbox route keeps its file verbatim ([Sender and Header](#sender-and-header)).
- Enter submits the whole paste, and line breaks inside a paste never submit.
- The read-back reads the screen, up to 3 times about 200 ms apart, and declares a mismatch only when the last read still differs; a read that passes ends the reads.
  Each read goes through the profile, takes each box row without its prompt marker (a shell send keeps its sign, below), and compares with all whitespace removed, so a wrapped line compares equal.
  A typed send passes when the box content equals the text sent.
  A paste passes when the box shows fewer rows than the profile's `box_rows` and equals the text, or shows `box_rows` rows and ends the text: xorc shows only the last five rows of a long paste, so the visible rows are compared with the last lines of the text.
- The read-back also checks the box's sign, the marker that starts its first row: `!` or `!!`, as sent, for a shell send (the line will run as a command), and `>` for every other send.
  A shell send is pasted like any xorc text, and a pasted leading `!` or `!!` runs on Enter exactly like a typed one, on the host, outside the sandbox, with no approval; `!!` also keeps the output as an attachment for the next message.
  A shell send compares the box including its sign against the text sent with its prefix, so `!` or `!!` is part of the compared text and a `>` box fails.
  A sign that differs from the one expected is a `readback_mismatch`, and Enter is not pressed.
  Tier 3 has no read-back, so it sends a shell line with no sign check.
- A failed read-back ends the attempt as `not_sent` ([Send Outcomes](#send-outcomes)) and Enter is not pressed: reason `readback_mismatch` when the box differs from the text (empty, partial, or changed, which includes a paste dropped while a dialog shows), and `readback_failed` when the box cannot be read.
  The tool then sends the kind's `clear_key` through `herdr pane send-keys` and reads the box again; the report carries `box_cleared` true only when that read shows an empty box.
  A kind with no `clear_key` never gets Enter on a mismatch: the box is left as it is, and the report is `not_sent` with `box_cleared: false` and a remedy telling the operator to clear that pane's box.
  The clear is safe because the send started on an empty box.
- A dialog shown before the paste is already refused by the `dialog` shapes, which for xorc match `[WAIT]` at the end of the status row.
- A later send finds any leftover text through the empty-box check and refuses `typed_text`.

## Profile Fields for Sending

Traces To: R-SEND-028, R-SEND-029, R-SEND-030, R-SEND-032, R-SEND-033

The send fields of a kind profile in `tui-profiles.json`, each optional:

- `delivery`: `type` (the default) or `paste`.
- `box_rows`: for a paste kind, how many rows of the box it shows.
- `clear_key`: the key that empties the input box, in herdr's key-name form.
- `shell_prefixes`: the prefixes that start a shell command line, longest first.
- `literal_escapes`: per-kind ways to send text that would otherwise act as a command: `slash` (the text put before `/`) and `shell` (the text put before a shell prefix).

Values by kind:

- xorc: `delivery` `paste`, `box_rows` 5, `clear_key` `ctrl+u`, `shell_prefixes` `!!` then `!` (`!!` attaches the output to the conversation, and `!` only shows it), `literal_escapes` `slash` a backslash and `shell` a leading space.
- claude, codex, cursor, agy, pi, and grok: `delivery` `type`, with no `clear_key`, no `shell_prefixes`, and no `literal_escapes`, because no capture verifies one; a prefix is added to a profile only with a capture from the real agent.

`literal_escapes` only records how a kind reads literal text, and the sender never uses it to start a normal send with `/` or `!`.
In xorc a backslash before `/` reaches the model as `/`, a `/` that names no command or skill (a path, for example) is plain text, a leading space before a shell prefix escapes it, and a leading space does not stop a `/` command.
Only the header guards a normal send: it leads the text, so the text never starts with a slash or a shell prefix.

## Steering

Traces To: R-SEND-006, R-SEND-007

A message to a working target steers the running turn by the one method its profile names: `enter`, `enter_then_enter`, `setting`, or `none_verified`; any other than `none_verified` needs a live test first.
`enter_then_enter` presses the second Enter only when the target was `working` at the check, the box reads empty, and the queued message shows without a steering mark; it never presses a third and never resends.
Each report carries `steer: {method, result}`, the result one of `not_applicable`, `agent_handles`, `not_needed`, `steered`, `already_steering`, `sent_not_steered_ambiguous`, `sent_not_steered_check_failed`; a result that means the message may be queued behind the turn says why.
The state of the queued row is `queued`, `steering`, `absent`, or `ambiguous`.

## Retries and Saved Messages

Traces To: R-SEND-008, R-SEND-009, R-SEND-020

- Retries back off from `--interval` (2 seconds, doubling to 30, with jitter) for `--wait` seconds (10 for `prompt`, 0 for `check`; 0 is one attempt).
  `target_missing`, `not_in_herdr`, `herdr_error`, `invalid_input`, and a missing profile without `--raw-fallback` stop at once and are never queued.
- `prompt` saves each message before it sends.
  A message still refused when `--wait` ends returns at once with outcome `queued`, `kept: true`, its `message_id`, exit 0; only `sent` means delivered.
  `--wait N` waits for confirmation; `--no-handoff` returns the refusal without starting a deliverer.
  A message that timed out is handed to the background deliverer, and the next `prompt` to that target delivers it first.
  A caller that a check refuses for an idle agent reports it and never bypasses the gate.
- An identical `prompt` within 60 seconds returns the existing `message_id`; `--again` sends a new copy.
- When the same `no_input_frame` or `unrecognized_chrome` refusal repeats for a pane herdr reports idle for `send.profile_drift_seconds` (default 300), the deliverer records a `profile_drift` condition once for the pane, naming the kind and the refusal, as [Monitor State](fleet-monitor.md#monitor-state) states; the key is in the fleet's `policy.yaml`.
  Saved messages change only through `herdr_send.py`.
- `pending list` shows saved and dead messages (summary text `W waiting, D dead, S sent`, the counts before the cap) and sweeps old ones; `pending drop ID` and `pending drop --target T --all` cancel them (a bulk drop skips a message another caller is sending); `--from NAME` filters both to one sender, which is a different party from the caller (a bare name matches in the target's fleet).
- Saved messages keep the sender's per-send choices a later attempt needs (`disable_working`, `raw_fallback`); the deliverer reads the target's kind and tier from its agent entry and kind profile at each attempt.

The deliverer sends a pane's saved messages oldest first with every check and the steer method on every attempt, and keeps no queue of its own.
The attempt count, the last refusal's time and status, and the claim time stay on the saved record after a claim.
A message still refused at expiry dies `expired`; a pane herdr no longer lists kills its messages `target_gone`; a herdr failure is retried; any other hard refusal kills it `failed`; a dropped message is never sent.
It sweeps before each attempt (a claim older than 60 seconds is retired `interrupted_during_send`) and exits when nothing waits.
If it cannot start, the report carries `handoff_error` and the message stays saved.
A dead message is reported once, to the next prompt for that target.
The pending commands never require the caller to be inside herdr; the caller check prevents mistakes and is not a security boundary (R-SEND-010).

## Sender and Header

Traces To: R-SEND-010, R-SEND-011, R-SEND-012, R-SEND-018, R-SEND-024, R-SEND-032, R-SEND-033, R-SEND-034, R-SEND-035

- The header is `[agent <name>@<fleet> (<role>)@<pane>, not operator]`, with `, reply wanted` before the bracket under `--reply`.
  The sender name and fleet are derived ([Derived Values](agent-fleet-lib.md#derived-values)); the tool has no switch for either.
- A `name@fleet` target and a caller's fleet are resolved by the herdr workspace `label`, matched case-insensitively; herdr workspace rows carry `label`, never `name`, and a test is pinned by a captured `herdr workspace list` row.
  A `name@fleet` whose fleet matches no workspace label is `target_missing` (reason `target_missing`, retry later), and nothing is typed (Q-UNKNOWN-FLEET).
- A caller outside any pane (a service) has no `HERDR_PANE_ID`, so the in-herdr check and the own-pane check do not apply to it, every other check and saved-message rule still does, and its header shows `<name>@<fleet> (<role>)@ext`.
  The service's unit sets `AGENT_FLEET_AGENT` and `FLEET_MONITOR_FLEET`.
  `fleet-monitor` is accepted only outside a pane; `operator` and names beginning `operator` are refused for every sender; names compare ignoring case.
- A later message line that starts like the header would pass for a second header, so the message is delivered in the same call through the inbox route, whose file keeps the text verbatim, with a `normalized` note naming `header_lookalike`; it is refused `header_lookalike` (usage error, exit 2, naming the offending line number and telling the sender to reword the message or send one line) only when the inbox route cannot be used and the lookalike line cannot be folded away by the one-line rule.
- `--no-header` takes exactly one line (one trailing newline removed) of one of two forms: a slash command, which starts `/`, a letter, then letters, digits, `_`, `:`, `.`, or `-`, or a shell line (below); any other input is sent with the standard header instead, with a `normalized` note.
  The arguments arrive unlabelled, so skill instructions tell the sender to keep instructions out of them.
  `--no-header` also takes exactly one line (one trailing newline removed) that starts with a shell prefix of the target's kind ([Profile Fields for Sending](#profile-fields-for-sending)) and holds text after it; a kind with no shell prefix never accepts such a line, which is then sent with the standard header with a `normalized` note.
  `--shell TEXT` sends one shell command: it accepts one line, adds the kind's shortest shell prefix (`!` for xorc) when the text starts with none of them, and is refused `shell_not_supported` for a kind with no prefix and `shell_not_one_line` for more than one line.
  A shell send needs an empty box and puts the prefix as the very first character of the text.
  A shell send carries no header and is sent whole like a slash command, and its report carries a note `host_shell_command` saying the text runs as a shell command on the host, outside the agent's sandbox.
  A slash command or a shell command is sent on its own: one command per send, alone in its message, so two commands are two sends, and a slash and a shell command are two sends and a second line is never appended to the first.
- The header leads every message that carries one, so a normal send never starts with `/` or a shell prefix.
- A caller pane with no name from any source fails `caller_unnamed` (exit 2) naming `AGENT_FLEET_AGENT` to set, with a second remedy `command: [herdr, agent, rename, <pane id>, <name>]` (the name left to the caller).
- `--goal` (the text is a goal line, `<goal command> <task text>`, built by the caller) implies `--no-header`, keeps the text's line breaks, and sends it whole: the one-slash-line rule of `--no-header`, its `normalized` fallback to the standard header, the one-line folding, the 2000-character inbox hand-over, and the split into parts do not apply.
  A `--goal` send is exempt from this route.
  A goal send is never turned into a headered prompt (Q-GOAL-TEXT, Q-GOAL-LENGTH).
  A goal text must start with a slash command, or it is refused `no_header_not_slash_command`; it never carries a shell command.
- A prompt over 2000 characters (measured on its delivery path after folding) is delivered in the same call: it is written as an inbox message through the agent-fleet mail module (`require_skill("agent-fleet")`) to the recipient's verified home (never a folder derived from the sender's workspace) with no subject, and `REPORT: <path>` is sent instead; a repeat within 60 seconds with the same content, sender, and recipient reuses the earlier file and saved message (a digest keeps the check).
  When the recipient's home cannot be verified or the mail skill is missing, the message is instead split at line or word breaks into ordered parts of at most 2000 characters each, labelled `(part N of M)`, sent in order to the same target through the saved-message queue with a `split_message` note naming the count and why the inbox route was not used; a dry run reports the would-be path or the part count.
  Nothing is sent when the target itself cannot be resolved.

## Target Lookup

Traces To: R-SEND-018, R-SEND-025, R-SEND-027

The tool finds a target by herdr agent name among the live agents of every workspace of the herdr server, and `name@fleet` restricts the lookup to the workspaces of that fleet ([Sender and Header](#sender-and-header)).
A pane id is never looked up by name or by a fleet's workspaces, and an address to another fleet uses that fleet's label alone.

A bare target that names a lane is refused as a lane address ([Peers in lanes](agent-fleet.md#layout-and-skill)) before any herdr call and before any workspace lookup.

For a fleet whose configuration sets `workspaces` ([Fleet Workspaces](fleet-config.md#fleet-workspaces)), the tool resolves the labels once through `herdr workspace list` and looks the name up among the live agents of every listed workspace.
A send relies on herdr keeping live agent names unique across the herdr session and makes no duplicate-name check of its own; several matches for a name are `ambiguous_target`.

A fleet whose configuration sets no `workspaces` keeps the other target rules only.

## Send Outcomes

Traces To: R-SEND-013, R-SEND-014, R-SEND-022, R-SEND-029

Machine: `outcomes.SEND_OUTCOME`.
Output: every command prints one JSON line, as herdr does, and `--yaml` prints the same record as one YAML document; `--json` is accepted and changes nothing (Q-HERDR-DRIFT).
Every attempt ends in one outcome; the report holds `outcome`, `reason`, `retryable`, `stop`, and `exit_code`, and no caller matches a reason or message text.
`retryable` says a corrected or later call can succeed; `stop` says the same call never can.
A refusal from bad input is `retryable: true` with a remedy even when `stop` is true.

- `attempt`: the checks are about to run.
- `sent`: final success.
  Final.
- `queued`: final success; the wait ran out and the deliverer has it.
  Final.
- `refused_retryable`: a check refused, and a corrected or later call can succeed; the reasons are listed below.
  Final.
- `refused_permanent`: a check refused, and the same call never can succeed; the reasons are listed below.
  Final.
- `target_missing`: no agent was found for the target; the reasons are listed below.
  Final.
- `target_invalid`: the target cannot be used; the reasons are listed below.
  Final.
- `message_dead`: the saved message died; the reasons are listed below.
  Final.
- `usage_error`: the command line or header was wrong; the reasons are listed below.
  Final.
- `not_in_herdr`: the caller is outside herdr; the reasons are listed below.
  Final.
- `herdr_error`: a herdr command failed; the reasons are listed below.
  Final.
- `invalid_input`: the typed line or input was invalid; the reasons are listed below.
  Final.
- `unconfirmed`: a prompt was open when the post-send check ran ([Post-Send Check](#post-send-check)); a consumer never resends it, never marks a wake or task delivered, and treats it separately from `uncertain` (a retry of `uncertain` may be safe; this one never is).
  `stop` is true for that message.
  Final.
- `not_sent`: the read-back found the box without the text sent and Enter was not pressed ([Read-Back and Paste](#read-back-and-paste)); nothing was submitted, so a retry is safe, and for a saved message the attempt counts as a retryable refusal.
  Final.
- `uncertain`: the send may have been typed and delivery cannot be known (a timeout record or any result not classifiable as delivered or not delivered); the monitor stores the wake as `ambiguous` and a retry reuses the wake id.
  Final.
- `attempt` to `sent` on `claim_send_mark_sent`.
- `attempt` to `queued` on `wait_ran_out_with_handoff`.
- `attempt` to `refused_retryable` on `check_refused_retryable`.
- `attempt` to `refused_permanent` on `check_refused_permanent`.
- `attempt` to `target_missing` on `no_agent_found`.
- `attempt` to `target_invalid` on `target_cannot_be_used`.
- `attempt` to `message_dead` on `saved_message_died`.
- `attempt` to `usage_error` on `bad_usage`.
- `attempt` to `not_in_herdr` on `not_in_herdr`.
- `attempt` to `herdr_error` on `herdr_command_failed`.
- `attempt` to `invalid_input` on `bad_input`.
- `attempt` to `not_sent` on `readback_failed_no_enter`.
- `attempt` to `uncertain` on `send_failed_after_typing_began`.
- `attempt` to `unconfirmed` on `prompt_open_after_send`.

`refused_retryable` is the result under `--no-handoff` (Q-WAIT-ZERO).

Refusal reasons, outcome, and stop:

- `refused_retryable`, retry can succeed: `typed_text`, `unrecognized_chrome`, `no_input_frame`, `no_prompt_row`, `state_changed`, `unsafe_submit`, `raw_unsafe`, `claimed_elsewhere`, `recheck`, `blocked` (once the dialog closes; herdr's own state reports it), `not_ready`, `working` (only with `--disable-working`), `not_interactive_ready`, `unknown_state`, `missing_field`.
  A dialog is `blocked` when herdr's state says so, and `unsafe_submit` when herdr does not and a profile's `dialog` shape shows it on the screen.
  An `unknown_state` that is a case or separator variant or alias is mapped with a note; a `missing_field` that can be derived is filled with a note (OQ-05); one that cannot is refused retryable.
- `refused_permanent`, stop: `no_profile` (until a profile or `--kind` is given).
- `target_missing`: `target_missing`, `no_agents_found` (retry later).
- `target_invalid`, stop: `target_error` (no retry can succeed), `own_pane`, `wrong_kind` (the target runs another kind than `--expect-kind`), `ambiguous_target`, `agent_owned_run_target`.
- `not_sent`, retry can succeed: `readback_mismatch`, `readback_failed`; the report carries `box_cleared`.
- `uncertain`: `send_failed_after_typing` (a retry may duplicate the message).
- `unconfirmed`: `unconfirmed_blocked` (a prompt opened after the send; the text may have been entered there).
- `not_in_herdr`, stop; `herdr_error`, retry can succeed; `invalid_input`, stop: `invalid_input`, `missing_header_part`, `unreadable_file`.
- `usage_error`, stop: `reserved_sender`, `no_header_not_slash_command`, `shell_not_supported`, `shell_not_one_line`, and `header_lookalike` (retryable).

Other commands report a `result` from `ready`, `dry_run`, `listed`, `dropped`, `done`.
Exit by reason of the shared table: a retryable refusal and `not_sent` are 10; `blocked`, not ready, and an unknown agent status are 14; a wrong command line is 2; a caller outside herdr, a missing target, an invalid typed line, a failed herdr command, and an uncertain delivery are 1; `unconfirmed` is 14, as `blocked`; a missing sibling skill is 13; a held lock on the same message is 12; `queued` is 0.

## Saved Message

Traces To: R-SEND-015, R-SEND-016, R-SEND-017

Machine: `pending.SAVED_MESSAGE`.

- `waiting`: the message is saved.
  Waits: the deliverer or next prompt, expiry, or drop.
- `claimed`: a claim is held; a claim older than 60 seconds is a `stale_claim`, which ends the message `dead_possibly_delivered` with the dead reason `interrupted_during_send`.
- `sent`: the message was delivered.
  Final.
- `dead_unsent`: the message was not sent.
  Final.
- `dead_possibly_delivered`: the message may have been delivered.
  Final.
- `dropped`: the message was dropped.
  Final.
- `absent` to `waiting` on `save`.
- `waiting` to `claimed` on `claim`: record `claimed_at`.
- `claimed` to `sent` on `send_ok`.
- `claimed` to `dead_possibly_delivered` on `send_error`, `stale_claim`, or `prompt_after_send`.
- `waiting` to `dead_unsent` on `expired`, `target_gone`, `failed_hard`, `sender_name_cutover`, or `earlier_unconfirmed`.
- `waiting` to `dropped` on `drop`.

Dead reasons: for `dead_unsent`: `expired`, `target_gone`, `failed` (its reason is `last_refusal.reason`), `sender_name_cutover`, `not_sent_earlier_unconfirmed`; for `dead_possibly_delivered`: `interrupted_during_send`, `send_failed`, `unconfirmed_blocked`.
The tool refuses a reason that does not belong to its state, and state and reason are written together.
A `sent` or `dropped` record is deleted after 3600 seconds, a dead one after 7 days, by a sweep on every `pending list` and deliverer pass (one atomic rewrite).
A line failing its schema is reported with its line number, never silently dropped.

Store (OQ-17d): one NDJSON file `saved-messages.ndjson` in `$HERDR_SEND_STATE_DIR`, else `$XDG_STATE_HOME/herdr-send` (an unset or empty `XDG_STATE_HOME` takes the usual state-home fallback), a file ending in a newline with one JSON object per line (a line that is not exactly one object is refused with its line number), each with a `pane`.
There are no folders and no rename-claims; a new record is appended under the file lock, and a state change rewrites the file atomically under the same lock; the claim is a state check under the lock.
Fields: `schema`, `kind` (`agent-fleet-saved-message`), `id` (`M-` and the next counter value, described below), `state`, `target` (`name@fleet`), `pane`, `from`, `text`, `digest`, `created_at`, `expires_at` (one field), `claimed_at` (the time of the latest claim; absent before the first), `attempts`, `last_refusal` (`at`, `status`, `reason`, `detail`; absent before a refusal).
The id is `M-` and the next lowercase hex counter in digit pairs, from `01`, widening a pair at a time (after `ff` comes `0100`); the counter is the file `message-counter` in the send state folder, read and advanced under the same file lock as the save, never reused, `00` before the first.
The dead-message fields are `dead_reason` (present exactly when `state` is `dead_unsent` or `dead_possibly_delivered`; for `failed` the reason is `last_refusal.reason`), `reported_at` (absent until the dead message is reported).
The remaining fields are `disable_working` (boolean, true when the send ignored a working status), `raw_fallback` (boolean, true when the caller allowed the raw send for a target with no profile), and `ended_at` (the time it reached `sent`, `dropped`, or a dead state; absent before).

Deliverer (`handoff.DELIVERER`): one per pane, its only state an exclusive lock on `deliverer-<pane>.lock` in the send state folder; states `idle` and `running` (waits: no message is waiting), transitions `handoff_started` and `nothing_waiting`.
A prompt reports the deliverer `running` (it found the lock held), `started` (it launched one and saw it hold the lock within its start wait), or `start_failed` (with `handoff_error`) (OQ-17d).

## Tolerant Input

Traces To: R-SEND-016

Synonyms (beyond the shared list): for `check`, `prompt`, `run`, `--profile` is `--kind`; for `prompt` and `run`, `--text-file` is `--file`; for `check` and `prompt`, `--timeout` is `--wait`.
The send tools have no `--from-role`, `--role`, `--external-caller`, or sender switch; the sender is derived.
`-` reads standard input as a positional.

## Related Designs

xorc's own repository holds a draft design for delivery without keystrokes (inter-session messaging).
