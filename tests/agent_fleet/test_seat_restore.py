"""Seat name restore: the anchors, the matching steps, and what is reported.

Cites R-FLEET-213 and docs/specs/agent-fleet.md#seat-name-restore.
"""

import unittest

from .support import load

seat_restore = load("seat_restore")
INSTANCE = "10:500"


def row(name=None, pane="p1", terminal="t1", tui="claude", cwd="/w/a", session=None):
    """Return an `agent list` row."""
    found = {"pane_id": pane, "terminal_id": terminal, "agent": tui, "cwd": cwd}
    if name:
        found["name"] = name
    if session:
        found["agent_session"] = {"value": session}
    return found


def anchor(instance=INSTANCE, pane="p1", terminal="t1", tui="claude", cwd="/w/a", **more):
    """Return a stored anchor."""
    return {"server_instance": instance, "pane_id": pane, "terminal_id": terminal, "tui": tui, "cwd": cwd, **more}


class FakeHerdr:
    """Renames by the table a test sets, and answers the shell question from another."""

    def __init__(self, error=None, shell=None):
        self.error, self.shell, self.renamed = error, shell or {}, []

    def rename(self, pane, name):
        """Record the rename, or fail."""
        self.renamed.append((pane, name))
        return self.error

    def at_shell(self, pane):
        """Return what the test says of the pane."""
        return self.shell.get(pane)


