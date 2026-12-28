# Rewrite requirements and specifications at a quarter of the size

The requirements and specifications for the agent-fleet skills, rewritten as one requirements file and eleven specifications.
They come to about 2,950 lines (2,953), down from about 18,000.
This is the contract for a fresh build; no code changes here.

## What Changed

- One requirements file (`docs/requirements/requirements.md`) replaces the per-area files; each specification traces to it.
- Shared behaviour (file envelope, repair, locking, YAML subset, exit codes, switch parsing) is stated once in `agent-fleet-lib.md`, and the other specifications point to it.

## New Rules

- One intended action is one call: tools resolve what they can (switch aliases, implied state changes, derived values, oversized input) and refuse only real contradictions or integrity risks.
- Values the environment provides (caller, fleet, pane, session, work root) are derived, with no switch; an underivable value names the variable to set.
- A state change updates the fields it makes stale, with a note.
- A shared alias list accepts word-order swaps, plurals, and common synonyms; an ambiguous alias is refused.
- `--json` prints any document as JSON; output stays YAML by default.
- `todos update` can append or prepend to a description.
- The decision log records standing rulings directly as `ruling` cards, numbered with answered-card rulings and changed only by supersession.
- Long-running tools reload configuration without a restart, checking files just before each action.
- `agent-relaunch` restarts an agent in its pane with a clean context, keeping its model and reasoning level.

## Checks

- Markdown lint: 17 files, 0 issues.
- Local models listed rules from the previous specifications that the rewrite seemed to drop; the author checked each and restored the ones truly missing.
  Coverage is uneven: one area's list was cut off partway, and the fleet-monitor area was compared by hand because its check failed.
- No independent full review of the rewrite yet; this pull request is for the owner's review.
