# Safe Sends

`herdr_send.py prompt` sends a message only when the target's input box is provably empty.
This page covers what it checks, what its answers mean, and when you may override it.

## What a Send Does

1. It repairs the input where the fix is exact (case, a stray space, `\n` typed for a line break) and notes each repair under `notes`.
2. It saves the message as one record in the saved-messages file of the state folder.
3. It runs every check: the target exists, is not your own pane, is not blocked or working, and shows an empty input box.
4. It delivers any older saved message for that target first, then yours, then reports.

A message that cannot go yet stays saved.
After the default wait, a background deliverer takes it over and the outcome is `queued` with exit 0.
`--wait SECONDS` returns the refusal after that long instead, and `--no-handoff` never starts a deliverer.

## Reading the Answer

- `sent`: the message was delivered; confirm receipt if it matters.
- `queued`: saved, and the deliverer will send it; do not send it again.
- `refused_retryable`: a check failed and may pass later, and `reason` says which; fix the cause or retry.
- `refused_permanent`: the target cannot take this send as asked; change the request.
- `uncertain`: the send failed after text may have been typed; read the pane before anything else.
- `target_missing` and `herdr_error`: no such pane, or herdr failed; look the target up again.
- `message_dead`: the saved message died and `dead_reason` says why, or another caller dropped it and the report has `dropped: true` and no `dead_reason`; send it again with `--again`.

`retryable` and `stop` in the document say whether a retry can help and whether to stop altogether.
`help exit-codes` prints the exit table; for example `refused_retryable` exits 10 and a target that is not ready exits 14.

## Repeats

The same prompt to the same target within 60 seconds returns the earlier message instead of sending a second copy.
A message under 5 characters and anything from the fleet monitor is never a repeat.
`--again` sends a new copy.

## Tiers

- Tier 1 uses `herdr agent prompt`, for a kind with a profile that verifies line breaks.
- Tier 2 uses `herdr pane run`; `--tui KIND` names the profile, for example `xorc`.
- Tier 3 uses `herdr pane run` with raw checks; `--raw-fallback` allows it only for no profile, an unrecognized frame, or an exact pane id herdr no longer lists.

Tier 3 cannot prove the box is empty, so it refuses on any sign of work or queued input and sends only to an idle pane.
Use `--tui` or `--raw-fallback` only when the plain send refused for a reason in that table.

## The Input Box

A profile in `assets/tui-profiles.yaml` describes each kind's input frame by its shape: the rules above and below the box, the prompt marker, and the footer.
The box counts as empty when the prompt row holds no text, or only faint text for kinds whose profile marks faint text as a suggestion.
The two rules may differ by up to 5 columns; a wider gap is a pasted rule, not a frame.
Anything else is a refusal such as `typed_text`, `no_prompt_row`, `no_input_frame`, `unrecognized_chrome`, or `unsafe_submit`.
Never clear or submit text you did not type.

## Steering

When the target is working and its profile allows it, the tool queues the message and sends one extra Enter only after the screen shows the message as queued.
The report's `steer` field gives the `method` and `result`; a kind with no verified method reports `none_verified`.

## Slash Commands

`--no-header` sends the text bare and is allowed only for a message that starts with `/`.
The header names the sender, so a bare message carries no sender; use it for commands such as `/name`, never for conversation.

## Long Messages

Over 2000 characters on the delivery path, the text is written as an inbox message with the agent-fleet skill and the target gets `REPORT: <path>`.
The recipient must be a configured agent; otherwise the send refuses before anything is written.

## Grok

Use `--tui grok` for tier 2.
Grok queues a second message behind a running turn, and its Enter would submit unrelated text, so the profile marks queued input as unsafe and refuses.

## After a Failure

`send_failed_after_typing` means herdr failed after the text may have reached the box.
The message is marked dead and is never sent again; read the pane, then decide.
