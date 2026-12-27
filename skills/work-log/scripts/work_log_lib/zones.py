"""Time zones and the folder codes that stand for them (R-WORKLOG-007)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from agent_fleet_lib import fileio, yaml_subset
from agent_fleet_lib.errors import FleetError

TABLE = Path(__file__).resolve().parents[2] / "assets" / "timezone-codes.yaml"
LOCALTIME = Path("/etc/localtime")
CODE = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True)
class ZoneTable:
    """The code of each IANA name, and the one name that stands for each code."""

    codes: Mapping[str, str]
    canonical: Mapping[str, str]

    @classmethod
    def load(cls, path: Path = TABLE) -> ZoneTable:
        """Read the shipped table, refusing a code that could not be part of a folder name."""
        table = yaml_subset.loads(fileio.read_text(path))
        codes = table["zones"]
        for name, code in codes.items():
            if not CODE.fullmatch(str(code)):
                raise FleetError("zone_code_invalid", f"{path.name} gives {name} the unusable code {code!r}.", name)
        return cls(codes, table["canonical"])

    def code(self, name: str) -> str:
        """Return a zone's folder code."""
        if name not in self.codes:
            raise FleetError("timezone_unknown", f"The zone table has no code for {name}; refresh the table.", name)
        return self.codes[name]

    def main_name(self, code: str) -> str | None:
        """Return the zone that a folder code stands for."""
        return self.canonical.get(code)

    def spelled(self, name: str) -> str:
        """Return the table's own spelling of a name given in another case."""
        return next((item for item in self.codes if item.casefold() == name.casefold()), name)


def load_zone(name: str) -> ZoneInfo:
    """Return the rules of an IANA zone."""
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError) as error:
        raise FleetError("timezone_unknown", f"{name!r} is not a time zone this host knows.", name) from error


def host_zone(env: Mapping[str, str], localtime: Path = LOCALTIME) -> str | None:
    """Return the host's IANA zone name, from TZ or from what /etc/localtime points to."""
    for name in (env.get("TZ", "").removeprefix(":"), str(localtime.resolve()).rpartition("/zoneinfo/")[2]):
        try:
            return ZoneInfo(name).key
        except (ZoneInfoNotFoundError, ValueError, OSError):
            continue
    return None
