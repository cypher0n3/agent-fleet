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
