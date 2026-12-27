# Packaging and Install Requirements

## Overview

These requirements cover what the repository holds and how it installs.

## Requirements

Each requirement ends with a `Carries:` line, and with an `Amends:` line where it changes an existing requirement.

### R-PKG-001: One Repository Holds the Suite

The repository SHALL hold the five skills and all code they share, with no code needed from the host skills collection at run time.

Carries: new.

### R-PKG-002: Installable as an External Skill Source

The host skills collection SHALL be able to install all five skills from this repository's git address with one source entry.

Carries: new.

### R-PKG-003: Shared Code is its Own Skill

The shared code SHALL be a sixth skill, `agent-fleet-lib`, with its own `SKILL.md`, and the other five skills SHALL load it from its installed location.

Rationale: the external-skills installer links only folders holding a `SKILL.md`, and the owner chose an explicit skill over path tricks or copies.

Carries: new (owner decision).

### R-PKG-004: One Copy of Shared Code in the Source

The repository SHALL keep one source copy of each shared module, and any other copy SHALL be generated from it and checked by the gate.

Carries: new.

### R-PKG-005: Tools Find Each Other From Their Own Location

A tool SHALL find the shared code and the other skills' tools from its own installed location, and SHALL NOT depend on a fixed path under a home folder.

Amends: R-FLEET-024.

Carries: new.

### R-PKG-006: Skill Names Stay the Same

The five skills SHALL keep their current names, command names, and switch names.

Rationale: agent instructions and service units already call them by these names.

Carries: new.

### R-PKG-007: A Missing Sibling Skill is Reported

A tool that needs another skill of the suite SHALL fail with an error that names the missing skill and how to install it, when that skill is absent.

Carries: new.

### R-PKG-008: No Private Detail in the Repository

The repository SHALL NOT contain a private repository name, an agent name from a real fleet, a host name, a real fleet name, or a path that includes a user name.

Carries: new.

### R-PKG-009: Requirements and Specifications Move With the Code

The repository SHALL hold the requirements and specifications for everything it ships, and each carried requirement SHALL keep its existing id.

Carries: new.

### R-PKG-010: The Host Skills Collection Owns Sync Checks

The skills-sync check SHALL live in the host skills collection, and SHALL report how far its own checkout and each git external source clone, including this repository's, are behind; this repository SHALL NOT contain a sync check.

Amends: R-SETUP-008, R-SETUP-009, R-ROLE-026 (they move to the host skills collection).

Carries: new (owner decision).

### R-PKG-011: Private Patterns Are Kept Outside the Repository

The private-detail scan SHALL read its patterns from a local file outside the repository and, in hosted checks, from a protected secret, and SHALL never print a pattern.
When the local file is absent, the scan SHALL print a visible note that the private-pattern scan was skipped and SHALL still run the generic home-path and user-name scan.
The hosted check SHALL run the full scan.

Carries: new (owner decision, OQ-08).
