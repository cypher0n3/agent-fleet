# Old Format Requirements

## Overview

These requirements cover files written before the format changes.

## Requirements

Each requirement ends with a `Carries:` line, and with an `Amends:` line where it changes an existing requirement.

### R-COMPAT-001: Only the New Formats Are Read and Written

Each tool SHALL read and write only the formats this document and its specifications define.

Carries: new.

### R-COMPAT-002: Old Formats Are Refused

A tool that meets a file in an old format SHALL fail with an error, and SHALL leave the file unchanged.

Carries: new.

### R-COMPAT-003: The Refusal Names the Fix

The error for an old-format file SHALL name the file, say that it is in an old format, and name the `agent-fleet-migrate` skill as the way to convert it.

Carries: new.

### R-COMPAT-004: Old and New Are Told Apart by Schema and Kind

A file without the `schema` and `kind` fields of R-FMT-025, or with an older `schema`, SHALL be treated as an old-format file, and a tool SHALL NOT guess from its shape.
The one exception is a fleet configuration whose `agents` map has entries and no `role` key in any of them: it SHALL be treated as an old-format file despite a current header, refused with the old-format error and a remedy that names the `agent-fleet-migrate` skill, because roles were added to the map without a new `schema` version (Q-ROLES).

Amended by: Q-COMPAT4.

Carries: new.

### R-COMPAT-005: Old is Not the Same as Damaged

A tool SHALL report an old-format file with the old-format error, and SHALL NOT repair it as a hand edit.

Rationale: the hand-edit repair of R-FLEET-094 would otherwise rewrite part of an old file and hide the need to migrate.

Amends: R-FLEET-094, R-FLEET-096.

Carries: new.

### R-COMPAT-006: A Long-Running Tool Reports and Keeps Running

The fleet monitor SHALL report an old-format file as a degraded state that names the file and the migration skill, and SHALL NOT exit because of it, unless the file is its own policy or state file.

Carries: R-FLEET-007, R-FLEET-041 (applied to old formats).

### R-COMPAT-007: A Refusal in One File Does Not Hide the Others

A command that reads many files SHALL report each old-format file it refused, SHALL still report what it read from the others, and SHALL exit with an error status.

Carries: R-FLEET-246 (applied to old formats).
