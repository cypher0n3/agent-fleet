"""What every area of the setup check shares: the configuration, the environment, the host seams, and the notes."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from agent_fleet_lib import caller, fleet_config
from agent_fleet_lib.fleet_config import FleetConfig

from .setup_probe import Host


@dataclass
class Context:
    """The state of one check run; `config` is replaced when a repair rewrites the configuration."""

    config: FleetConfig
    environ: Mapping[str, str]
    host: Host
    dry_run: bool
    notes: list[dict] = field(default_factory=list)
    skills_root: Path = caller.SKILLS_ROOT

    @property
    def folder(self) -> Path:
        """The per-user configuration folder."""
        return fleet_config.config_folder(self.environ)

    @property
    def fleet(self) -> str | None:
        """The fleet name, or None when none was given."""
        return self.config.fleet

    def reload(self, flag: str | None) -> None:
        """Read the configuration again after a repair, keeping the fleet name."""
        self.config = fleet_config.load(flag, self.environ, self.config.work_root, self.config.fleet)
