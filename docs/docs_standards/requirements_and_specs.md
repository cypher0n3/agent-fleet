# Requirements and Specifications

## Overview

A designed area of this repository has requirements in [`docs/requirements/`](../requirements/README.md) and a specification in [`docs/specs/`](../specs/README.md).
Requirements say what the area must do and why, and the specification says how it does it.
Each fact lives in exactly one of them.

## Requirements

- Give each requirement its own heading, `### R-<AREA>-NNN: <Title>`, and one `SHALL` or `SHALL NOT` statement.
- Add a `Rationale:` line only when the reason is not obvious from the statement.
- State behavior that a user, an operator, or another tool can observe.
  Name a file, command, configuration key, or format only when it is part of the external contract.
- Leave out mechanism: algorithms, internal steps, function names, and how a check is implemented.
- Never renumber or reuse an id, because other documents and tests cite it.
- Split a large area into one file for each area, named `<area>-requirements.md`.

## Specifications

- Describe the mechanism: algorithms, ordering, state, file layout, error handling, and failure modes.
- Start each section with a `Traces To:` line that cites the requirement ids the section implements.
- Cite a requirement by id instead of restating it.
  When the reader needs its substance, link to it.
- Keep every requirement traced by at least one section.
- Publish each state machine and each closed list in the form that its test reads.

## Deciding Where a Fact Goes

- An obligation that someone outside the code can check belongs in the requirements.
- How the code meets it belongs in the specification.
- When a sentence would read the same in both, keep it in the requirements and cite it from the specification.

## Open Questions

- A detail that no source decides goes in [Open Questions](../specs/open-questions.md), and the specification does not guess at it.
- A choice that a specification makes without a requirement is listed there too, so the owner can confirm it.
