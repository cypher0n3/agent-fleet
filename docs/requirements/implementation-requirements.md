# Implementation Requirements

## Overview

These requirements cover the language and the quality gate.

## Requirements

Each requirement ends with a `Carries:` line, and with an `Amends:` line where it changes an existing requirement.

### R-IMPL-001: Python Standard Library Only

Every tool and shared module SHALL run on Python with the standard library alone.

Carries: R-FLEET-023.

### R-IMPL-002: No Compiled Parts

The repository SHALL ship no compiled binary and SHALL need no build step to run a tool.

Carries: new.

### R-IMPL-003: Python 3.11 on Linux and macOS

Every tool SHALL run on Python 3.11 or newer on Linux and macOS, and the gate SHALL run the tests on Python 3.11 and on the latest Python release; Windows is not supported.

Carries: new (owner decision).

### R-IMPL-004: One Gate

`just ci` SHALL run every check the repository requires, and the hosted checks SHALL run the same gate.

Carries: R-FLEET-023.

### R-IMPL-005: Offline Tests

Every test SHALL run with no network access and without a running herdr server.

Carries: R-FLEET-023.

### R-IMPL-006: Coverage Does Not Drop

The gate SHALL fail when line or branch coverage of the suite's code falls below 100 percent.

Carries: R-FLEET-023.

### R-IMPL-007: No Lint Suppressions

The code SHALL pass the configured linters with no suppression comments.

Carries: R-FLEET-023.

### R-IMPL-008: Every Carried Requirement Has a Test

Each carried and each new requirement SHALL be cited by at least one specification section and at least one test.

Carries: new.
