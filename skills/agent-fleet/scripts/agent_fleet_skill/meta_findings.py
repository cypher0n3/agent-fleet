"""The findings of the meta tool: one record each, from a closed list of codes, shared by `hygiene` and `check`.

Satisfies R-META-007 and R-META-009 (docs/specs/meta-repos.md#hygiene-checks, #meta-repository-needs): a finding is a
record with `code`, `subject`, `status` (`missing` or `wrong`), `path`, and `detail`; a hygiene finding also names
the `repo` and the `rule` it breaks, which is its code.
"""

from __future__ import annotations

from pathlib import Path

CODES = (
    "meta_missing", "owner_questions_unset", "owner_questions_missing", "child_uninitialized", "gitignore_entry",
    "recipe_missing", "instruction_file_missing", "inbox_unusable", "child_unlistable", "meta_worktree",
    "meta_branch", "worktree_in_child", "worktree_misplaced", "worktree_missing", "folder_unlisted",
    "stray_worktree_folder", "worktrees_not_ignored")
STATUSES = ("missing", "wrong")


def shown(root: Path, path: Path) -> str:
    """Return `path` relative to the meta checkout when it is inside it, else as given."""
    try:
        return str(path.relative_to(root)) or "."
    except ValueError:
        return str(path)


def finding(code: str, subject: str, status: str, path: str, detail: str, repo: str | None = None) -> dict:
    """Return one finding; a code or a status outside the closed lists is a programming error."""
    if code not in CODES or status not in STATUSES:
        raise ValueError(f"{code!r} or {status!r} is not in the closed list")
    record = {"code": code, "subject": subject, "status": status, "path": path, "detail": detail}
    if repo is not None:
        record["repo"] = repo
        record["rule"] = code
    return record
