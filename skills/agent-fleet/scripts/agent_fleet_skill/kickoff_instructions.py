"""The instruction files kickoff lists, from least to most specific, so an agent that skipped one can see it.

Satisfies R-PEER-003 and docs/specs/fleet-config.md#instruction-order (the user-wide file, the repo root's, the
agent root's `AGENTS.md`, the lane's for a peer, then the agent's own), R-META-008 (a meta root and each child the
agent touches add `meta.md`, `AGENTS.md`, and `AGENTS.override.md`, in that order, and the more specific level wins).
A missing file is skipped. The child files are read from the child's main checkout, since a worktree is not known
at kickoff. The user-wide files are the `AGENTS.md` of each folder of `USER_WIDE_FOLDERS` that has one, in that order.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from agent_fleet_lib.fleet_config import FleetConfig

from . import meta_inventory

ONE_LEVEL = ("meta.md", "AGENTS.md", "AGENTS.override.md")
USER_WIDE_FOLDERS = (".agents", ".claude", ".codex")


def _level(folder: Path, level: str, names: tuple[str, ...] = ONE_LEVEL) -> list[dict]:
    return [{"path": str(folder / name), "level": level} for name in names if (folder / name).is_file()]


def listing(config: FleetConfig, key: str, environ: Mapping[str, str], touched: set[str]) -> list[dict]:
    """Return `path` and `level` of each instruction file that exists for agent `key`, in reading order.

    `touched` holds the names of the repositories the agent's open tasks name.
    """
    home = Path(environ.get("HOME", "").strip() or Path.home())
    found: list[dict] = []
    for folder in USER_WIDE_FOLDERS:
        found += _level(home / folder, "user", ("AGENTS.md",))
    found += _level(config.work_root, "root")
    agents = config.work_root / config.root
    if meta_inventory.meta_block(config) is not None:
        root = meta_inventory.meta_root(config)
        found += _level(root, "meta") if root != config.work_root else []
        found += [item for entry in meta_inventory.children(config) if entry.name in touched and entry.initialized
                  for item in _level(entry.folder, "child")]
    found += _level(agents, "shared", ("AGENTS.md",))
    lane = config.agents[key].get("lane")
    found += _level(agents / f"+{lane}", "lane", ("AGENTS.md",)) if lane else []
    own = config.resolve_path(config.agents_file, key)
    return found + ([{"path": str(own), "level": "agent"}] if own.is_file() else [])
