"""Tests that each herdr module and test file names the requirements it serves.

Cites R-IMPL-005 (a requirement id appears in the module that satisfies it and the test that proves it) and
R-PKG-007 (the tool's package is one folder of modules with one entry script).
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ID = re.compile(r"\b(?:R-[A-Z]+-\d{3}|OQ-\d{2}|BR-\d{2})\b")


class TraceTests(unittest.TestCase):
    """Every module and test file cites at least one id."""

    def test_every_module_cites_a_requirement(self):
        modules = sorted((ROOT / "skills" / "herdr" / "scripts" / "herdr_lib").glob("*.py"))
        self.assertGreater(len(modules), 20)
        for path in modules:
            self.assertRegex(path.read_text(encoding="utf-8"), ID, path.name)

    def test_every_test_file_cites_a_requirement(self):
        for path in sorted(Path(__file__).parent.glob("test_*.py")):
            self.assertRegex(path.read_text(encoding="utf-8"), ID, path.name)


if __name__ == "__main__":
    unittest.main()
