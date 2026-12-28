"""`check`: each missing need of a meta repository, as findings, plus the commands run on every root.

Satisfies R-META-009, R-META-012, R-META-013, and R-META-014 (docs/specs/meta-repos.md#meta-repository-needs,
#checks-on-worktrees, #reporting-every-error, #missing-inboxes): a need that is missing or wrong is a finding in
`items`; a missing gate and a missing `AGENTS.override.md` are warnings; the hygiene findings are included; each
`--command` runs once per root through the shared check report, without a shell; and a known agent's missing inbox
is created, or only noted with a dry run, and a folder that cannot be made is an `inbox_unusable` finding.
"""

from __future__ import annotations

import re
import shlex
from pathlib import Path

from agent_fleet_lib.check_report import Collector
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fleet_config import FleetConfig

from . import inbox, meta_hygiene, meta_inventory
from .meta_findings import finding

RECIPES = ("setup", "sync", "status", "wt-add", "commit", "lint")
INSTRUCTIONS = {"meta.md": "meta_missing", "AGENTS.md": "instruction_file_missing"}
OVERRIDE = "AGENTS.override.md"
LOCAL = "local"
JUSTFILES = ("justfile", "Justfile", ".justfile")


def recipes(text: str) -> set[str]:
    """Return the names of the recipes of a justfile's text: the unindented lines with a lone `:` after the name."""
    found = set()
    for line in text.splitlines():
        match = re.match(r"@?([A-Za-z_][\w-]*)", line) if line[:1] not in ("", " ", "\t", "#") else None
        rest = line[match.end():].lstrip() if match else ""
        if match and ":" in rest and not rest.startswith((":=", "=")):
            found.add(match.group(1))
    return found


def _needs(config: FleetConfig, root: Path, found: list[dict], warnings: list[str]) -> None:
    block = meta_inventory.require_block(config)
    questions = block.get("owner_questions")
    if not questions:
        found.append(finding("owner_questions_unset", root.name, "missing", "meta.owner_questions",
                             "the owner question folder is not set"))
    elif not (root / str(questions)).is_dir():
        found.append(finding("owner_questions_missing", root.name, "missing", str(questions),
                             "the owner question folder does not exist"))
    layout = meta_inventory.layout(config)
    kids = meta_inventory.children(config)
    for item in kids:
        if not item.initialized:
            found.append(finding("child_uninitialized", item.name, "missing", item.path,
                                 "the child is not initialized; run the sync recipe"))
        if item.name not in meta_inventory.gates(config):
            warnings.append(f"{item.name}: meta.gates has no entry, so a pin that needs a gate stops")
    wanted = [(f"{item.name}_worktrees/", f"{item.name}_worktrees/probe") for item in kids
              if layout == meta_inventory.LAYOUTS[0]] + [(f"{LOCAL}/", f"{LOCAL}/probe")]
    for entry, probe in wanted:
        if not meta_hygiene.ignored(root, probe):
            found.append(finding("gitignore_entry", entry, "missing", ".gitignore",
                                 f"the meta .gitignore does not list {entry}"))
    file = next((root / name for name in JUSTFILES if (root / name).is_file()), None)
    have = recipes(file.read_text(encoding="utf-8", errors="replace")) if file else set()
    for recipe in RECIPES:
        if recipe not in have:
            found.append(finding("recipe_missing", recipe, "missing", file.name if file else "justfile",
                                 f"the justfile has no recipe {recipe}"))
    for name, code in INSTRUCTIONS.items():
        if not (root / name).is_file():
            found.append(finding(code, name, "missing", name,
                                 f"the meta root has no {name}"))
    if not (root / OVERRIDE).is_file():
        warnings.append(f"the meta root has no {OVERRIDE}")


def _inboxes(config: FleetConfig, dry_run: bool, found: list[dict], notes: list[dict]) -> list[str]:
    paths: list[str] = []
    for key in sorted(config.agents):
        mine: list[dict] = []
        try:
            inbox.ensure(config, key, dry_run, mine)
        except (FleetError, OSError) as error:
            found.append(finding("inbox_unusable", key, "wrong", str(config.resolve_path(config.inbox, key)),
                                 str(error)))
        notes.extend(mine)
        paths.extend(item["file"] for item in mine)
    return paths


def _commands(config: FleetConfig, commands: list[str], report: Collector) -> None:
    for where in meta_hygiene.roots(config):
        name = f"{{child: {where['child']}, path: {where['path']}, branch: {where['branch']}}}"
        for command in commands:
            argv = [word.replace("{root}", str(where["folder"])) for word in shlex.split(command)]
            report.run_command(name, argv, where["folder"])


def run(config: FleetConfig, commands: list[str], dry_run: bool) -> dict:
    """Run every check; return the findings, the inbox paths made or to make, their notes, and the check report."""
    root = meta_inventory.meta_root(config)
    found: list[dict] = []
    warnings: list[str] = []
    notes: list[dict] = []
    report = Collector()
    if not (root / ".git").exists():
        found.append(finding("meta_missing", root.name, "missing", str(root),
                             "the meta checkout is missing or is not a git repository"))
    else:
        _needs(config, root, found, warnings)
        found.extend(meta_hygiene.scan(config))
    made = _inboxes(config, dry_run, found, notes)
    if (root / ".git").exists():
        _commands(config, commands, report)
    for item in found:
        report.error(f"{item['subject']}: {item['detail']}", item["code"])
    for text in warnings:
        report.warning(text)
    return {"items": found, "made": made, "notes": notes, "report": report}
