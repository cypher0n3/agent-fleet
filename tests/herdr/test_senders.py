"""Tests of who a message is from: the flags, the reserved names, the fleet name, and the role.

Cites R-FMT-018 and R-FMT-019 (a stored sender is `name@fleet`; a bare name gets the fleet), R-FMT-020 and R-FMT-032
(`fleet-monitor` only from an external caller; `operator` and any name beginning with it never), R-FLEET-218 (the
fleet is the configuration's, else the workspace's lowercase name), R-FLEET-017 (the role comes from the agents map),
R-SEND-016 (the caller check prevents mistakes and is not a security boundary), OQ-05 (a name takes the spelling of
its map key, with a note).
"""

import unittest

from agent_fleet_lib.errors import FleetError
from herdr_lib import senders

from .support import HerdrCase, write_fleet


class FlagTests(HerdrCase):
    """check_flags."""

    def code(self, given, external):
        """Return the code a flag check raises, or None."""
        try:
            senders.check_flags(self.ctx, given, external)
        except FleetError as error:
            return error.code
        return None

    def test_ordinary_names_pass(self):
        self.assertIsNone(self.code(None, False))
        self.assertIsNone(self.code("worker@demo", False))

    def test_external_needs_from_and_a_caller_outside_every_pane(self):
        self.environ.pop("HERDR_ENV")
        self.environ.pop("HERDR_PANE_ID")
        self.assertEqual(self.code(None, True), "external_caller_misuse")
        self.assertIsNone(self.code("fleet-monitor", True))
        self.environ["HERDR_ENV"] = "1"
        self.assertEqual(self.code("fleet-monitor", True), "external_caller_misuse")
        self.environ.pop("HERDR_ENV")
        self.environ["HERDR_PANE_ID"] = "w1:p1"
        self.assertEqual(self.code("fleet-monitor", True), "external_caller_misuse")

    def test_the_operator_names_are_refused_for_everyone_and_fleet_monitor_for_non_external(self):
        for name in ("operator", "Operator@demo", "operator-two", "OPERATORS"):
            self.assertEqual(self.code(name, False), "reserved_sender", name)
        self.environ.pop("HERDR_ENV")
        self.environ.pop("HERDR_PANE_ID")
        self.assertEqual(self.code("operator", True), "reserved_sender")
        self.assertEqual(self.code("fleet-monitor", False), "reserved_sender")
        self.assertEqual(self.code("Fleet_Monitor@demo", False), "reserved_sender")


class ResolveTests(HerdrCase):
    """resolve and fleet_name."""

    def test_no_configuration_and_no_from_is_a_missing_header_part(self):
        with self.assertRaises(FleetError) as caught:
            senders.resolve(self.ctx, None)
        self.assertEqual(caught.exception.code, "missing_header_part")

    def test_a_full_address_without_a_configuration_is_kept(self):
        self.assertEqual(senders.resolve(self.ctx, "worker@demo"), senders.Sender("worker@demo", None))

    def test_a_bare_name_takes_the_workspace_name_in_lowercase(self):
        self.assertEqual(senders.resolve(self.ctx, "worker").address, "worker@demo")

    def test_a_bare_name_with_no_fleet_anywhere_is_refused(self):
        self.herdr.workspaces = []
        with self.assertRaises(FleetError) as caught:
            senders.resolve(self.ctx, "worker")
        self.assertEqual(caught.exception.code, "missing_header_part")
        self.environ.pop("HERDR_WORKSPACE_ID")
        self.assertIsNone(senders.fleet_name(self.make_context()))

    def test_the_workspace_may_name_itself_by_id_or_name(self):
        self.herdr.workspaces = [{"id": "w1", "name": "Other"}]
        self.assertEqual(senders.fleet_name(self.ctx), "other")
        self.herdr.workspaces = [{"id": "w9", "name": "Other"}, {"workspace_id": "w1"}]
        self.assertIsNone(senders.fleet_name(self.make_context()))

    def test_the_default_is_the_agent_whose_home_holds_the_working_folder(self):
        write_fleet(self)
        found = senders.resolve(self.ctx, None)
        self.assertEqual((found.address, found.role), ("worker@demo", "builder"))

    def test_a_mixed_case_name_is_stored_in_lowercase_with_a_note(self):
        write_fleet(self)
        found = senders.resolve(self.ctx, "Worker@demo")
        self.assertEqual((found.address, found.role), ("worker@demo", "builder"))
        self.assertEqual([item["code"] for item in self.ctx.notes], ["normalized"])
        senders.resolve(self.ctx, "worker@demo")
        self.assertEqual(len(self.ctx.notes), 1)

    def test_a_default_with_no_fleet_name_is_the_libs_caller_unknown(self):
        write_fleet(self)
        self.herdr.workspaces = []
        self.ctx = self.make_context(cwd=self.root / "agents" / "Worker")
        self.ctx.config()
        (self.root / "agents" / "fleet-config.yaml").write_text(
            "schema: 1\nkind: agent-fleet-config\nagents:\n  Worker:\n    purpose: B.\n    kind: claude\n")
        self.ctx = self.make_context(cwd=self.root / "agents" / "Worker")
        with self.assertRaises(FleetError) as caught:
            senders.resolve(self.ctx, None)
        self.assertEqual(caught.exception.code, "caller_unknown")

    def test_a_default_with_no_agent_types_folder_is_the_libs_error_not_a_bypass(self):
        write_fleet(self)
        (self.root / "agent_sources" / "builder.md").unlink()
        with self.assertRaises(FleetError) as caught:
            senders.resolve(self.ctx, None)
        self.assertEqual(caught.exception.code, "agent_type_unknown")
        for item in (self.root / "agent_sources").iterdir():
            item.unlink()
        (self.root / "agent_sources").rmdir()
        with self.assertRaises(FleetError) as caught:
            senders.resolve(self.ctx, None)
        self.assertEqual(caught.exception.code, "agent_types_unavailable")

    def test_a_bad_fleet_name_is_an_identity_error(self):
        with self.assertRaises(FleetError) as caught:
            senders.resolve(self.ctx, "worker@Bad Fleet")
        self.assertEqual(caught.exception.code, "identity_invalid")


if __name__ == "__main__":
    unittest.main()
