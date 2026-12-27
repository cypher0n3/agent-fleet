"""What the tools take from the host they run on, in one place so that a test can stand in for it."""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TextIO

from .zones import LOCALTIME


def utc_now() -> datetime:
    """Return the current instant."""
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class Host:
    """What the tool takes from its host."""

    stdin: TextIO = field(default_factory=lambda: sys.stdin)
    stdout: TextIO = field(default_factory=lambda: sys.stdout)
    stderr: TextIO = field(default_factory=lambda: sys.stderr)
    environ: Mapping[str, str] = field(default_factory=lambda: os.environ)
    cwd: Path = field(default_factory=Path.cwd)
    home: Path = field(default_factory=Path.home)
    clock: Callable[[], datetime] = utc_now
    localtime: Path = LOCALTIME
