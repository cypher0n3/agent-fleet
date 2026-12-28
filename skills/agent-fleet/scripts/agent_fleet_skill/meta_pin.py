"""The pin: one commit that moves the submodule pointers of a landed unit, after a fixed order of checks.

Satisfies R-META-003, R-META-004, and R-META-016 (docs/specs/meta-repos.md#pin-tool): the caller is the
operator or the `pin_owner`; each SHA is on its child's target branch and has evidence for exactly that SHA; the meta
checkout is on `main`, clean, and holds nothing staged; only submodule pointers are staged; the commit has no
trailer; and the meta lock `<meta>/.git/fleet-meta.lock` is held from the staged check to the commit.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from agent_fleet_lib import locked_file
from agent_fleet_lib.errors import FleetError, remedy
from agent_fleet_lib.fleet_config import FleetConfig

from . import board, git_run, meta_board, meta_evidence, meta_inventory, roles
from .cli_run import Process

LOCK = "fleet-meta.lock"
LOCK_WAIT = 30.0


def _seat_name(row: dict, config: FleetConfig) -> str | None:
    """Return the lowercase name of a herdr seat, or None when its fleet suffix is not this fleet's."""
    name, _, fleet = str(row.get("name") or "").partition("@")
    if fleet and fleet != (config.fleet or None):
        return None
    return name.lower()


def _owner_names(config: FleetConfig, owner: str) -> set[str]:
    """Return the lowercase agent names that `pin_owner` allows; `captain` is the captain entry, else the admiral."""
    if owner != "captain":
        return {owner.lower()}
    keyed = [key for key in config.agents if roles.role_of(config, key) == "captain"]
    keyed = keyed or [key for key in config.agents if key.lower() == "captain"]
    keyed = keyed or [key for key in config.agents if roles.role_of(config, key) == "admiral"]
    return {key.lower() for key in keyed}


def check_caller(config: FleetConfig, process: Process) -> str:
    """Return `operator` or the seat's name when the caller may pin; anyone else is `not_pin_owner`."""
    pane = process.environ.get("HERDR_PANE_ID")
    if not pane:
        return "operator"
    owner = str(meta_inventory.require_block(config).get("pin_owner", "captain"))
    seat = next((row for row in process.herdr().agents() if str(row.get("pane_id") or "") == pane), None)
    name = _seat_name(seat, config) if seat else None
    if name is None or name not in _owner_names(config, owner):
        raise FleetError("not_pin_owner", f"the caller on pane {pane} is not the pin owner {owner!r}",
                         subject=pane, candidates=sorted(_owner_names(config, owner)))
    return name


def _commit_of(item: meta_inventory.Child, text: str) -> str:
    if text.startswith("-"):
        raise FleetError("invalid_input", f"{text!r} is not a commit", subject=item.name)
    return git_run.output(item.folder, "rev-parse", "--verify", f"{text}^{{commit}}")


def _given(config: FleetConfig, pairs: list[str]) -> dict[str, str]:
    found: dict[str, str] = {}
    for pair in pairs:
        name, separator, commit = pair.partition("=")
        if not separator or not commit:
            raise FleetError("invalid_input", f"{pair!r} is not <child>=<sha>", subject=pair)
        found[name] = _commit_of(meta_inventory.child(config, name), commit)
    return found


def refusal(config: FleetConfig, task: dict, name: str, commit: str, tip: str) -> None:
    """Raise the error that names the step the child's commit fails: where it is, then its evidence."""
    item = meta_inventory.child(config, name)
    if not meta_evidence.reachable(item, commit, tip):
        raise FleetError("child_not_landed", f"{name}: {commit[:12]} is not on the target branch {item.branch}",
                         subject=name, commit=commit, tip=tip)
    entry = meta_board.latest(task, name)
    if entry is None:
        raise FleetError("evidence_missing", f"{name}: the task {task['id']} holds no gate evidence", subject=name)
    if str(entry.get("commit")) != commit:
        raise FleetError("evidence_mismatch", f"{name}: the evidence is for {entry.get('commit')}, not {commit}",
                         subject=name, evidence=str(entry.get("commit")), pinned=commit)
    if "request" not in entry and name not in meta_inventory.gates(config):
        raise FleetError("gate_missing", f"{name} has no entry in meta.gates", subject=name,
                         remedies=[remedy("add the gate to meta.gates of the fleet configuration")])
    why = meta_evidence.problem(config, name, entry)
    if why:
        raise FleetError("evidence_mismatch", f"{name}: {why}", subject=name, evidence=str(entry.get("commit")),
                         pinned=commit)


