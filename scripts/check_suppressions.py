"""Fail when a Python file holds a lint-suppression comment (agent-fleet-lib: The Gate, step 1).

Usage: check_suppressions.py [PATH ...]. With no paths it reads every Python file git tracks or would track.
Only comments count, so look-alike text inside a string passes. Exit 0 when clean, 1 when a comment is found
(each printed as `path:line: text`), 2 when a file cannot be read.
"""

from __future__ import annotations

import io
import re
import subprocess
import sys
import tokenize
from pathlib import Path

SUPPRESSION = re.compile(
    r"#\s*(noqa|pylint:|type:\s*ignore|pragma|nosec|pyright:\s*ignore|mypy:|fmt:\s*(off|skip))", re.IGNORECASE
)


def find_suppressions(source: str) -> list[tuple[int, str]]:
    """Return the line number and text of each suppression comment in `source`.

    pre: source is Python text that tokenizes
    post: every returned line number is at least 1
    """
    tokens = tokenize.generate_tokens(io.StringIO(source).readline)
    return [
        (token.start[0], token.string)
        for token in tokens
        if token.type == tokenize.COMMENT and SUPPRESSION.search(token.string)
    ]


def tracked_python_files() -> list[str]:
    """Return the Python files git tracks or would track, ignored files left out.

    pre: the working directory is inside a git checkout
    post: every returned name ends in .py
    """
    out = subprocess.run(
        ["git", "ls-files", "-co", "--exclude-standard", "-z", "--", "*.py"],
        check=True, capture_output=True, text=True,
    ).stdout
    return [name for name in out.split("\0") if name]


def main(argv: list[str]) -> int:
    """Scan the named files, or every tracked Python file, and return the exit status.

    pre: argv holds file paths, or is empty
    post: the result is 0, 1, or 2
    """
    paths = argv or tracked_python_files()
    found = False
    for path in paths:
        try:
            source = Path(path).read_text(encoding="utf-8")
            hits = find_suppressions(source)
        except (OSError, UnicodeDecodeError, tokenize.TokenError, SyntaxError) as error:
            print(f"Error: cannot scan {path}: {error}", file=sys.stderr)
            return 2
        for number, text in hits:
            print(f"{path}:{number}: {text}")
            found = True
    if found:
        print("Error: suppression comments are not allowed.", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
