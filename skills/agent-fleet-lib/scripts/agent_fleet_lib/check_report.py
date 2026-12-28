"""The shared check report: every check runs, every error is collected, and the report ends in one summary line.

Satisfies R-META-013 and R-OUT-016 (docs/specs/meta-repos.md#reporting-every-error and
docs/specs/output-contracts.md#check-reports). An error goes to a collector and does not end the run. The report is
`checks` (a list of `name`, `status`, `exit_code`, `duration_seconds`, and `output_tail`, with `status` one of `ok`,
`failed`, `timeout`, and `error`), `warnings` (a list of `message`), and `summary` (`errors`, `checks`, and
`error_lines`). The text view prints the warnings, then each error as `error: [<check>] <text>` with a multi-line
error's further lines indented by two spaces, then exactly one last line,
`Summary: <errors> errors in <checks> checks; <lines> error lines above`, so a reader that runs `tail -n <lines + 1>`
sees every error and nothing else. A warning never counts and never changes the exit status. A command runs without
a shell, with no input, and with a time limit.
"""

from __future__ import annotations

import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import TextIO

STATUSES = ("ok", "failed", "timeout", "error")
TAIL_LINES = 20
DEFAULT_TIMEOUT = 600.0
UNNAMED = "(unnamed)"


def _tail(text: str) -> list[str]:
    return text.splitlines()[-TAIL_LINES:]


class Collector:
    """The errors, warnings, and command runs of one report."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self.checks: list[dict] = []
        self.errors: list[tuple[str, str]] = []
        self.warnings: list[str] = []

    def error(self, message: str, check: str = "") -> None:
        """Collect one error of `check`; the run goes on."""
        self.errors.append((check or UNNAMED, message))

    def warning(self, message: str) -> None:
        """Collect one warning."""
        self.warnings.append(message)

    def run_command(self, name: str, argv: list[str], cwd: Path, timeout: float = DEFAULT_TIMEOUT) -> dict:
        """Run `argv` in `cwd` and record the check; a failure, timeout, or unstartable command is an error."""
        started = self.clock()
        status, code, output = "ok", 0, ""
        try:
            done = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, errors="replace", check=False,
                                  stdin=subprocess.DEVNULL, timeout=timeout)
            code, output = done.returncode, done.stdout + done.stderr
            status = "failed" if code else "ok"
        except subprocess.TimeoutExpired as error:
            status, code = "timeout", -1
            output = f"timed out after {timeout:g} seconds\n" + (error.stdout or b"").decode("utf-8", "replace")
        except OSError as error:
            status, code, output = "error", -1, f"cannot run: {error}"
        check = {"name": name, "status": status, "exit_code": code,
                 "duration_seconds": round(self.clock() - started, 3), "output_tail": _tail(output)}
        self.checks.append(check)
        if status != "ok":
            self.error("\n".join([f"{status} (exit {code})", *check["output_tail"]]), name)
        return check

    def error_lines(self) -> list[str]:
        """Return the lines the text view prints for the errors, in order."""
        lines: list[str] = []
        for check, message in self.errors:
            first, *more = message.split("\n")
            lines += [f"error: [{check}] {first}", *(f"  {line}" for line in more)]
        return lines

    def summary(self) -> dict:
        """Return `errors`, `checks` (the distinct checks that reported an error), and `error_lines`."""
        return {"errors": len(self.errors), "checks": len({check for check, _ in self.errors}),
                "error_lines": len(self.error_lines())}

    def summary_line(self) -> str:
        """Return the last line of the text view."""
        found = self.summary()
        return (f"Summary: {found['errors']} errors in {found['checks']} checks; "
                f"{found['error_lines']} error lines above")

    def document(self) -> dict:
        """Return the report's keys: `checks`, `warnings`, and `summary`, which is last."""
        return {"checks": list(self.checks), "warnings": [{"message": text} for text in self.warnings],
                "summary": self.summary()}

    def text(self) -> str:
        """Return the text view: warnings, errors, then the one summary line."""
        lines = [f"warning: {text}" for text in self.warnings] + self.error_lines() + [self.summary_line()]
        return "\n".join(lines) + "\n"

    def status(self) -> int:
        """Return the exit status: 0 without errors, 1 (`general_error`) with any."""
        return 1 if self.errors else 0

    def finish(self, out: TextIO) -> int:
        """Print the text view and return the exit status."""
        out.write(self.text())
        return self.status()
