"""Tests of `fleet_meta.py pin`: the caller check, the evidence, the clean checkout, the commit, and the lock.

Cites R-META-003, R-META-004, R-META-016, R-META-017, docs/specs/meta-repos.md#pin-tool.
"""

import shutil
import stat
import subprocess
import sys
from unittest import mock

from agent_fleet_lib import locked_file

from . import git_support
from .meta_support import BLOCK, MetaCase, task
from .support import FakeHerdr, load, with_block

meta_pin = load("meta_pin")
PANE = "p1"


def rows(*names):
    """Return herdr agent rows, one per name, on the panes p1, p2, and so on."""
    return [{"name": name, "pane_id": f"p{index}", "agent": "claude", "agent_status": "idle"}
            for index, name in enumerate(names, 1)]


class PinCase(MetaCase):
    """A unit `U1` of two children, both landed with passing evidence, ready to pin."""

    def setUp(self):
        super().setUp()
        self.write_board(task("U1", ("meta", "app", "lib")))
        self.commits = self.green("app", "lib")

    def pin(self, *argv, **kwargs):
        """Run `pin --unit U1` as the operator."""
        return self.tool("pin", "--unit", "U1", *argv, **kwargs)

    def head(self):
        """Return the meta checkout's HEAD commit."""
        return git_support.git(self.meta, "rev-parse", "HEAD")

    def pointer(self, child):
        """Return the commit the meta HEAD records for `child`."""
        return git_support.git(self.meta, "rev-parse", f"HEAD:{child}")

    def as_seat(self, names, pane=PANE, flags=()):
        """Run the pin from the pane `pane` with herdr listing these seats."""
        return self.pin(*flags, env={**self.env, "HERDR_PANE_ID": pane}, herdr=FakeHerdr(rows(*names)))


class CommitTests(PinCase):
    """The pin commit changes only pointers and carries no trailer."""

    def test_a_pin_commits_each_pointer_with_the_message_of_the_spec(self):
        before = self.head()
        run = self.pin()
        self.assertEqual(run.status, 0, run.out)
        result = run.doc["result"]
        self.assertEqual((result["outcome"], result["children"], result["caller"]),
                         ("pinned", self.commits, "operator"))
        self.assertEqual((result["commit"], self.pointer("app"), self.pointer("lib")),
                         (self.head(), self.commits["app"], self.commits["lib"]))
        changed = git_support.git(self.meta, "diff", "--name-only", before, "HEAD").splitlines()
        self.assertEqual(changed, ["app", "lib"])
        message = git_support.git(self.meta, "log", "-1", "--format=%B").splitlines()
        self.assertEqual(message, ["pin: app, lib for Unit U1", "",
                                   f"app {self.commits['app'][:12]} change app",
                                   f"lib {self.commits['lib'][:12]} change lib", "unit: U1"])

    def test_a_dry_run_changes_nothing(self):
        before = self.head()
        run = self.pin("--dry-run")
        self.assertEqual((run.status, run.doc["result"]["outcome"], self.head()), (0, "would_pin", before))
        self.assertNotIn("commit", run.doc["result"])
        self.assertEqual(git_support.git(self.meta, "diff", "--cached", "--name-only", "--ignore-submodules=none"), "")

    def test_a_given_sha_is_pinned_when_it_is_on_the_target_branch_and_has_evidence(self):
        older = self.commits["app"]
        newer = self.land("app", "second.txt")
        self.assertEqual(self.pin("--child", f"app={older[:10]}").doc["result"]["children"]["app"], older)
        self.assertEqual(self.pointer("app"), older)
        self.assertNotEqual(newer, older)

    def test_a_pin_of_a_unit_that_already_matches_has_nothing_to_stage(self):
        self.assertEqual(self.pin().status, 0)
        self.refused(self.pin(), "invalid_input")

    def test_one_child_is_pinned_when_it_is_the_only_change(self):
        self.write_board(task("U1", ("app",)))
        self.board_path.write_text(self.board_path.read_text(encoding="utf-8"), encoding="utf-8")
        self.record("app", self.commits["app"])
        message = self.pin().doc["result"]
        self.assertEqual(list(message["children"]), ["app"])
        self.assertEqual(git_support.git(self.meta, "log", "-1", "--format=%s"), "pin: app for Unit U1")


