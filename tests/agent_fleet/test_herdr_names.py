"""Tests of the herdr pane-name lookup through the herdr skill's runner.

Cites R-MAIL-002, R-ROLE-019.
"""

import sys
import types
import unittest
from unittest import mock

from agent_fleet_lib.errors import FleetError

from .support import load

herdr_names = load("herdr_names")


def fake_runner(agent=None, error=None):
    """Return a stand-in for `herdr_lib.runner`; the real herdr is not run in a test, since it needs a live server."""
    module = types.ModuleType("herdr_lib.runner")
    module.HerdrRunner = lambda: object()

    def get_agent(_runner, pane):
        if error:
            raise error
        return {**(agent or {}), "pane": pane}

    module.get_agent = get_agent
    return module


class PaneNameTests(unittest.TestCase):
    """The name comes from herdr, or is None."""

    def lookup(self, runner, skill=None):
        """Run the lookup with the herdr skill and its runner replaced."""
        modules = {"herdr_lib.runner": runner} if runner else {"herdr_lib.runner": None}
        with mock.patch.object(herdr_names, "require_skill", skill or (lambda name: None)), \
                mock.patch.dict(sys.modules, modules):
            return herdr_names.pane_name("w1:p2")

    def test_the_name_of_the_agent_in_the_pane(self):
        self.assertEqual(self.lookup(fake_runner({"name": "worker1"})), "worker1")

    def test_no_name_a_herdr_failure_and_a_missing_skill_are_none(self):
        self.assertIsNone(self.lookup(fake_runner({"name": ""})))
        self.assertIsNone(self.lookup(fake_runner(error=FleetError("internal_error", "herdr failed"))))
        self.assertIsNone(self.lookup(None))

        def missing(name):
            raise FleetError("skill_missing", f"{name} is not installed")

        self.assertIsNone(self.lookup(fake_runner({"name": "x"}), missing))

    def test_a_real_lookup_without_the_skill_is_none(self):
        with mock.patch.dict(sys.modules, {"herdr_lib.runner": None}):
            self.assertIsNone(herdr_names.pane_name("w1:p2"))


if __name__ == "__main__":
    unittest.main()
