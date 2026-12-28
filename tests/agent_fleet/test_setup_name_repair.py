"""Tests of the `@` repair of agent and fleet names.

Cites R-SETUP-001, R-OUT-011.
"""

import unittest

from agent_fleet_lib import yaml_subset

from .setup_support import SetupCase
from .support import load

repair = load("setup_name_repair")


class NameRepairTests(SetupCase):
    """The repair replaces `@` with `_`, updates references, and refuses a collision."""

    def path(self):
        """Return the tracked configuration."""
        return self.dir / "agents" / "fleet-config.yaml"

    def body(self):
        """Return the configuration as it is on disk."""
        return yaml_subset.loads(self.path().read_text())

    def test_an_agent_name_and_the_captain_references_to_it_are_repaired_with_a_note_each(self):
        self.write_config(self.config_text.replace("Captain", "Cap@one").replace(
            "worker1:\n", "worker1:\n    captain: Cap@one\n"))
        found = self.items()
        self.assertIn("Cap_one", self.body()["agents"])
        self.assertEqual(self.body()["agents"]["worker1"]["captain"], "Cap_one")
        self.assertEqual(list(self.body()["agents"])[0], "Cap_one")
        self.assertIn({"code": "repaired", "file": str(self.path()), "from": "Cap@one", "to": "Cap_one"},
                      self.ctx.notes)
        self.assertEqual(found["file"]["status"], "present")

    def test_a_fleet_name_is_repaired_too(self):
        self.write_config(self.config_text.replace("fleet: demo", "fleet: de@mo"))
        self.items()
        self.assertEqual(self.body()["fleet"], "de_mo")

    def test_a_fleets_file_repairs_its_fleet_keys_and_their_agents(self):
        self.path().unlink()
        (self.dir / "agents" / "fleets.yaml").write_text(
            "schema: 1\nkind: agent-fleet-config\nfleets:\n  a@b:\n    fleet: a@b\n    agents:\n      X@y:\n"
            "        purpose: p\n        tui: claude\n        role: captain\n  c:\n    agents: {}\n")
        self.items(fleet="a_b")
        document = yaml_subset.loads((self.dir / "agents" / "fleets.yaml").read_text())
        self.assertEqual(list(document["fleets"]), ["a_b", "c"])
        self.assertEqual(document["fleets"]["a_b"]["fleet"], "a_b")
        self.assertEqual(list(document["fleets"]["a_b"]["agents"]), ["X_y"])

    def test_a_collision_refuses_the_whole_write(self):
        text = self.config_text.replace("Captain", "Cap@one").replace(
            "agent_types:", "  Cap_one:\n    purpose: p\n    tui: claude\nagent_types:")
        self.write_config(text)
        found = self.items()
        self.assertEqual(found["name-repair"]["status"], "wrong")
        self.assertIn("Cap@one", self.path().read_text())
        self.write_config(self.config_text.replace("Captain", "a@b").replace("worker1", "a_b"))
        self.assertEqual(self.items()["name-repair"]["status"], "wrong")

    def test_two_names_that_repair_to_one_collide_with_each_other(self):
        self.write_config(self.config_text.replace("Captain", "A@b").replace("worker1", "a@B"))
        self.assertEqual(self.items()["name-repair"]["status"], "wrong")

    def test_a_dry_run_writes_nothing_and_notes_what_would_change(self):
        self.write_config(self.config_text.replace("Captain", "Cap@one"))
        before = self.path().read_text()
        self.items(dry_run=True)
        self.assertEqual(self.path().read_text(), before)
        self.assertIn({"code": "would_create", "file": str(self.path()), "from": "Cap@one", "to": "Cap_one"},
                      self.ctx.notes)

    def test_a_clean_or_absent_or_unreadable_file_is_left_alone(self):
        self.assertEqual(repair.repair(None, False, []), [])
        notes = []
        self.assertEqual(repair.repair(self.path(), False, notes), [])
        self.assertEqual(notes, [])
        self.path().write_text("not a config\n")
        self.assertEqual(repair.repair(self.path(), False, notes), [])


if __name__ == "__main__":
    unittest.main()