class RefusalTests(PinCase):
    """Each step refuses with the error code that names it."""

    def test_a_given_pair_that_is_wrong_is_refused(self):
        self.refused(self.pin("--child", "app"), "invalid_input")
        self.refused(self.pin("--child", "nope=abc"), "config_invalid")
        self.refused(self.pin("--child", "app=-x"), "invalid_input")
        self.write_board(task("U1", ("app",)))
        self.refused(self.pin("--child", f"lib={self.commits['lib']}"), "invalid_input")

    def test_unknown_units_and_units_without_children_are_refused(self):
        self.refused(self.tool("pin", "--unit", "NOPE"), "unit_not_found")
        self.write_board(task("U1", ("meta",)))
        self.refused(self.pin(), "invalid_input")

    def test_an_uninitialized_child_is_refused_with_the_sync_recipe(self):
        shutil.rmtree(self.meta / "lib")
        (self.meta / "lib").mkdir()
        self.assertEqual(self.refused(self.pin(), "child_uninitialized")["subject"], "lib")

    def test_a_commit_that_is_not_on_the_target_branch_is_not_landed(self):
        side = self.side("app")
        self.record("app", side)
        error = self.refused(self.pin("--child", f"app={side}"), "child_not_landed")
        self.assertEqual(error["subject"], "app")
        self.assertEqual(self.pin("--child", f"app={side}").status, 10)

    def test_evidence_must_exist_and_be_for_exactly_that_commit(self):
        newer = self.land("app", "second.txt")
        self.assertEqual(self.refused(self.pin(), "evidence_mismatch")["pinned"], newer)
        self.write_board(task("U1", ("meta", "app", "lib")))
        self.refused(self.pin(), "evidence_missing")

    def test_a_missing_gate_a_wrong_gate_and_a_failed_gate_are_refused(self):
        self.write_board(task("U1", ("app",)))
        self.record("app", self.commits["app"], command="make")
        self.assertIn("not the configured", self.refused(self.pin(), "evidence_mismatch")["message"])
        self.write_board(task("U1", ("app",)))
        self.record("app", self.commits["app"], status="3")
        self.assertIn("exited with 3", self.refused(self.pin(), "evidence_mismatch")["message"])
        (self.dir / "agents" / "fleet-config.yaml").write_text(
            with_block("meta:\n  path: meta\n").replace("DEFS", str(self.defs)), encoding="utf-8")
        self.refused(self.pin(), "gate_missing")

    def test_a_passing_request_needs_no_gate(self):
        self.write_board(task("U1", ("app",)))
        self.tool("evidence", "--unit", "U1", "--child", "app", "--commit", self.commits["app"], "--request", "u")
        (self.dir / "agents" / "fleet-config.yaml").write_text(
            with_block("meta:\n  path: meta\n").replace("DEFS", str(self.defs)), encoding="utf-8")
        self.assertEqual(self.pin("--dry-run").status, 0)

    def test_the_meta_checkout_must_be_on_main_clean_and_unstaged(self):
        git_support.git(self.meta, "switch", "-q", "-c", "topic")
        self.assertIn("not main", self.refused(self.pin(), "meta_not_clean")["message"])
        git_support.git(self.meta, "switch", "-q", "--detach")
        self.assertIn("(detached)", self.refused(self.pin(), "meta_not_clean")["message"])
        git_support.git(self.meta, "switch", "-q", "main")
        (self.meta / "note.txt").write_text("x\n", encoding="utf-8")
        self.assertEqual(self.refused(self.pin(), "meta_not_clean")["paths"], ["?? note.txt"])
        git_support.git(self.meta, "add", "note.txt")
        self.assertEqual(self.refused(self.pin(), "meta_not_clean")["paths"], ["A  note.txt", "note.txt"])

    def test_a_staged_pointer_counts_even_when_the_submodule_ignores_changes(self):
        git_support.git(self.meta, "config", "--file", ".gitmodules", "submodule.app.ignore", "all")
        git_support.git(self.meta, "commit", "-q", "-am", "ignore all")
        git_support.git(self.meta, "update-index", "--cacheinfo", f"160000,{self.commits['app']},app")
        self.assertEqual(self.refused(self.pin(), "meta_not_clean")["paths"], ["app"])

    def test_a_pointer_that_moved_in_the_working_tree_does_not_block_the_pin(self):
        git_support.git(self.meta / "app", "checkout", "-q", self.commits["app"])
        self.assertEqual(self.pin().status, 0)

    def test_an_index_with_other_paths_after_staging_is_refused(self):
        real = meta_pin.git_run.lines

        def lines(folder, *args):
            found = real(folder, *args)
            return [*found, "other.txt"] if args[:2] == ("diff", "--cached") and found else found

        with mock.patch.object(meta_pin.git_run, "lines", lines):
            self.assertEqual(self.refused(self.pin(), "meta_not_clean")["paths"], ["app", "lib", "other.txt"])


