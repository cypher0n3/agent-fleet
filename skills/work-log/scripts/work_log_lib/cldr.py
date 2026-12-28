"""The time zone code table, made from a CLDR release's own files (R-WORKLOG-007)."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

from agent_fleet_lib import fileio
from agent_fleet_lib.errors import FleetError

from .zones import CODE

_DOCTYPE = re.compile(r'<!DOCTYPE\s+\S+\s+SYSTEM\s+"([^"]+)"')
_FIXED = re.compile(r'<!ATTLIST\s+version\s+cldrVersion\s+CDATA\s+#FIXED\s+"([^"]+)"')


class _Reader(HTMLParser):
    """Collects the types and the version; the file uses only plain elements, which this parser reads as they are."""

    def __init__(self) -> None:
        super().__init__()
        self.types: list[dict[str, str | None]] = []
        self.version: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Keep a zone type or the version."""
        if tag == "type":
            self.types.append(dict(attrs))
        elif tag == "cldrversion":
            self.version = dict(attrs).get("version")


def read_table(path: Path) -> dict[str, object]:
    """Return the table that timezone.xml gives: each IANA name's code, and the one name that stands for each code."""
    text = fileio.read_text(path)
    reader = _Reader()
    reader.feed(text)
    codes: dict[str, str] = {}
    canonical: dict[str, str] = {}
    for item in reader.types:
        code = item.get("name") or ""
        for name in dict.fromkeys([*(item.get("iana") or "").split(), *(item.get("alias") or "").split()]):
            if not CODE.fullmatch(code):
                raise FleetError("zone_code_invalid", f"{path.name} gives {name} the unusable code {code!r}.", name)
            if codes.setdefault(name, code) != code:
                raise FleetError("zone_code_invalid", f"{path.name} gives {name} two codes.", name)
            canonical.setdefault(code, name)  # the iana attribute, else the first alias
    if not codes:
        raise FleetError("zone_table_unreadable", f"{path} holds no time zone names.", str(path))
    return {"cldr_version": reader.version or _fixed_version(path, text), "zones": codes, "canonical": canonical}


def _fixed_version(path: Path, text: str) -> str:
    """Return the version that the release's DTD fixes, found where the file's DOCTYPE points."""
    doctype = _DOCTYPE.search(text)
    dtd = path.parent / doctype[1] if doctype else None
    fixed = _FIXED.search(fileio.read_text(dtd)) if dtd and dtd.is_file() else None
    if fixed is None:
        raise FleetError("zone_table_unreadable", f"{path} names no CLDR version, and its DTD is not beside it.",
                         str(path))
    return fixed[1]
