---
name: decision-log
description: Keep a YAML log of decisions an operator owes, open questions, and unfixed review findings, with recommendations, numbered rulings, standing and interim rulings, and answer history. Use this skill when work needs an operator decision, an open question, or an unfixed review finding recorded, checked, or answered.
---

# Decision Log

Use this skill to ask an operator for a decision as a card with lettered options, to record open questions, grill-me questions included, and unfixed review findings, and to record, check, and archive the answers.
Work items belong in `task-management`.

Point the CLI at the file with `--file PATH` or `$DECISION_LOG_FILE`.
Without either, it uses the fleet log `{root}/_data/decisions.yaml` (by default `agents/_data/decisions.yaml`) under the work root, else `$XDG_DATA_HOME/decision-log/decisions.yaml` (default `~/.local/share`).
Use `$AGENT_WORK_ROOT` as the work root, else the first directory upward holding `agents/`; select configuration from `--config`, `$AGENT_FLEET_CONFIG`, then the fleet's folder, with the selected file winning whole.
Use the selected `paths.agents`, defaulting to `agents`.
In a fleet, always pass `--strict` or set `DECISION_LOG_STRICT=1`, so a missing work root fails instead of writing to the per-user log.
Every command prints the resolved `file` and the `log` id; cite cards as `<log-id>:D-0f` and rulings as `<log-id>:U-07`.
Change the log only with `decision_log.py`; never edit its YAML file directly or with any other tool, such as an editor, `sed`, `yq`, or an ad-hoc script.
A literal `\n` in free text such as `--evidence` or `--note` is read as a line break.
The CLI needs only Python 3 and the `agent-fleet-lib` skill beside this skill.

## When to Record

Before you send or report it, record every open question you put to the operator or another agent, and every review finding not fixed in the same change.
Use a question card (`--type question`) with `--context` and `--owner` set to whoever must answer or act.
Promote it to a decision card when it becomes a decision the operator owes, and close it, or answer it with evidence, when resolved.

## Opening a Card

Run `python3 scripts/decision_log.py add "QUESTION" --option TEXT --option TEXT --recommend A --reason TEXT`.

- Give the question enough context to answer without reading anything else.
- Give at least two options; they get letters `A`, `B`, and so on, which are option keys inside the card.
- Add `--blocks REF ...` for the work the card blocks (a task, card, `fleet:<fleet>`, or `system:<component>`) and `--requester NAME` for who asks.
- An automated requester passes `--key KEY` so a repeated `add` reports the open card instead of opening another, and later runs `close --key KEY --reason TEXT`.
  Without a key, an `add` that repeats an open card's type, question, and options returns that card with `created: false`.

The tool assigns the card's id, `D-` and a lowercase hex counter such as `D-0f`, and ids are never reused.

## Questions

- Record a question with `add "QUESTION" --type question --owner operator|AGENT|research --context TEXT`, plus `--option`, `--recommend`, and `--reason` when you offer choices.
- Add `--follows ID` for a follow-up card.
- A question has no default; run `promote ID` (with options and a recommendation if it lacks them) when it becomes a decision the operator owes.
- Run `list --type question|decision` to filter by type.
- Record a standing operator ruling directly with `add "STATEMENT" --type ruling --evidence QUOTE`.
- When you act on your own ruling before the operator answers, run `set-status ID interim --option LETTER --reason TEXT`; only the operator's answer closes it.

## Checking and Answering

- Before asking again, run `list --status answered --search TEXT` for a recorded ruling.
- Run `check ID` to confirm a cited blocker: `answered` and `closed_without_answer` (exit 0) mean resolved and `card_missing` (exit 1) means no such card; both mark the blocker stale, while `open`, `deferred_due`, and `interim_stale` do not.
  An exit 1 with an error record means the check failed; report it and never read it as "no blocker".
- Run `list --status answered --since WHEN` for recent answers, archived cards included; `--since` and `--until` take a timestamp, a UTC date, or a duration ago such as `24h`, combine with other filters, and match each card's `changed_at`.
- Run `list` for open cards and `list --due` for deferred cards whose `revisit_at` has passed.
- Record an answer with `answer ID --evidence QUOTE` and `--option OPTION` and/or `--note TEXT`, plus `--by NAME` and `--record REF` for an external record; the output gives the ruling id.
- `--option` takes a letter or the option text.
- `--evidence-where WHERE` and `--evidence-when TIMESTAMP` default to the current herdr pane and the current time; pass them when the operator spoke elsewhere or earlier, with a timestamp such as `2026-12-11T10:00:00-05:00`.
- Quote the operator's words exactly in `--evidence`, with where and when they were given; you answer for the quote, and a ruling without a verbatim quote is not an operator ruling.
- A decision's answer always takes a ruling id; a question's answer takes one only with `--operator`, which states that the evidence quotes the operator.
- An answered card is final.
  To fix a mistake in the record (a wrong quote, time, or option letter), run `answer ID --revise ...`; the old values stay in the card's `revisions`, which `show` prints.
  To change the decision, run `add ... --supersedes ID`; the old card keeps its answer and ruling id.
- Withdraw a card with `close ID --reason TEXT`, or replace it with `--status superseded --replaced-by ID`.
- After an answer lands, re-check everything the card blocks, then run `archive` to set `archived_at` on resolved cards; cards stay in the one list.
- Run `show ID`, `show <log-id>:U-07`, or `show --ruling ID` for a whole card, and `COMMAND --help` for every option.

See `assets/decision-log-schema.yaml` for the file's schema.
