"""The error collector of a check that runs every check and keeps going after a failure.

Satisfies R-META-013 and R-SETUP-004 (docs/specs/meta-repos.md#reporting-every-error): each error goes to the
collector, and the report ends with one summary line, `Summary: <errors> errors in <checks> checks; <lines> error
lines above`, so `tail -n <lines + 1>` shows every error and the summary and nothing else.
"""

from __future__ import annotations

from typing import TextIO

UNNAMED = "(unnamed)"


class Collector:
    """The errors and warnings of one run; warnings never count and never change the exit status."""

    def __init__(self) -> None:
        self.errors: list[tuple[str, str]] = []
        self.warnings: list[str] = []

    def error(self, message: str, check: str = "") -> None:
        """Record one error under the check that found it."""
        self.errors.append((check or UNNAMED, message))

    def warning(self, message: str) -> None:
        """Record one warning."""
        self.warnings.append(message)

    def lines(self) -> list[str]:
        """Return the error lines: the first line of each error, then each further line indented by two spaces."""
        found: list[str] = []
        for check, message in self.errors:
            first, *more = message.splitlines() or [""]
            found += [f"error: [{check}] {first}", *(f"  {line}" for line in more)]
        return found

    @property
    def error_lines(self) -> int:
        """The number of lines the errors print."""
        return len(self.lines())

    def summary(self) -> str:
        """Return the summary line, which has one form whatever the counts."""
        checks = len({check for check, _message in self.errors})
        return f"Summary: {len(self.errors)} errors in {checks} checks; {self.error_lines} error lines above"

    def text(self) -> str:
        """Return the warnings, the error lines, and the summary line, which is last."""
        return "".join(f"warning: {text}\n" for text in self.warnings) + "".join(
            f"{line}\n" for line in self.lines()) + self.summary() + "\n"

    def finish(self, out: TextIO) -> int:
        """Print the report and return the exit status: 0 without errors, else 1 (`general_error`)."""
        out.write(self.text())
        return 1 if self.errors else 0
