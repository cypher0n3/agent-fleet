"""Where the work log root is (R-WORKLOG-006)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fleet_config import FleetConfig

_FOLDER = Path("_data") / "worklog"


def named_root(flag: str | None, env: Mapping[str, str], cwd: Path) -> Path | None:
    """Return the root that --root or WORK_LOG_ROOT names."""
    named = flag or env.get("WORK_LOG_ROOT")
    return cwd / Path(named).expanduser() if named else None


def configured_root(config: FleetConfig, strict: bool, env: Mapping[str, str], home: Path) -> Path:
    """Return the configured root, else the fleet's own, else the user's; strict mode refuses the last one."""
    named = (config.body.get("work_log") or {}).get("root")
    if named is not None:
        return _expanded(str(named), config, home)
    if config.work_root is not None:
        return config.work_root / str(config.body.get("root", "agents")) / _FOLDER
    if strict:
        raise FleetError("no_work_root", "This folder is in no fleet work root; run the command inside one, or name "
                         "the work log with --root.")
    data = env.get("XDG_DATA_HOME")
    return (Path(data) if data else home / ".local" / "share") / "work-log"


def _expanded(text: str, config: FleetConfig, home: Path) -> Path:
    if text.startswith("~/"):
        return home / text.removeprefix("~/")
    if not Path(text).is_absolute():
        raise FleetError("invalid_work_root", f"work_log.root in {config.path} is {text!r}; give an absolute path or "
                         "one that starts with ~/.", str(config.path))
    return Path(text)