def _clean(root: Path) -> None:
    """Refuse unless the meta checkout is on `main`, has no change outside submodule pointers, and stages nothing."""
    code, branch = git_run.result(root, "symbolic-ref", "--short", "-q", "HEAD")
    if code or branch != meta_inventory.DEFAULT_BRANCH:
        raise FleetError("meta_not_clean", f"the meta checkout is on {branch or '(detached)'}, not main",
                         subject=str(root))
    dirty = git_run.lines(root, "status", "--porcelain", "--ignore-submodules=all")
    staged = git_run.lines(root, "diff", "--cached", "--name-only", "--ignore-submodules=none")
    if dirty or staged:
        raise FleetError("meta_not_clean", "the meta checkout has changes or staged paths", subject=str(root),
                         paths=[*dirty, *staged][:20])


def message(unit: dict, pins: list[tuple[str, str, str]]) -> str:
    """Return the commit message: subject, one line per child, and the unit line; no trailer."""
    title = str(unit.get("title", unit["id"]))
    body = [f"{name} {commit[:12]} {subject}" for name, commit, subject in pins]
    return "\n".join([f"pin: {', '.join(name for name, _c, _s in pins)} for {title}", "", *body,
                      f"unit: {unit['id']}"]) + "\n"


def _stage(root: Path, pins: list[tuple[str, str, str]], paths: dict[str, str]) -> None:
    """Stage the submodule pointers and stop unless the index then holds only those paths, and some change."""
    for name, commit, _subject in pins:
        git_run.output(root, "update-index", "--cacheinfo", f"160000,{commit},{paths[name]}")
    staged = set(git_run.lines(root, "diff", "--cached", "--name-only", "--ignore-submodules=none"))
    if not staged:
        raise FleetError("invalid_input", "the meta repository already points at these commits", subject=str(root))
    if not staged <= set(paths.values()):
        raise FleetError("meta_not_clean", "the index holds paths besides the submodule pointers",
                         subject=str(root), paths=sorted(staged))


def pin(config: FleetConfig, process: Process, unit: str, given: list[str], dry_run: bool) -> dict:
    """Run the pin's ordered decision and return its `result` record."""
    meta_inventory.require_block(config)
    caller = check_caller(config, process)
    task = meta_board.find(board.load(meta_board.board_path(config, process.environ)), unit)
    names = meta_evidence.unit_repos(config, task)
    if not names:
        raise FleetError("invalid_input", f"the task {unit} names no child to pin", subject=unit)
    commits = _given(config, given)
    stray = [name for name in commits if name not in names]
    if stray:
        raise FleetError("invalid_input", f"{stray[0]!r} is not a child of the unit {unit}", subject=stray[0],
                         candidates=names)
    root = meta_inventory.meta_root(config)
    items = {name: meta_inventory.child(config, name) for name in names}
    for name, item in items.items():
        meta_inventory.require_initialized(item)
        tip = meta_inventory.tip(item)
        commits.setdefault(name, tip)
        refusal(config, task, name, commits[name], tip)
    with locked_file.locked(root / ".git" / LOCK, LOCK_WAIT):
        return _commit(root, task, commits, items, dry_run, caller)


def _commit(root: Path, task: dict, commits: dict[str, str],
            items: Mapping[str, meta_inventory.Child], dry_run: bool, caller: str) -> dict:
    _clean(root)
    pins = [(name, commits[name], git_run.output(items[name].folder, "log", "-1", "--format=%s", commits[name]))
            for name in items]
    result = {"unit": task["id"], "children": {name: commits[name] for name in items}, "caller": caller,
              "outcome": "would_pin"}
    if dry_run:
        return result
    paths = {name: items[name].path for name in items}
    try:
        _stage(root, pins, paths)
        git_run.output(root, "commit", "-q", "-m", message(task, pins))
    except FleetError as error:
        failed = git_run.result(root, "reset", "-q", "--", *paths.values())[0]
        if failed:
            error.details["unstage_failed"] = True
        raise
    result.update(outcome="pinned", commit=git_run.output(root, "rev-parse", "HEAD"))
    return result