class RestoreTests(unittest.TestCase):
    """One pass of the restore."""

    def run_pass(self, names, anchors, rows, instance=INSTANCE, herdr=None):
        """Run a pass and return what it found and the herdr it used."""
        herdr = herdr or FakeHerdr()
        found = seat_restore.restore(names, anchors, rows, instance, seat_restore.Herdr(herdr.rename, herdr.at_shell))
        return found, herdr

    def test_a_named_seat_is_anchored_with_its_session_and_a_second_pass_refreshes_it(self):
        anchors = {}
        self.run_pass(["Worker"], anchors, [row("worker", session="s9")])
        self.assertEqual(anchors["Worker"], anchor(session="s9"))
        self.run_pass(["Worker"], anchors, [row("worker", pane="p2")])
        self.assertEqual(anchors["Worker"]["pane_id"], "p2")

    def test_two_seats_with_one_name_leave_the_anchor_alone(self):
        anchors = {"w": anchor()}
        found, herdr = self.run_pass(["w"], anchors, [row("w"), row("w", pane="p2")])
        self.assertEqual((anchors["w"], found.warnings, herdr.renamed), (anchor(), [], []))

    def test_an_unknown_server_instance_is_stored_as_unknown(self):
        anchors = {}
        self.run_pass(["w"], anchors, [row("w")], instance=None)
        self.assertEqual(anchors["w"]["server_instance"], "unknown")

    def test_a_lost_name_is_given_to_the_one_unnamed_seat_the_whole_anchor_matches(self):
        anchors = {"w": anchor()}
        found, herdr = self.run_pass(["w"], anchors, [row(), row(pane="p2", terminal="t2")])
        self.assertEqual(herdr.renamed, [("p1", "w")])
        self.assertEqual(found.notices, [{"code": "seat_name_restored", "subject": "w",
                                          "message": "pane=p1 step=anchor"}])
        self.assertEqual(anchors["w"], anchor())

    def test_the_same_instance_never_falls_back_to_kind_and_folder(self):
        anchors = {"w": anchor()}
        found, herdr = self.run_pass(["w"], anchors, [row(terminal="other")])
        self.assertEqual(herdr.renamed, [])
        self.assertEqual(found.warnings[0]["message"], "no unnamed seat matches")

    def test_after_a_herdr_restart_the_one_seat_of_the_kind_and_folder_is_the_seat(self):
        anchors = {"w": anchor("old:1")}
        found, _ = self.run_pass(["w"], anchors, [row(pane="p9", terminal="t9"), row(cwd="/elsewhere", pane="p8")])
        self.assertEqual(found.notices[0]["message"], "pane=p9 step=kind_cwd")
        self.assertEqual(anchors["w"]["server_instance"], INSTANCE)

    def test_an_unknown_current_instance_is_never_the_same_instance(self):
        anchors = {"w": anchor("unknown")}
        found, _ = self.run_pass(["w"], anchors, [row(pane="p9")], instance=None)
        self.assertEqual(found.notices[0]["message"], "pane=p9 step=kind_cwd")

    def test_the_old_pane_id_breaks_a_tie_between_two_seats_of_the_kind_and_folder(self):
        anchors = {"w": anchor("old:1")}
        found, herdr = self.run_pass(["w"], anchors, [row(pane="p1", terminal="t8"), row(pane="p2", terminal="t9")])
        self.assertEqual((herdr.renamed, found.notices[0]["message"]), ([("p1", "w")], "pane=p1 step=kind_cwd_pane"))

    def test_a_tie_the_pane_id_does_not_break_is_reported_and_nothing_is_renamed(self):
        anchors = {"w": anchor("old:1", pane="p7")}
        found, herdr = self.run_pass(["w"], anchors, [row(pane="p1"), row(pane="p2")])
        self.assertEqual(herdr.renamed, [])
        self.assertEqual(found.warnings, [{"code": "seat_name_unrestored", "subject": "w",
                                           "message": "more than one unnamed seat matches"}])

    def test_a_pane_two_names_claim_is_given_to_neither(self):
        anchors = {"a": anchor("old:1"), "b": anchor("old:1")}
        found, herdr = self.run_pass(["a", "b"], anchors, [row()])
        self.assertEqual(herdr.renamed, [])
        self.assertEqual([item["message"] for item in found.warnings], ["pane p1 is claimed by more than one name"] * 2)

    def test_a_named_seat_is_never_taken(self):
        anchors = {"w": anchor()}
        found, herdr = self.run_pass(["w"], anchors, [row("someone")])
        self.assertEqual((herdr.renamed, len(found.warnings)), ([], 1))

    def test_a_failed_rename_is_reported_once_per_episode_and_the_episode_ends_when_the_name_is_listed(self):
        anchors = {"w": anchor()}
        herdr = FakeHerdr(error="unrecognized subcommand")
        first, _ = self.run_pass(["w"], anchors, [row()], herdr=herdr)
        self.assertEqual(first.warnings[0]["message"], "rename failed: unrecognized subcommand")
        self.assertEqual(first.notes, [("w", "seat_name_unrestored: w: rename failed: unrecognized subcommand")])
        again, _ = self.run_pass(["w"], anchors, [row()], herdr=herdr)
        self.assertEqual((again.warnings, again.notes), ([], []))
        self.run_pass(["w"], anchors, [row("w")])
        self.assertNotIn("unrestored", anchors["w"])
        later, _ = self.run_pass(["w"], anchors, [], herdr=herdr)
        self.assertEqual(len(later.warnings), 1)

    def test_an_exited_seat_leaves_no_anchor_but_only_on_the_same_server_at_its_shell(self):
        for instance, shell, kept in ((INSTANCE, True, False), (INSTANCE, False, True), (INSTANCE, None, True),
                                      ("other:2", True, True)):
            with self.subTest(instance=instance, shell=shell):
                anchors = {"w": anchor(instance)}
                self.run_pass(["w"], anchors, [], herdr=FakeHerdr(shell={"p1": shell}))
                self.assertEqual("w" in anchors, kept)

    def test_a_name_with_no_anchor_and_no_seat_is_left_alone(self):
        found, herdr = self.run_pass(["w"], {}, [row()])
        self.assertEqual((found.warnings, found.notices, herdr.renamed), ([], [], []))

    def test_an_anchor_with_no_pane_is_not_asked_whether_it_exited(self):
        anchors = {"w": {"server_instance": INSTANCE}}
        found, _ = self.run_pass(["w"], anchors, [])
        self.assertEqual(len(found.warnings), 1)

    def test_a_renamed_seat_is_named_for_the_rest_of_the_pass(self):
        anchors = {"a": anchor(), "b": anchor(pane="p2", terminal="t2")}
        rows = [row(), row(pane="p2", terminal="t2")]
        found, herdr = self.run_pass(["a", "b", "a"], anchors, rows)
        self.assertEqual(herdr.renamed, [("p1", "a"), ("p2", "b")])
        self.assertEqual([item["subject"] for item in found.notices], ["a", "b"])

    def test_extend_adds_what_another_pass_found(self):
        one = seat_restore.Restoration(notices=[{"a": 1}])
        two = seat_restore.Restoration(warnings=[{"b": 2}], notes=[("n", "t")])
        one.extend(two)
        self.assertEqual((one.notices, one.warnings, one.notes), ([{"a": 1}], [{"b": 2}], [("n", "t")]))
