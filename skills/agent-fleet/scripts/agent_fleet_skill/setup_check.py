"""The fleet setup check: every area run in order, every finding collected, the document built.

Satisfies R-SETUP-001 to R-SETUP-004, R-SETUP-010 to R-SETUP-012, and R-FLEET-193 (docs/specs/fleet-setup-check.md).
An area never stops the run: a failed lookup is an item, and only a check that cannot run at all (no work root, a
configuration file that cannot be read or parsed, the old format) is an error record, raised to the caller.
Only the documented registration of detected agents and the creation of missing homes and inboxes write to disk.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from agent_fleet_lib import fleet_config, identity
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fleet_config import FleetConfig

from . import setup_data, setup_daemon, setup_herdr, setup_layout, setup_name_repair, setup_names, setup_report
from .setup_context import Context
from .setup_probe import Host
from .setup_report import item

CANNOT_RUN = frozenset({"work_root_not_found", "yaml_invalid", "config_missing", "file_unreadable", "old_format"})


def load(flag: str | None, fleet: str | None, environ: Mapping[str, str], cwd: Path, notes: list[dict],
         dry_run: bool = False) -> tuple[FleetConfig, FleetError | None, list[dict]]:
    """Read the configuration, after the repair of `@` in names; the third value is the items of a refused repair.

    A configuration that fails its rules is returned as an error beside the defaults, so the check goes on, and one
    that cannot be read at all is raised.
    """
    named = flag or environ.get(fleet_config.CONFIG_VARIABLE, "").strip()
    root = fleet_config.find_work_root(environ, cwd, Path(named) if named else None)
    try:
        path = fleet_config.select_file(flag, environ, root)
    except FleetError:
        path = None
    refused = setup_name_repair.repair(path, dry_run, notes)
    try:
        return fleet_config.load(flag, environ, cwd, fleet, notes), None, refused
    except FleetError as error:
        if error.code in CANNOT_RUN:
            raise
        name = fleet or environ.get(fleet_config.FLEET_VARIABLE, "").strip() or None
        try:
            if name:
                identity.check_name(name, "fleet")
        except FleetError:
            name = None
        return FleetConfig(root, None, name, {}), error, refused


def meta_items(ctx: Context) -> list[dict]:
    """Return the `meta` area item: the meta repository check is not part of this build."""
    if "meta" not in ctx.config.body and not (ctx.config.work_root / ".gitmodules").is_file():
        return []
    return [item("meta", "check", "info", "the meta repository check was skipped: fleet_meta.py is not part of "
                 "this build")]


def run(ctx: Context, flag: str | None, error: FleetError | None, refused: list[dict]) -> list[dict]:
    """Run every area in order and return the items."""
    found = [*refused, *setup_herdr.check(ctx)]
    if ctx.notes and not ctx.dry_run:
        ctx.reload(flag)
    found += setup_herdr.clis(ctx)
    found += setup_names.check(ctx)
    found += setup_layout.config_items(ctx, error)
    found += setup_layout.work_root_items(ctx)
    found += setup_layout.inbox_items(ctx)
    found += setup_layout.home_items(ctx)
    found += setup_data.board_items(ctx) + setup_data.log_items(ctx) + setup_data.work_log_items(ctx)
    found += setup_daemon.check(ctx)
    found += meta_items(ctx)
    found += setup_names.envoy(ctx)
    return setup_report.ordered(found)


def document(items: list[dict], ctx: Context, show_all: bool) -> dict:
    """Return the report document; `exit: general_error` is set while a problem remains (the attention convention)."""
    shown, fine = setup_report.split(items, show_all)
    result: dict = {"fleet": ctx.fleet, "work_root": str(ctx.config.work_root), "items": shown, "fine": fine}
    if ctx.notes:
        result["notes"] = ctx.notes
    problem = any(found["status"] in setup_report.PROBLEMS for found in items)
    return {**result, "exit": "general_error"} if problem else result


def check(ctx: Context, flag: str | None, error: FleetError | None, refused: list[dict],
          show_all: bool) -> tuple[dict, list[dict]]:
    """Run the check; return the document and every item, shown or not."""
    items = run(ctx, flag, error, refused)
    return document(items, ctx, show_all), items


__all__ = ["Context", "Host", "check", "load"]
