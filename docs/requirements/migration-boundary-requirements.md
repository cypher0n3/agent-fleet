# Migration Boundary Requirements

## Overview

These requirements keep migration out of this repository.

## Requirements

Each requirement ends with a `Carries:` line, and with an `Amends:` line where it changes an existing requirement.

### R-MIG-001: No Migration Code

The repository SHALL contain no code that converts an old-format file or an old location to a new one.

Carries: new.

### R-MIG-002: No Second Reader

The repository SHALL contain no code path that reads an old format, an old file name form, or an old key name, other than the check that refuses it.

Carries: new.

### R-MIG-003: Formats Are Published for the Migration Skill

The repository SHALL publish each new format's schema, so that a separate tool can write files the suite accepts.

Carries: new.

### R-MIG-004: A Migrated Record Has Every Required Value

A record that the migration skill writes SHALL hold every value that the new format requires, with no gap, no placeholder, and no exemption from the schema for migrated records, so that no required field, such as an agent type, an `applied_by`, a history `actor`, or an instant, is null or invented.
The migrating agent SHALL find a missing value, in the agents map, the installed agent definitions, git history, logs, or inbox records, or SHALL ask the operator.
The migration skill's plan SHALL list every missing value with where it looked, and its apply step SHALL refuse until a supplied mapping covers them all.
A silent default that passed with nobody applying it SHALL stay an open card, and SHALL NOT become an `interim` ruling, unless the agent finds who acted on it.

Carries: new (owner decision, OQ-16).
