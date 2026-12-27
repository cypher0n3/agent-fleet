"""Where the shared data files are, and one reader for them.

Satisfies R-OUT-015, R-FMT-026 (data files that both code and documents read).
"""

from __future__ import annotations

from pathlib import Path

from . import yaml_subset

ASSETS_DIR = Path(__file__).resolve().parents[2] / "assets"


def load_asset(name: str) -> dict:
    """Return the mapping in the shared data file `name`."""
    return yaml_subset.loads((ASSETS_DIR / name).read_text(encoding="utf-8"))
