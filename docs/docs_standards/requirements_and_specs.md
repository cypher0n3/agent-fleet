# Requirements and Specifications

## Overview

A designed area of this repository has requirements in [`docs/requirements/requirements.md`](../requirements/requirements.md) and a specification in [`docs/specs/`](../specs/README.md).
Requirements say what the area must do, and the specification says how.
Each fact lives in exactly one of them.

## Requirements

- Write each requirement as one list item, `- R-<AREA>-NNN: <statement>`, with one `SHALL` or `SHALL NOT` statement.
- State behavior that a user, an operator, or another tool can observe, and name a file, command, key, or format only when it is part of the external contract.
- Leave out mechanism: algorithms, internal steps, and function names.
- Never renumber or reuse an id, because other documents and tests cite it.
- Cite an owner ruling by its id in parentheses, once, at the text it governs.

## Specifications

- Describe the mechanism: algorithms, ordering, state, file layout, error handling, and failure modes.
- Start each section with a `Traces To:` line that cites the requirement ids the section implements.
- Keep every requirement traced by at least one section.
- State each shared rule once, in the shared library specification, and cite it elsewhere.
- Publish each state machine and each closed list in the form that its test reads.
- Do not record history, moved text, or superseded text; state the contract only.

## Deciding Where a Fact Goes

- An obligation that someone outside the code can check belongs in the requirements.
- How the code meets it belongs in the specification.
- When a sentence would read the same in both, keep it in the requirements and cite it from the specification.
