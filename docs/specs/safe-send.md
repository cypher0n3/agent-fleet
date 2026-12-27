# Safe-Send Behavior

## Overview

This specification records the behavior of the `herdr` skill's safe-send tool, `herdr_send.py`, that works today and must not change.
It meets the [Safe-Send Requirements](../requirements/safe-send-requirements.md).
The send result, the saved message, and the background deliverer are the state machines of [Herdr State Machines](state-machines-herdr.md), and the files are in [Herdr Files](file-formats-herdr.md).
The only changes to the tool's behavior in this rebuild are the output and format changes of the other specifications.
The behavior that has no requirement id yet is marked in each section, and [Open Questions](open-questions.md) asks for ids for it.

## Checks

Traces To: R-SEND-001, R-SEND-002, R-SEND-007, R-SEND-008

Each attempt first refuses a target that is `blocked`, reports `interactive_ready` false, or changes state during the checks.
A `working` target passes by default, because each agent queues or steers a message it receives while working; `--disable-working` refuses it, as a rare opt-in.
The tool then reads the screen through the TUI's profile in `tui-profiles.json` and accepts only known empty shapes.
Anything else is typed text, and the tool never types over it.
The send happens only after the input box was read as empty (R-SEND-001), except through the last-resort tier that the caller asks for by name (see [Send Tiers](#send-tiers)).

Frame rules, footers, and status bars are matched by shape and not by wording (R-SEND-002), so a release that rewords a label, a status, or a spinner still reads as chrome.
A footer counts only as the trailing block of the screen, below a blank line, and each of its pieces is anchored to one fixed word, such as the context-used line of one kind, so a draft cannot pass as a footer.
Idle prompts and placeholders are matched by their exact text (R-SEND-007), since a looser placeholder would read typed text as empty, and typed text that is identical to one of them reads as empty.
A profile that marks faint text as a suggestion reads the screen with its styling and drops faint text before matching, because one TUI draws a suggested prompt in faint text inside an empty box, and text not drawn faint still counts as typed.

An unknown line below an empty prompt row is refused and never guessed (R-SEND-008).
It is refused as `typed_text` when it directly follows the prompt row, since it is a typed continuation line, and as `unrecognized_chrome` when it follows a blank line or known chrome, such as a new status bar.
If a check refuses an idle agent, the caller reports it and does not bypass the gate.

### Frame Rules and the Input Box

Traces To: R-SEND-003, R-SEND-004, R-SEND-005, R-SEND-006, R-SEND-017

Frame detection follows what each supported harness actually draws, and the rule for each harness is kept in its TUI profile (R-SEND-003, OQ-15).
A profile's frame rule is a pattern matched by shape: its characters come from the set that harness is observed to draw, its run has a minimum length with some slack in width, a label or padding between the ends is ignored, and a rule pasted into a draft is refused by the checks below.
A tool release that rewords a label, or tweaks the width or the padding of a rule, still reads as a frame rule, because the profile matches shape and not wording.
The fallback for a TUI with no profile is the shared box-drawing rule: a line that starts at the first column with `─` or `━`, ends with one of them, and holds an unbroken run of at least 20 of them.
The input box is the lines between the last two frame rules, and it is read only when the top rule is no wider than the bottom rule and at most 5 columns narrower, where width counts wide characters as two columns and ignores trailing spaces (R-SEND-004).
A top rule wider than the bottom rule, or more than 5 columns narrower, is text pasted into the box, and the send is refused as `no_input_frame` and never read from the wrong line.
A framed box reads as empty only when it holds exactly one line, the prompt row (R-SEND-005).
A kind whose TUI has no framed box finds the last prompt row by the profile's prompt pattern, and refuses as `no_prompt_row` when none is found.

The documentation states the known gap (R-SEND-006): a rule pasted at the first column, within 5 columns of the pane width, still passes as the top rule, so the width check is not a complete guard against pasted text, and a reader must not take it for one.
A profile names its own frame rule pattern where its harness draws something else, such as the rounded corners of the Grok box, and any set of rule characters, padding, or label shape that a harness is observed to draw belongs in that profile and not in the shared fallback.
Each profile is pinned by a fixture captured from the real harness (R-SEND-017), so a harness update that changes what it draws fails a test and is fixed by a new capture and a profile change.

## Send Tiers

Traces To: R-SEND-001, R-SEND-009, R-STATE-017

The tool tries each tier in order and moves on only when the one before refused for a profile or detection reason.
Every report's `tier` field says which tier passed, and `raw_fallback_reason` names the refusal that allowed tier 3.

1. `prompt TARGET`: the detected kind's profile, sent through `herdr agent prompt`.
   It delivers short multi-line text as one bracketed paste for three kinds, and the other kinds and the raw tiers fold line breaks into ` / `, and a later line starting `[agent` or `[operator` is refused.
2. `prompt TARGET --tui KIND`: that kind's profile, sent through `herdr pane run`, which types the text and presses Enter.
3. `prompt TARGET --tui KIND --raw-fallback`: the caller opts in, and the tool sends through `herdr pane run` without proving the input box empty.

Tier 3 applies only when the checks refuse with `no_profile`, `unrecognized_chrome`, or `target_missing` for a target given by exact pane id, and every other refusal, `typed_text` included, still refuses.
Before a tier 3 send, the tool still reads the agent state and the visible screen, and it refuses a `blocked`, `working`, `unknown`, or not-ready agent, typed text the profile can identify, and any busy or dialog sign, such as an interrupt hint, queued messages, a yes-or-no prompt, or a trust prompt.
A tier 3 report shows `input: unverified`, the message is saved and logged like any other, and older saved messages for the target go out first.

## Steering

Traces To: R-SEND-010, R-SEND-011, R-SEND-012, R-SEND-013

A message to a working target should steer the running turn.
Each profile names one steering method, from the closed list `enter`, `enter_then_enter`, `setting`, and `none_verified`, and a method other than `none_verified` needs a live test first.
For `enter_then_enter`, the tool presses a second Enter only when the target was `working` at the check, the input box reads empty, and it can see the queued message without a steering mark.
It never presses a third Enter, which would interrupt the turn, and it never resends the text.
A framed-box TUI that shows queued follow-ups, or a send-now footer, refuses as `unsafe_submit` on both tiers, even with an empty prompt row, because the submitting Enter could force a queued message and cancel the turn, and the caller waits for the TUI to drain it.
Each report carries a `steer` record with `method` and `result`, the result from the closed list of [Closed Lists](state-machines-herdr.md#closed-lists).

## Retries and Saved Messages

Traces To: R-SEND-009, R-SEND-016, R-STATE-014, R-STATE-021

Retries back off from `--interval`, 2 seconds, doubling to 30 seconds with jitter, for `--wait` seconds, which is 10 for `prompt` and 0 for `check`, and `--wait 0` is one attempt.
The outcomes `target_missing`, `not_in_herdr`, `herdr_error`, and `invalid_input`, and a missing profile without `--raw-fallback`, stop at once and are never queued.
`prompt` saves each message before it sends.
A timed-out message stays saved and is handed to the background deliverer, and the next `prompt` to that target delivers it first.
A message whose send failed after typing may have begun is never sent again by the tool (R-SEND-009), since herdr may already have typed it.
`pending list` shows saved and dead messages and expires old ones, and `pending drop ID` and `pending drop --target TARGET --all` cancel them.
Saved messages keep the sender's `--from`, and `pending list` and `pending drop --target TARGET` take `--from NAME` to act only on that sender's messages, where a bare name matches in the target's fleet.
A bulk drop claims each message under its lock, so a message that another caller is sending at that moment is skipped.
An identical `prompt` within 60 seconds returns the existing `message_id`, and `--again` sends a new copy.
Saved messages are changed only with `herdr_send.py` and never by editing or deleting the files.
A saved message also keeps the send options it needs for a later attempt, so the deliverer sends it as the first call would have: `tui`, the TUI profile the caller named or null, and the booleans `disable_working` and `raw_fallback` (maintainer additions).
It records `ended_at` when it reaches `sent`, `dropped`, or a dead state, the time that its life ended, and null before then.

## Background Delivery

Traces To: R-STATE-014, R-STATE-016

A `prompt` whose message is still refused when `--wait` runs out returns at once with the outcome `queued`, `kept: true`, the `message_id`, and exit code `0`.
Only the outcome `sent` means delivered.
`--wait N` waits for confirmation instead, and `--no-handoff` returns the refusal's outcome without starting a deliverer, as the fleet monitor does before it drops a stale wake.
The deliverer sends the pane's saved messages oldest first, through the same claim, send, and expiry steps as `prompt`, with every check on every attempt, the steer method included, and it keeps no queue of its own.
A message still refused when it expires dies as `expired`, a pane that herdr no longer lists kills its messages as `target_gone`, a herdr failure is retried, and any other hard refusal kills the message as `failed`.
A dropped message is never sent.
It sweeps before every attempt, so a claim left by a caller that crashed mid-send is retired as `interrupted_during_send` after a minute, and the deliverer exits when nothing waits.
If the deliverer cannot start, the report carries `handoff_error`, and the message stays saved.

## External Callers and Sender Names

Traces To: R-FMT-032, R-FMT-020

A caller outside any herdr pane, such as a service, runs `prompt` with `--external-caller --from NAME`.
The flag skips only the check that the caller is inside herdr, and it needs `--from`, which the header shows as `<name>@<fleet> (<role>)@ext` in place of the pane.
The own-pane check does not apply, and every other check and saved-message rule still does.
The flag is a usage error when `HERDR_ENV=1` or `HERDR_PANE_ID` is set, so an agent in a pane cannot claim to be external.
Sender names are compared without regard to case, and two are reserved: `fleet-monitor` is accepted only with `--external-caller`, and `operator`, with any name that begins `operator`, is refused for every sender.
The header of a message is `[agent <name>@<fleet> (<role>)@<pane>, not operator]`, with `, reply wanted` before the closing bracket under `--reply`.
Fleet identity uses the configuration's `fleet`, else the selected fleet's name, else the workspace name in lowercase.
The `pending` commands never check that the caller is inside herdr, and dead messages are reported once, to the next `prompt` for that target, with the sender's pane (R-SEND-016).
The check for the caller's pane prevents mistakes and is not a security boundary.
A message whose later line starts like that header is refused as a usage error with the reason `header_lookalike`, exit 2, because the target could take the line for a second sender, and its message names the line number and says to reword it or send one line (maintainer addition).

## Sending Without a Header

Traces To: R-SEND-014

A `--no-header` send takes one slash command line, after one trailing newline is stripped.
The line must start with a command token, a `/` followed by a letter and then letters, digits, `_`, `:`, `.`, or `-`, so a bare `/` or a `/` followed by a space is refused as a usage error.
The arguments after the token arrive unlabelled, and the target cannot tell them from operator input, so they must hold no instructions.

## Long Messages

Traces To: R-SEND-015

When a prompt has content over the 2000-character limit of the fleet's content placement rules, measured on its delivery path after line breaks are folded where that path folds them, `herdr_send.py` writes the content as an inbox message through the mail module of the `agent-fleet` skill, found with `require_skill("agent-fleet")`, and sends `REPORT: <path>` in its place.
The recipient keeps its resolved `<name>@<fleet>` identity, and a recipient whose fleet cannot be resolved is refused before any file is written.
The sender is the full address from `--from` or the pane-derived default, and the text keeps its line breaks.
A repeat within the 60 second window, with the same content and the same sender and recipient, reuses the earlier file and its saved message, which keeps a digest for this check.
A long message is refused, with nothing sent or written, when the sender or the recipient's inbox cannot be resolved, when the `agent-fleet` skill is missing, or when the send path refuses the names.
The long message has no subject, and a dry run reports the would-be path and creates nothing.

## Exit Reasons

Traces To: R-STATE-017, R-STATE-036, R-OUT-012

The send tool exits with a reason of the shared [exit-code table](output-contracts.md#exit-codes), and the finer cause is the `reason` of the send report, never the exit number.
A refusal that a later or corrected call can clear, such as typed text in the box or a state that changed during the checks, exits with `refused_retryable` (10).
A blocked dialog, a target that is not ready, and an unknown agent status exit with `target_not_ready` (14).
A command line that is wrong exits with `usage_error` (2).
A caller outside herdr, a missing target, an invalid typed line, a failed herdr command, and an uncertain delivery exit with `general_error` (1), with the outcome in the report.
A missing sibling skill exits with `missing_skill` (13), and a held lock on the same message exits with `lock_held` (12).
A `prompt` that returns `queued` exits `0`, as above.
The old numbers `10` to `14`, `20`, and `21` of the send tool are retired.
