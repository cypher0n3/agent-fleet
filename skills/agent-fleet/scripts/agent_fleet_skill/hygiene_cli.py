"""The command line of `repo_hygiene.py`: count branches and worktrees per declared repository against caps.

Satisfies R-FLEET-033 (counts come from git on every run, are compared with a cap, and print as YAML with an over-cap
flag; the tool is read-only), docs/specs/agent-fleet.md#tooling-placement (caps default to 20 each, and in `--fleet`
mode come from `quartermaster.hygiene.branch_cap` and `worktree_cap` of the fleet's policy; the status is `0`, `1` for
an over-cap repository with the findings in the document or for a count that fails, and `16` for a configuration that
cannot be loaded), docs/specs/cli-tolerance.md (`--fleet-name`, `--max-branches`, `--max-worktrees`, `--output`), and
docs/specs/file-formats-agent-fleet.md#hygiene-result-file (`--result` replaces the file, kind
`agent-fleet-hygiene`, whole; the printed document adds a `summary`).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TextIO

from agent_fleet_lib import envelope, file_kinds, fleet_config, time_forms, tolerant_cli, yaml_subset
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.input_repair import CommandSpec, Field
from agent_fleet_lib.schema_lite import load_schema
from agent_fleet_lib.tolerant_cli import Cli, Command

from . import budget_policy, cli_run, hygiene_repos, real_ports
from .herdr_ports import Run, system_run

DEFAULT_CAP = 20
KIND = "agent-fleet-hygiene"
SCHEMA = load_schema(file_kinds.schema_file(KIND))
FIELDS = ("fleet", "config", "branch_cap", "worktree_cap", "result")
SYNONYMS = {"fleet_name": "fleet", "max_branches": "branch_cap", "max_worktrees": "worktree_cap", "output": "result"}
SPEC = CommandSpec("", tuple(Field(name) for name in FIELDS), SYNONYMS, changes=False)
CLI = Cli((Command(SPEC, frozenset(), frozenset(), (), summary="Count branches and worktrees against their caps"),))


@dataclass
class Seams:
    """What a run reads from outside: the git runner."""

    run: Run = system_run


@dataclass
class Process(cli_run.Process):
    """The shared process of a tool run, and the git runner."""

    seams: Seams = field(default_factory=Seams)


def _cap(value: object, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, str)) or not str(value).isdigit() or int(value) < 1:
        raise FleetError("config_invalid", f"{label} must be a whole number of at least 1, not {value!r}",
                         subject=label)
    return int(value)


def caps(arguments: dict, process: Process) -> tuple[int, int]:
    """Return the branch cap and the worktree cap: a switch, else the fleet's policy in `--fleet` mode, else 20."""
    configured: dict = {}
    if arguments.get("fleet"):
        path = budget_policy.policy_path(fleet_config.config_folder(process.environ), str(arguments["fleet"]))
        try:
            body = yaml_subset.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            body = {}
        except (OSError, UnicodeDecodeError, yaml_subset.YamlError) as error:
            raise FleetError("config_invalid", f"the policy {path} cannot be read: {error}",
                             subject=str(path)) from error
        quartermaster = body.get("quartermaster") if isinstance(body, dict) else None
        found = quartermaster.get("hygiene") if isinstance(quartermaster, dict) else None
        configured = found if isinstance(found, dict) else {}
    wanted = []
    for key in ("branch_cap", "worktree_cap"):
        value = arguments.get(key, configured.get(key, DEFAULT_CAP))
        wanted.append(_cap(value, key if key in arguments else f"quartermaster.hygiene.{key}"))
    return wanted[0], wanted[1]


def _areas(arguments: dict, process: Process) -> tuple[list[Path], Mapping[str, str]]:
    """Return the folders to count in and the environment to read their configurations with.

    With `--fleet` the folders are the distinct `work_area` of the fleet's captains, and the work root variable, which
    names one root for the host, does not override them; otherwise the working folder is the one folder.
    """
    if arguments.get("fleet"):
        try:
            areas = real_ports.work_areas(real_ports.policy_document(process.environ, str(arguments["fleet"])))
        except FleetError:
            areas = {}
        if areas:
            return ([Path(area) for area in dict.fromkeys(areas.values())],
                    {key: value for key, value in process.environ.items() if key != fleet_config.WORK_ROOT_VARIABLE})
    return [process.cwd], process.environ


def _count(operation: tolerant_cli.Parsed, process: Process) -> dict:
    arguments = operation.arguments
    branch_cap, worktree_cap = caps(arguments, process)
    rows = []
    areas, environ = _areas(arguments, process)
    for area in areas:
        config = fleet_config.load(arguments.get("config"), environ, area, arguments.get("fleet"))
        for repository in hygiene_repos.repositories(config):
            branches, worktrees = hygiene_repos.count(process.seams.run, process.environ, repository)
            rows.append({"work_area": str(config.work_root), "repository": repository.name, "branches": branches,
                         "worktrees": worktrees, "branch_cap": branch_cap, "worktree_cap": worktree_cap,
                         "over_cap": branches > branch_cap or worktrees > worktree_cap})
    over = [row["repository"] for row in rows if row["over_cap"]]
    document: dict = {"generated_at": time_forms.format_instant(process.clock()), "repositories": rows,
                      "summary": {"text": f"{len(over)} of {len(rows)} repositories over cap",
                                  "counts": {"repositories": len(rows), "over_cap": len(over)}}}
    if arguments.get("result"):
        envelope.save(Path(str(arguments["result"])), SCHEMA,
                      {"generated_at": document["generated_at"], "repositories": rows})
    return {**document, "exit": "general_error"} if over else document


def handle(operation: tolerant_cli.Parsed, process: Process, shared: list[dict]) -> cli_run.Handled:
    """Count the repositories; return the document, with the notes of the call and of the operation."""
    notes = [*shared, *operation.notes]
    document = _count(operation, process)
    return {**document, **({"notes": notes} if notes else {})}, []


def main(argv: list[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None,
         process: Process | None = None) -> int:
    """Run the command line; the status is that of the error record, 1 for an over-cap repository, or 0."""
    return cli_run.main(CLI, handle, argv, stdout, stderr, process or Process())
