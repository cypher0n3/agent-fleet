"""Tests of a message over the channel limit going to the recipient's inbox.

Cites R-SEND-015 (over 2000 characters on its delivery path, the content is written as an inbox message and
`REPORT: <path>` is sent; the recipient keeps its `name@fleet` identity; an unresolved recipient, a missing sender or
skill stops the send before anything is written; a dry run reports the would-be path), R-MAIL-007, R-PKG-007.
"""

import unittest
from unittest import mock

from agent_fleet_lib.errors import FleetError
from herdr_lib import long_message
from herdr_lib.targets import Found

from .support import HerdrCase, write_fleet


class FakeMail:
    """The mail module's send path, as the herdr skill calls it.

    Fake because the agent-fleet skill (unit 4) is not built yet; the API is listed in `long_message`.
    """

    def __init__(self):
        self.calls = []

    def deliver(self, config, recipient, sender, text, subject=None, dry_run=False):
        """Record the call and return a path."""
        self.calls.append((config, recipient, sender, text, subject, dry_run))
        return f"/inbox/{recipient}/message.md"


class LimitTests(unittest.TestCase):
    """is_long."""

    def test_the_limit_is_2000_characters(self):
        self.assertFalse(long_message.is_long("x" * 2000))
        self.assertTrue(long_message.is_long("x" * 2001))


class RecipientTests(HerdrCase):
    """recipient_of."""

    def code(self, requested, found, fleet):
        """Return the code recipient_of raises, or the recipient."""
        try:
            return long_message.recipient_of(self.ctx, requested, found, fleet)
        except FleetError as error:
            return error.code

    def test_without_a_fleet_configuration_the_message_cannot_be_placed(self):
        self.assertEqual(self.code("worker", Found("w1:p2", "worker", "claude"), "demo"), "invalid_input")

    def test_a_configured_agent_in_the_fleet_is_the_recipient_with_its_map_spelling(self):
        write_fleet(self)
        self.assertEqual(self.code("worker", Found("w1:p2", "worker", "claude"), "demo"), "Worker@demo")
        self.assertEqual(self.code("worker@other", Found("w1:p2", "worker", "claude"), None), "Worker@other")

    def test_an_unconfigured_agent_or_an_unknown_fleet_is_refused_before_anything_is_written(self):
        write_fleet(self)
        self.assertEqual(self.code("nobody", Found("w1:p3", "nobody", "claude"), "demo"), "invalid_input")
        self.assertEqual(self.code("worker", Found("w1:p2", "worker", "claude"), None), "invalid_input")

    def test_a_pane_with_no_name_is_named_by_its_pane_id(self):
        write_fleet(self)
        self.assertEqual(self.code("w1:p2", Found("w1:p2", "", "claude"), "demo"), "invalid_input")


class StoreTests(HerdrCase):
    """store."""

    def run_store(self, sender="captain@demo", dry_run=False, mail=None):
        """Call store with the skill and the mail module faked."""
        mail = mail or FakeMail()
        with mock.patch.object(long_message, "require_skill"), \
                mock.patch.object(long_message.importlib, "import_module", return_value=mail):
            return long_message.store(self.ctx, "Worker@demo", sender, "body\nline", dry_run), mail

    def test_the_pointer_names_the_path_the_mail_module_returned(self):
        write_fleet(self)
        pointer, mail = self.run_store()
        self.assertEqual(pointer, "REPORT: /inbox/Worker@demo/message.md")
        self.assertEqual(mail.calls[0][1:], ("Worker@demo", "captain@demo", "body\nline", None, False))

    def test_a_dry_run_is_passed_on_so_nothing_is_created(self):
        write_fleet(self)
        _, mail = self.run_store(dry_run=True)
        self.assertTrue(mail.calls[0][5])

    def test_no_sender_is_refused_before_anything_is_written(self):
        with self.assertRaises(FleetError) as caught:
            self.run_store(sender=None)
        self.assertEqual(caught.exception.code, "missing_header_part")

    def test_a_missing_agent_fleet_skill_is_the_error_skill_missing(self):
        tool = self.root / "skills" / "herdr" / "scripts" / "herdr_send.py"
        with mock.patch.object(long_message, "TOOL", tool), self.assertRaises(FleetError) as caught:
            long_message.store(self.ctx, "Worker@demo", "captain@demo", "x", False)
        self.assertEqual((caught.exception.code, caught.exception.exit_code), ("skill_missing", 13))

    def test_a_skill_with_no_mail_module_is_the_error_skill_missing(self):
        with mock.patch.object(long_message, "require_skill"), \
                mock.patch.object(long_message.importlib, "import_module", side_effect=ImportError("no mail")):
            with self.assertRaises(FleetError) as caught:
                long_message.store(self.ctx, "Worker@demo", "captain@demo", "x", False)
        self.assertEqual(caught.exception.code, "skill_missing")


if __name__ == "__main__":
    unittest.main()
