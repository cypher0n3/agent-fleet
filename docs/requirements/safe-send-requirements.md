# Safe-Send Requirements

## Overview

Safe-send has no earlier requirement ids.
These requirements record the behavior that works today and must not change.
The remaining safe-send behavior is carried from the herdr skill's safe-send reference.

## Requirements

Each requirement ends with a `Carries:` line, and with an `Amends:` line where it changes an existing requirement.

### R-SEND-001: Never Type Over Unsubmitted Text

The send tool SHALL send to a pane only after it has read the input box as empty, except through the last-resort tier that the caller asks for by name.

Carries: R-FLEET-005.

### R-SEND-002: Chrome is Matched by Shape

The send tool SHALL recognize frame rules, footers, and status bars by their shape and not by their wording.

Carries: existing behavior, no earlier id.

### R-SEND-003: Frame Rule Shape

Frame detection SHALL follow what each supported harness actually draws, kept in that harness's TUI profile and not in a fixed character list.
A profile's frame rule SHALL be matched by shape, with tolerances for minor version changes: the characters drawn from the set that harness is observed to use, a slack in width, padding around a label, and the refusal of a pasted rule (R-SEND-004, R-SEND-006).
For a TUI with no profile, the fallback frame rule SHALL be a line that starts at the first column with `─` or `━`, ends with one of them, and holds an unbroken run of at least 20 of them.

Carries: existing behavior, no earlier id (owner decision, OQ-15).

### R-SEND-004: Top Rule Width

The input box SHALL be read as the lines between the last two frame rules only when the top rule is no wider than the bottom rule and at most 5 columns narrower.

Carries: existing behavior, no earlier id.

### R-SEND-005: An Empty Box is Exactly One Line

A framed input box SHALL read as empty only when it holds exactly one line, the prompt row.

Carries: existing behavior, no earlier id.

### R-SEND-006: The Pasted-Rule Gap is Documented

The documentation SHALL state that a rule pasted at the first column, within 5 columns of the pane width, still passes as the top rule.

Rationale: the gap is known and accepted, and a reader must not take the check for a complete guard.

Carries: existing behavior, no earlier id.

### R-SEND-007: Placeholders Are Matched Exactly

An idle prompt or a placeholder SHALL be recognized only by its exact text.

Carries: existing behavior, no earlier id.

### R-SEND-008: Unknown Chrome is Refused, Not Guessed

An unknown line below an empty prompt row SHALL be refused, as typed text when it directly follows the prompt row and as unrecognized chrome when it follows a blank line or known chrome.

Carries: existing behavior, no earlier id.

### R-SEND-009: A Failed Send is Never Resent

A message whose send failed after typing may have begun SHALL NOT be sent again by the tool.

Carries: R-FLEET-043.

### R-SEND-010: A Working Target is Steered by its Profile's Method

A message to a working target SHOULD steer the running turn, by the one steering method that the target's profile names.
The method SHALL be one of `enter`, `enter_then_enter`, `setting`, and `none_verified`, and a method other than `none_verified` SHALL be verified by a live test before a profile uses it.

Carries: existing behavior, no earlier id.

### R-SEND-011: A Second Enter is Pressed Only When Confirmed

For the `enter_then_enter` method, the tool SHALL press the second Enter only when the target was working at the check, the input box reads empty, and the queued message shows without a steering mark.
The tool SHALL NOT press a third Enter, and SHALL NOT resend the text.

Carries: existing behavior, no earlier id.

### R-SEND-012: Every Send Reports How It Steered

Each send report SHALL carry a steer record with the method and a result from a closed list, and a result that means the message may be queued behind the turn SHALL say why.

Carries: existing behavior, no earlier id.

### R-SEND-013: Queued Follow-Ups Refuse the Send

A framed-box TUI that shows queued follow-ups, or a send-now footer, SHALL refuse the send as an unsafe submit on every tier, even with an empty prompt row, and the caller SHALL wait for the TUI to drain them.
The tool SHALL NOT press send-now, clear queued input, or change the TUI's configuration to bypass the refusal.

Carries: existing behavior, no earlier id.

### R-SEND-014: A Headerless Send is One Slash Command

A send without a header SHALL take exactly one slash command line, after one trailing newline is removed.
The line SHALL start with a command token, a `/` followed by a letter and then letters, digits, `_`, `:`, `.`, or `-`, and any other line SHALL be refused as a usage error.
The arguments arrive unlabelled, so the skill instructions SHALL tell the sender to keep instructions out of them.

Carries: existing behavior, no earlier id.

### R-SEND-015: A Long Message is Sent as a File

A prompt over the content limit of the fleet's placement rules SHALL be written as an inbox message to the recipient, and the target SHALL receive a short pointer to that file in its place.
The send SHALL be refused, with nothing sent or written, when the sender or the recipient cannot be resolved, or when the mail skill is missing.
A repeat of the same content from the same sender to the same recipient within a short window SHALL reuse the earlier file and its saved message.

Carries: existing behavior, no earlier id.

### R-SEND-016: The Caller Check Prevents Mistakes and is Not a Security Boundary

The pending-message commands SHALL NOT require the caller to be inside the terminal multiplexer.
A message that never went out SHALL be reported once, to the next prompt for that target, with the sender's pane.

Carries: existing behavior, no earlier id.

### R-SEND-017: Each Profile is Pinned by a Captured Fixture

Each TUI profile's frame rule, prompt row, and footer shapes SHALL be pinned by a test fixture captured from the real harness, and a change to a profile SHALL come with a new capture.

Carries: new (owner decision, OQ-15).
