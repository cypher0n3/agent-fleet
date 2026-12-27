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

The repository holds the requirements and a draft specification for the rebuild.
The skills themselves are not moved here yet.
Read the [documentation index](docs/README.md) to start.

## License

The repository uses separate licenses for code and tooling and for skill and documentation content.
The [LICENSE](LICENSE) file has the details.