class FailureTests(PinCase):
    """A commit that fails leaves nothing staged, and a held lock stops the pin."""

    def hook(self):
        """Install a pre-commit hook that refuses every commit."""
        path = self.meta / ".git" / "hooks" / "pre-commit"
        path.parent.mkdir(exist_ok=True)
        path.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)

    def test_a_failed_commit_unstages_the_pointers(self):
        self.hook()
        before = self.head()
        self.refused(self.pin(), "git_failed")
        self.assertEqual((self.head(), git_support.git(self.meta, "diff", "--cached", "--name-only",
                                                       "--ignore-submodules=none")), (before, ""))

    def test_a_failed_unstage_is_added_to_the_error(self):
        self.hook()
        real = meta_pin.git_run.result

        def result(folder, *args):
            return (1, "") if args[:1] == ("reset",) else real(folder, *args)

        with mock.patch.object(meta_pin.git_run, "result", result):
            self.assertTrue(self.refused(self.pin(), "git_failed")["unstage_failed"])

    def test_a_held_lock_stops_the_pin_after_the_wait(self):
        lib = str(locked_file.__file__).rsplit("/agent_fleet_lib", 1)[0]
        lock = str(self.meta / ".git" / meta_pin.LOCK)
        code = ("import sys, time\nsys.path.insert(0, sys.argv[1])\nfrom pathlib import Path\n"
                "from agent_fleet_lib import locked_file\nwith locked_file.locked(Path(sys.argv[2])):\n"
                "    print('held', flush=True)\n    time.sleep(30)\n")
        with subprocess.Popen([sys.executable, "-c", code, lib, lock], stdout=subprocess.PIPE, text=True) as holder:
            try:
                self.assertEqual(holder.stdout.readline().strip(), "held")
                with mock.patch.object(meta_pin, "LOCK_WAIT", 0.2):
                    error = self.refused(self.pin(), "lock_timeout")
                self.assertEqual(error["subject"], lock)
            finally:
                holder.kill()


class CallerTests(PinCase):
    """The operator may pin; an agent may only when its live seat is the pin owner."""

    def dry(self, names, pane=PANE):
        """Run a dry pin from the pane with herdr listing these seats."""
        return self.as_seat(names, pane, flags=("--dry-run",))

    def test_the_captain_seat_may_pin(self):
        run = self.as_seat(["Captain", "worker1"])
        self.assertEqual((run.status, run.doc["result"]["caller"]), (0, "captain"))

    def test_another_seat_a_missing_seat_and_a_foreign_fleet_are_refused(self):
        error = self.refused(self.as_seat(["Captain", "worker1"], pane="p2"), "not_pin_owner")
        self.assertEqual(error["candidates"], ["captain"])
        self.refused(self.as_seat(["Captain"], pane="p9"), "not_pin_owner")
        self.refused(self.as_seat(["Captain@other"]), "not_pin_owner")
        self.assertEqual(self.as_seat(["Captain@demo"]).status, 0)

    def test_a_fleet_suffix_with_no_fleet_name_is_refused(self):
        text = with_block("meta:\n  path: meta\n").replace("DEFS", str(self.defs)).replace("fleet: demo\n", "")
        (self.dir / "agents" / "fleet-config.yaml").write_text(text, encoding="utf-8")
        self.refused(self.as_seat(["Captain@demo"]), "not_pin_owner")

    def test_pin_owner_may_name_another_agent(self):
        text = with_block(BLOCK.replace("path: meta\n", "path: meta\n  pin_owner: worker1\n"))
        (self.dir / "agents" / "fleet-config.yaml").write_text(text.replace("DEFS", str(self.defs)), encoding="utf-8")
        self.refused(self.as_seat(["Captain", "worker1"]), "not_pin_owner")
        self.assertEqual(self.as_seat(["Captain", "worker1"], pane="p2").doc["result"]["caller"], "worker1")

    def test_the_captain_is_the_entry_with_the_role_else_the_one_named_captain_else_the_admiral(self):
        base = with_block(BLOCK).replace("DEFS", str(self.defs))
        named = base.replace("  Captain:\n    purpose: Leads.\n    tui: claude\n    role: captain\n",
                             "  Captain:\n    purpose: Leads.\n    tui: claude\n    role: builder\n"
                             "  Boss:\n    purpose: Leads.\n    tui: claude\n    role: captain\n")
        (self.dir / "agents" / "fleet-config.yaml").write_text(named, encoding="utf-8")
        self.refused(self.dry(["Captain", "Boss"]), "not_pin_owner")
        self.assertEqual(self.dry(["Captain", "Boss"], pane="p2").status, 0)
        nobody = named.replace("role: captain", "role: builder")
        (self.dir / "agents" / "fleet-config.yaml").write_text(nobody, encoding="utf-8")
        run = self.dry(["Captain"])
        self.assertEqual(run.status, 0, run.out)
        boss = "  Boss:\n    purpose: Leads.\n    tui: claude\n    role: "
        admiral = nobody.replace("  Captain:", "  Chief:").replace(f"{boss}builder\n", f"{boss}admiral\n")
        (self.dir / "agents" / "fleet-config.yaml").write_text(admiral, encoding="utf-8")
        self.assertEqual(self.dry(["Chief", "Boss"], pane="p2").status, 0)
