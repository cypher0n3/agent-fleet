# Old-Format Refusal

## Overview

This specification says how a tool tells an old-format file from a new one, how it refuses the old one, and what stays out of this repository.
It meets the [Old Format Requirements](../requirements/old-format-requirements.md) and the [Migration Boundary Requirements](../requirements/migration-boundary-requirements.md).
The formats that count as new are those of [File Formats](file-formats.md).

## Reading the Header

Traces To: R-COMPAT-001, R-COMPAT-004, R-FMT-025, R-MIG-002

One function, `file_check.read_header(path, expected_kind)`, in `agent-fleet-lib` is the only code that decides whether a file is old, and every tool loads every tool-maintained file through it.
It does these steps in order.

1. Read the first lines of the file without a full parse, and look for a top-level `schema` field and a top-level `kind` field, or for the same two fields in the first front matter block or the first NDJSON record.
2. When either field is missing, the file is in an old format.
3. When `schema` is an integer lower than the tool's supported version, the file is in an old format.
4. When `schema` is higher than the tool's supported version, or `kind` is not the kind that the caller expects, the file is unsupported.
5. Otherwise the file is new, and the tool parses it and checks it against its schema.

The function looks only at the two header fields.
It never guesses from the shape of the file, the key names, or the file name.
The caller reads no old key name, no old file name form, and no old format beyond this check (R-MIG-002).
The one exception is the role-free `agents` map of the fleet configuration, a map that has entries and no `role` key in any of them, which the fleet configuration reader refuses with `old_format` and the remedy of running the `agent-fleet-migrate` skill (Q-ROLES).
A file that fails to parse but has a valid new header is a damaged new file, which the repair rules of the carried file-repair specification handle.
A file that fails to parse and has no valid header is reported as old, because the tool cannot tell and must not rewrite it.

## The Refusal

Traces To: R-COMPAT-002, R-COMPAT-003, R-COMPAT-005, R-OUT-008

A tool that meets an old file fails with the error record `old_format` and exits with code `11`, and it leaves the file unchanged.
The record holds `subject` (the file's path), `message` (which says that the file is in an old format), and a remedy that names the `agent-fleet-migrate` skill as the way to convert it.
A newer or wrong-kind file fails with the error record `unsupported_file` and exit code `1`, with the supported `schema` and the file's `kind` as fields.

The tool does not repair an old file as a hand edit.
The hand-edit repair of the carried repair rules never runs on a file that failed the header check, so it cannot rewrite part of an old file and hide the need to migrate.
The load path takes no lock for write and writes no repaired copy of an old file.

## Long-Running Tools and Many Files

Traces To: R-COMPAT-006, R-COMPAT-007

The fleet monitor reports an old-format file as the degraded condition `old_format_file`, with the file's path and the migration skill in the condition's detail, and it keeps running.
It exits only when the file is its own policy or its own state file, and then it exits with code `11` after it records the error.
A command that reads many files collects every refusal, continues with the files it can read, and reports all of them: the document has the data it read, and `errors` holds one `old_format` record for each refused file.
Such a command exits with code `11` when any file was refused as old, and otherwise with its usual code.

## Boundary With the Migration Skill

Traces To: R-MIG-001, R-MIG-002, R-MIG-003, R-MIG-004

This repository contains no code that converts an old file or an old location to a new one, and no second reader of an old format.
Its only knowledge of the old formats is the header check above.
It publishes each new format's schema file and the [schema index](file-formats.md#schemas), so the separate `agent-fleet-migrate` skill can write files that the suite accepts and test them against the same schemas.
The cut-over of a host, the removal of the old copies of the skills, and the restart of the fleet monitor are the host's own steps, outside this repository.

The schemas have no exemption for a migrated record: every required field must hold a real value, so a file that the migration skill writes with a gap fails the same validation as any other file (R-MIG-004).
The migration skill's plan lists each missing value, such as an agent type, an `applied_by`, a history `actor`, or an instant, with where it looked, and its apply step refuses until a supplied mapping covers them all, which is the skill's own contract and not code in this repository.
