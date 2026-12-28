# Agent Fleet

## Overview

This repository holds the agent fleet suite: a set of skills that let several AI coding agents work together on one project.
The suite has five skills and one shared skill.

- `agent-fleet`: the fleet monitor, mail, kickoff, backends, budget, and setup tools.
- `herdr`: the safe-send tool that delivers a message to an agent only when its input box is empty.
- `decision-log`: a log of decisions and questions that need an owner's answer.
- `work-log`: an append-only log of what was done and learned.
- `task-management`: a task file and its command-line tool.
- `agent-fleet-lib`: the shared code that the other five skills load.

## Status

The repository holds the requirements, the specification, and the first build of every skill.
The `agent-fleet` skill text is still a draft, in `skills/agent-fleet/SKILL.md.draft`, until the owner approves it.
Read the [documentation index](docs/README.md) to start.

## Development

Run `just ci` for the full gate: lint, the bootstrap check, the tests, and 100% line and branch coverage.
The code uses only the Python standard library and runs on Python 3.11 or newer.

## License

The repository uses separate licenses for code and tooling and for skill and documentation content.
The [LICENSE](LICENSE) file has the details.
