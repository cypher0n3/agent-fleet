"""Shared set-up for the work log tests: a root in a temporary folder and a clock the test moves."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from work_log_lib.store import Store

NEW_YORK = {"TZ": "America/New_York"}


class StoreCase(unittest.TestCase):
    """A test with a store on an empty root, at 9:30 on 2026-05-04 in New York."""

    def setUp(self) -> None:
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        self.root = self.folder / "log"
        self.now = datetime.fromisoformat("2026-05-04T09:30:00-04:00")
        self.store = self.open()

    def open(self, env: dict[str, str] | None = None) -> Store:
        """Return a store on the test's root that has the test's time."""
        return Store(self.root, NEW_YORK if env is None else env, self.now, localtime=self.folder / "none")

    def wait(self, **units: int) -> None:
        """Move the clock, for a store with the same environment."""
        self.now += timedelta(**units)
        self.store = self.open(dict(self.store.env))

    def add(self, title: str = "Built it", **values: object) -> tuple[Path, int, bool]:
        """Add an entry and return its file's path, number, and whether it is new."""
        file, number, new = self.store.add({"type": "done", "title": title, **values})
        return file.path, number, new
