"""The shared `help exit-codes [code|name]` lookup that every tool can expose.

Satisfies R-LIB-024 (the exit codes are data that code and documents read).
"""

from __future__ import annotations

from .exit_codes import TABLE


def lookup(query: str | None = None) -> list[dict]:
    """Return the table rows that match `query`, a code such as `10` or a name such as `old_format`; all rows when None.

    Raise ValueError naming every row when nothing matches.

    pre: query is None or isinstance(query, str)
    post: len(__return__) >= 1
    raises: ValueError
    """
    rows = TABLE["codes"]
    if query is None:
        return [dict(row) for row in rows]
    wanted = query.strip().lower().replace("-", "_")
    found = [dict(row) for row in rows if wanted in (str(row["code"]), row["name"])]
    if not found:
        choices = ", ".join(f"{row['code']} {row['name']}" for row in rows)
        raise ValueError(f"{query!r} is not an exit code or name; choose from {choices}")
    return found


def help_document(query: str | None = None) -> dict:
    """Return the output document of `help exit-codes [code|name]`.

    pre: query is None or isinstance(query, str)
    post: list(__return__) == ["exit_codes"]
    raises: ValueError
    """
    return {"exit_codes": lookup(query)}
