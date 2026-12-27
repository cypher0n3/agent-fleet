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

A frame rule SHALL be a line that starts at the first column with `─` or `━`, ends with one of them, and holds an unbroken run of at least 20 of them.

Carries: existing behavior, no earlier id.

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
