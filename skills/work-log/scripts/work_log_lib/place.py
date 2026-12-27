"""Where the work log root is, and who runs the command (R-WORKLOG-006)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from agent_fleet_lib import caller, fleet_config, identity
from agent_fleet_lib.errors import FleetError

_FOLDER = Path("_data") / "worklog"


def named_root(flag: str | None, env: Mapping[str, str], cwd: Path) -> Path | None:
    """Return the root that --root or WORK_LOG_ROOT names."""
    named = flag or env.get("WORK_LOG_ROOT")
    return cwd / Path(named).expanduser() if named else None


def configured_root(flag: str | None, strict: bool, env: Mapping[str, str], cwd: Path) -> Path:
    """Return the configured root, else the fleet's own, else the user's; strict mode refuses the last one."""
    try:
        config = fleet_config.load(flag, env, cwd)
    except FleetError as error:
        if error.code != "work_root_not_found":
            raise
        if strict:
            raise FleetError("no_work_root", "This folder is in no fleet work root; run the command inside one, or "
                             "name the work log with --root.", str(cwd)) from error
        data = env.get("XDG_DATA_HOME") or Path(env.get("HOME") or Path.home()) / ".local" / "share"
        return Path(data) / "work-log"
    return config.work_log_root(env) or config.work_root / config.root / _FOLDER


def author(flag: str | None, env: Mapping[str, str], cwd: Path) -> str | None:
    """Return the address of the agent whose home holds the folder, or None when there is none."""
    try:
        config = fleet_config.load(flag, env, cwd)
        name = caller.agent_name(config, cwd).lower()
    except FleetError as error:
        if error.code not in ("work_root_not_found", "caller_unknown"):
            raise
        return None
    return identity.format_address(name, config.fleet) if config.fleet else None
