---
name: decision-log
description: Keep a YAML log of lettered decisions an operator owes, open questions, and unfixed review findings, with recommendations, numbered rulings, and answer history. Use this skill when work needs an operator decision, an open question, or an unfixed review finding recorded, checked, or answered.
---

# Decision Log

Use this skill to put a question to an operator as a lettered card, to record open questions and unfixed review findings, and to record, check, and archive the answers.
Work items belong in `task-management`.
Change the log only with `scripts/decision_log.py`; never edit its YAML file by hand or with another tool.
Run `decision_log.py COMMAND --help` for every option.

## Where the Log Is

- Name the file with `--file PATH` or `$DECISION_LOG_FILE`.
- Without either, the tool uses `agents/_data/decisions.yaml` under the work root (`$AGENT_WORK_ROOT`, else the nearest folder above holding `agents/`), else the per-user log under `$XDG_DATA_HOME/decision-log/`.
- In a fleet, pass `--strict` or set `DECISION_LOG_STRICT=1` so a missing work root is an error and not a write to the per-user log.
- `--fleet NAME` names the fleet; `--config PATH` names the fleet configuration.
- Every command prints the `file` and the `log` id.
  Cite a card as `LOG:LETTER` and a ruling as `LOG:NUMBER`.
- A literal `\n` in free text is read as a line break.
- Several operations go in one document: `--input FILE`, or the same document on standard input.
- A call with a fixable mistake, such as a wrong case, a synonym for a switch, or an unknown switch, is repaired and reported in `notes`; any other mistake is a retryable error that names the fix.

## Record Before You Report

- Record every open question you put to the operator or another agent, and every review finding not fixed in the same change.
- A decision card holds a question, at least two options, and a recommendation: `add "QUESTION" --option TEXT --option TEXT --recommend A --reason TEXT`.
- A question card (`--type question`) takes `--owner` and `--context` instead.
  Group a session's questions with `--session NAME`, add `--parent LETTER` for a sub-question and `--follows LETTER` for a follow-up, and run `promote LETTER` when a question becomes a decision.
- A note card (`--type note --note-level urgent|fyi`) records something to know, with no answer owed.
- Add `--blocking` when the card blocks work, `--blocks REF` (repeat it) to name what it blocks, and `--key KEY` so a repeated `add` returns the open card.
- A card has no default and no deadline; a later reader sees only what the owner decided.

## Checking and Answering

- Before asking again, run `list --status answered --search TEXT` for a recorded ruling.
- `check LETTER` exits 0 while the card is still a live blocker.
  It exits non-zero, with `check.result`, for an answered, closed, or missing card, a deferred card past its `revisit_at`, and an interim card older than `--interim-max-age` seconds (default 7 days).
- Run `interim LETTER --option A --reason TEXT` when you act before the owner answers, and `defer LETTER --until WHEN` to put a card off.
  `list` hides a deferred card until it is due.
- Record an answer with `answer LETTER --evidence QUOTE` and `--option` or `--note`.
  Quote the owner's words exactly; the place and time default to this pane and now.
- A decision's answer takes a ruling number; a question's takes one only with `--operator`.
- An answer is final.
  To change it, open a new card with `add ... --supersedes LETTER` (repeat it for several); the old card becomes `superseded` and keeps its answer.
  Only an answered card is superseded this way; close any other card with `close LETTER --superseded-by LETTER`.
- A change outside an agent's folder needs `--by NAME@FLEET`.
- Withdraw a card with `close LETTER --reason TEXT`, mark a duplicate with `--duplicate-of`, then `archive` and `follow-up` resolved cards once handled.
- Run `show LETTER`, `list`, and `export --session NAME` (a Markdown "Resolved Questions" section) to read the log.

The file's schema is `assets/decision-log-schema.yaml`.
