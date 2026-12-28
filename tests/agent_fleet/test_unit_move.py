"""Tests of `fleet_unit_move.py`: the helper that finishes a moved fleet's launchd handover or undoes the move.

Every `launchctl` call goes to a stub that keeps the loaded jobs in a dictionary; no test runs a real one.
Cites the "Installed Units" section of docs/specs/moved-specifications.md.
"""

import fcntl
import io
import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agent_fleet_lib import yaml_subset
from agent_fleet_lib.errors import FleetError

from .support import SCRIPTS_TOOL, load

unit_move = load("unit_move")
unit_move_cli = load("unit_move_cli")
unit_move_record = load("unit_move_record")
unit_move_start = load("unit_move_start")
unit_move_launchd = load("unit_move_launchd")
cli_run = load("cli_run")


class Clock:
    """A clock whose sleep advances it, so a wait of seconds takes no time."""

    def __init__(self):
        self.now = 0.0

    def sleep(self, seconds):
        """Advance the clock."""
        self.now += seconds

    def monotonic(self):
        """Return the clock."""
        return self.now


class Launchctl:
    """A `launchctl` stand-in: loaded jobs by label with their plist path and whether they run."""

    def __init__(self, plists):
        self.plists = plists  # plist path to label, as read from the plist's own Label key
        self.jobs, self.calls = {}, []
        self.flags = {name: set() for name in ("stuck", "refuse", "refuse_new", "idle", "interrupt")}

    def put(self, label, plist, running=True):
        """Load a job as the host had it."""
        self.jobs[label] = {"path": str(plist), "running": running}

    def __call__(self, argv):
        self.calls.append(argv[1:])
        verb, target = argv[1], argv[-1]
        if verb == "print":
            job = self.jobs.get(target.split("/", 2)[2])
            text = f"x = {{\n\tstate = {'running' if job and job['running'] else 'not running'}\n"
            return self.done(0 if job else 113, text + (f"\tpath = {job['path']}\n" if job else ""))
        if verb == "bootout":
            label = target.split("/", 2)[2]
            if label not in self.flags["stuck"]:
                self.jobs.pop(label, None)
            return self.done(0)
        label = self.plists.get(target)
        new_path = "/fleets/" in target
        if new_path and label in self.flags["interrupt"]:
            raise KeyboardInterrupt
        if label is None or label in self.flags["refuse"] or (new_path and label in self.flags["refuse_new"]) \
                or not Path(target).exists():
            return self.done(5, "", f"Bootstrap failed: 5: Input/output error {label}")
        self.jobs[label] = {"path": target, "running": label not in self.flags["idle"]}
        return self.done(0)

    @staticmethod
    def done(status, out="", err=""):
        """Return a finished process."""
        return subprocess.CompletedProcess([], status, out, err)


LABELS = ("com.x.daemon", "com.x.watch", "com.x.hygiene")


class TempCase(unittest.TestCase):
    """A temporary home with the folder of the fleets."""

    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        self.tmp = Path(tmp).resolve()
        self.env = {"HOME": str(self.tmp), "XDG_CONFIG_HOME": str(self.tmp / "xdg")}
        self.fleets = self.tmp / "xdg" / "agent-fleet" / "fleets"


class MoveCase(TempCase):
    """A fleet that moved from `old/demo` to `xdg/agent-fleet/fleets/demo` with three launchd jobs."""

    def setUp(self):
        super().setUp()
        self.old, self.new = self.tmp / "old" / "demo", self.fleets / "demo"
        (self.new / "launchd").mkdir(parents=True)
        for label in LABELS:
            text = f"<plist><key>Label</key><string>{label}</string><string>{self.old}/bin</string></plist>\n"
            (self.new / "launchd" / f"{label}.plist").write_text(text, encoding="utf-8")
        self.clock = Clock()
        self.ctl = Launchctl({str(self.new / "launchd" / f"{label}.plist"): label for label in LABELS}
                             | {str(self.old / "launchd" / f"{label}.plist"): label for label in LABELS})
        self.launchd = unit_move_launchd.Launchd(self.ctl, 501, self.clock.sleep, self.clock.monotonic)

    def plist(self, folder, label):
        """Return the plist path of a job inside a fleet folder."""
        return str(folder / "launchd" / f"{label}.plist")

    def write_record(self, **changes):
        """Write the record of the move with the daemon handed over and the watch job to load again."""
        data = {"fleet": "demo", "old": str(self.old), "new": str(self.new), "handed": "com.x.daemon",
                "state": "handed", "jobs": [{"label": "com.x.daemon", "plist": "com.x.daemon.plist"},
                                            {"label": "com.x.watch", "plist": "com.x.watch.plist",
                                             "running": False, "disabled": False}]} | changes
        (self.fleets / ".demo.unit-move.json").write_text(json.dumps(data), encoding="utf-8")
        return data

    def record(self):
        """Return the record on disk."""
        return json.loads((self.fleets / ".demo.unit-move.json").read_text(encoding="utf-8"))

    def finish(self, label="com.x.daemon", seconds=1.0):
        """Run the helper."""
        return unit_move.finish("demo", label, self.env, self.launchd, seconds)

    def refused(self, label="com.x.daemon", **details):
        """Run the helper and return the failure it must raise."""
        with self.assertRaises(FleetError) as caught:
            self.finish(label, **details)
        return caught.exception

    def host_had_it_loaded_from_old(self):
        """The host as the mover left it: the daemon still loaded from the old plist path, the watch job loaded."""
        self.ctl.put("com.x.daemon", self.plist(self.old, "com.x.daemon"))
        self.ctl.put("com.x.watch", self.plist(self.old, "com.x.watch"), running=False)


class FinishTests(MoveCase):
    """The handover."""

    def test_the_handed_job_is_unloaded_then_loaded_from_its_new_plist_and_the_record_goes(self):
        self.write_record()
        self.host_had_it_loaded_from_old()
        move = self.finish()
        self.assertEqual(self.ctl.jobs["com.x.daemon"], {"path": self.plist(self.new, "com.x.daemon"), "running": True})
        self.assertEqual(self.ctl.jobs["com.x.watch"]["path"], self.plist(self.new, "com.x.watch"))
        verbs = [call[0] for call in self.ctl.calls if call[0] != "print"]
        self.assertEqual(verbs, ["bootout", "bootstrap", "bootout", "bootstrap"])
        self.assertEqual(self.ctl.calls[0], ["print", "gui/501/com.x.daemon"])
        self.assertFalse((self.fleets / ".demo.unit-move.json").exists())
        self.assertEqual(move.notes, [f"Note: reloaded com.x.daemon from {self.plist(self.new, 'com.x.daemon')}",
                                      f"Note: reloaded com.x.watch from {self.plist(self.new, 'com.x.watch')}"])
        self.assertNotIn(str(self.old), (self.new / "launchd" / "com.x.daemon.plist").read_text(encoding="utf-8"))
        self.assertIn(str(self.new), (self.new / "launchd" / "com.x.daemon.plist").read_text(encoding="utf-8"))

    def test_a_job_that_is_missing_is_loaded_and_one_already_on_its_new_plist_is_left(self):
        self.write_record()
        self.ctl.put("com.x.daemon", self.plist(self.new, "com.x.daemon"))
        move = self.finish()
        self.assertEqual([call[0] for call in self.ctl.calls if call[0] in ("bootout", "bootstrap")], ["bootstrap"])
        self.assertEqual(len(move.notes), 1)
        self.assertIn("com.x.watch", move.notes[0])

    def test_a_binary_plist_moves_as_it_is(self):
        binary = self.new / "launchd" / "com.x.daemon.plist"
        binary.write_bytes(b"bplist00\xff\xfe" + str(self.old).encode())
        self.write_record()
        self.finish()
        self.assertEqual(binary.read_bytes(), b"bplist00\xff\xfe" + str(self.old).encode())

    def test_a_job_loaded_but_idle_is_waited_for_only_when_it_ran(self):
        self.write_record()
        self.ctl.flags["idle"].add("com.x.watch")
        self.finish()
        self.assertFalse(self.ctl.jobs["com.x.watch"]["running"])
        self.assertTrue(self.ctl.jobs["com.x.daemon"]["running"])

    def test_the_checkpoint_marks_each_job_loaded_in_the_record_while_it_runs(self):
        self.write_record()
        seen = []
        real = unit_move_record.save

        def watch(path, data):
            seen.append(json.dumps(data))
            real(path, data)

        with mock.patch.object(unit_move_record, "save", watch):
            self.finish()
        self.assertEqual(len(seen), 2)
        self.assertIn('"reloaded": true', seen[0])


class RecordTests(MoveCase):
    """What the helper refuses before it changes anything."""

    def test_no_record_is_file_missing(self):
        self.assertEqual(self.refused().code, "file_missing")

    def test_a_record_that_is_not_json_or_not_this_fleets_or_incomplete_is_file_invalid(self):
        path = self.fleets / ".demo.unit-move.json"
        path.write_text("{", encoding="utf-8")
        self.assertIn("is not JSON", self.refused().message)
        path.write_text("[]", encoding="utf-8")
        self.assertIn("not the record of the fleet demo", self.refused().message)
        self.write_record(fleet="other")
        self.assertEqual(self.refused().code, "file_invalid")
        self.write_record(new="")
        self.assertIn("old and new folders", self.refused().message)
        self.write_record(jobs=[])
        self.assertIn("has no jobs", self.refused().message)
        self.write_record(jobs=["x"])
        self.assertIn("without a label and a plist", self.refused().message)
        self.write_record(jobs=[{"label": "a", "plist": ""}])
        self.assertEqual(self.refused().code, "file_invalid")
        self.write_record(jobs=[{"label": "com.x.daemon", "plist": "p", "running": "yes"}])
        self.assertIn("not a boolean", self.refused().message)

    def test_a_job_without_flags_means_running_and_enabled(self):
        self.write_record()
        data = unit_move_record.load(self.fleets / ".demo.unit-move.json", "demo")
        self.assertEqual((data["jobs"][0]["running"], data["jobs"][0]["disabled"]), (True, False))

    def test_a_label_the_record_does_not_hold_and_an_undone_record_are_refused(self):
        self.write_record()
        self.assertIn("does not record the job com.x.other", self.refused("com.x.other").message)
        self.write_record(state="undone", failure="boom")
        self.assertIn("already put back: boom", self.refused().message)
        self.write_record(state="failed")
        self.assertEqual(self.refused().code, "unit_move_failed")

    def test_a_lock_that_stays_held_is_lock_timeout_and_changes_nothing(self):
        self.write_record()
        self.host_had_it_loaded_from_old()
        before = (self.fleets / ".demo.unit-move.json").read_text(encoding="utf-8")
        descriptor = os.open(self.fleets / ".demo.move.lock", os.O_CREAT | os.O_RDWR)
        self.addCleanup(os.close, descriptor)
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        self.assertEqual(self.refused(seconds=0.0).code, "lock_timeout")
        self.assertEqual((self.fleets / ".demo.unit-move.json").read_text(encoding="utf-8"), before)
        self.assertEqual(self.ctl.calls, [])
        self.assertTrue((self.new / "launchd").is_dir())


class UndoTests(MoveCase):
    """A failed handover puts the whole move back."""

    def moved(self):
        """Make the state a mover leaves: the folder at the new path, the daemon loaded from the old plist."""
        self.write_record()
        self.host_had_it_loaded_from_old()
        self.old.parent.mkdir(parents=True, exist_ok=True)
        for label in LABELS:
            path = self.new / "launchd" / f"{label}.plist"
            path.write_text(path.read_text(encoding="utf-8").replace(str(self.old), str(self.new)), encoding="utf-8")

    def test_a_refused_bootstrap_puts_the_folder_the_plists_and_the_jobs_back(self):
        self.moved()
        self.ctl.flags["refuse_new"].add("com.x.watch")
        failure = self.refused()
        self.assertEqual(failure.code, "unit_move_failed")
        self.assertIn("could not finish moving", failure.message)
        self.assertIn("com.x.watch", failure.message)
        self.assertTrue(failure.message.endswith(f"the jobs are back on {self.old}"), failure.message)
        self.assertTrue(self.old.is_dir())
        self.assertFalse(self.new.exists() and (self.new / "launchd").exists())
        self.assertIn(str(self.old), (self.old / "launchd" / "com.x.daemon.plist").read_text(encoding="utf-8"))
        self.assertEqual(self.ctl.jobs["com.x.daemon"]["path"], self.plist(self.old, "com.x.daemon"))

    def test_the_reason_stays_in_the_record_for_the_next_read(self):
        self.moved()
        self.ctl.flags["refuse_new"].add("com.x.daemon")
        self.refused()
        data = self.record()
        self.assertEqual(data["state"], "undone")
        self.assertIn("bootstrap of com.x.daemon", data["failure"])

    def test_a_job_already_loaded_from_the_new_path_is_unloaded_again(self):
        self.moved()
        self.ctl.flags["refuse_new"].add("com.x.watch")
        self.refused()
        calls = [call for call in self.ctl.calls if call[0] == "bootout"]
        self.assertGreaterEqual(len(calls), 2)
        self.assertEqual(self.ctl.jobs["com.x.watch"]["path"], self.plist(self.old, "com.x.watch"))

    def test_a_folder_that_never_reached_its_new_path_is_undone_from_the_old_folder(self):
        self.write_record()
        shutil.rmtree(self.new)
        (self.old / "launchd").mkdir(parents=True)
        for label in LABELS:
            (self.old / "launchd" / f"{label}.plist").write_text("x", encoding="utf-8")
        self.ctl.put("com.x.daemon", self.plist(self.old, "com.x.daemon"))
        failure = self.refused()
        self.assertIn(f"the fleet folder is not at {self.new}", failure.message)
        self.assertIn("the jobs are back on", failure.message)
        self.assertEqual(self.ctl.jobs["com.x.watch"]["path"], self.plist(self.old, "com.x.watch"))

    def test_a_job_that_will_not_unload_in_time_fails_the_move_after_the_bound(self):
        self.moved()
        self.ctl.flags["stuck"].add("com.x.daemon")
        failure = self.refused()
        self.assertIn("com.x.daemon did not unload within 30 seconds", failure.message)
        self.assertGreaterEqual(self.clock.now, 30)

    def test_a_job_that_loads_from_another_plist_is_a_failed_load(self):
        self.moved()
        original = self.ctl.__call__

        def odd(argv):
            done = original(argv)
            if argv[1] == "bootstrap" and argv[-1].startswith(str(self.new)):
                self.ctl.jobs[self.ctl.plists[argv[-1]]]["path"] = "/elsewhere.plist"
            return done

        self.launchd.run = odd
        self.assertIn("did not load from", self.refused().message)

    def test_an_undo_that_cannot_restore_keeps_the_record_and_says_so(self):
        self.moved()
        self.ctl.flags["refuse"].update({"com.x.daemon", "com.x.watch"})
        failure = self.refused()
        self.assertIn("restoring the jobs", failure.message)
        self.assertIn(f"the record {self.fleets / '.demo.unit-move.json'} stays", failure.message)
        data = self.record()
        self.assertEqual(data["state"], "failed")
        self.assertIn("restoring the old path failed", data["failure"])

    def test_a_record_that_cannot_be_saved_does_not_stop_the_restoration(self):
        self.moved()
        self.ctl.flags["refuse_new"].add("com.x.watch")
        real = unit_move_record.save
        calls = []

        def broken(path, data):
            calls.append(1)
            if len(calls) > 1:
                raise OSError("disk full")
            real(path, data)

        with mock.patch.object(unit_move_record, "save", broken):
            failure = self.refused()
        self.assertIn("disk full", failure.message)
        self.assertTrue(self.old.is_dir())

    def test_an_interrupt_undoes_the_move_and_is_raised_again(self):
        self.moved()
        self.ctl.flags["interrupt"].add("com.x.watch")
        with self.assertRaises(KeyboardInterrupt):
            self.finish()
        self.assertEqual(self.record()["failure"], "interrupted")
        self.assertTrue(self.old.is_dir())
        self.assertEqual(self.ctl.jobs["com.x.daemon"]["path"], self.plist(self.old, "com.x.daemon"))

    def test_the_folder_is_not_moved_over_an_old_folder_that_exists(self):
        self.moved()
        self.old.mkdir(parents=True)
        self.ctl.flags["refuse_new"].add("com.x.watch")
        self.refused()
        self.assertTrue((self.new / "launchd").is_dir())


class LaunchdTests(unittest.TestCase):
    """The launchctl calls."""

    def make(self, stdout="", status=0, stderr=""):
        """Return a launchd whose runner always answers the same."""
        clock = Clock()
        done = subprocess.CompletedProcess([], status, stdout, stderr)
        return unit_move_launchd.Launchd(lambda argv: done, 7, clock.sleep, clock.monotonic)

    def test_print_reads_the_state_and_the_path_and_a_failure_means_not_loaded(self):
        state = self.make("a = {\n\tstate = running\n\tpath = /p.plist\n}\n").state("x")
        self.assertEqual((state.loaded, state.running, state.path), (True, True, "/p.plist"))
        state = self.make("a = {\n\tstate = SIGTERMed\n}\n").state("x")
        self.assertEqual((state.loaded, state.running, state.path), (True, False, None))
        self.assertEqual(self.make(status=113).state("x"), unit_move_launchd.State(False))
        self.assertEqual(self.make().domain, "gui/7")

    def test_a_refused_bootstrap_names_the_reason_or_the_status(self):
        with self.assertRaises(FleetError) as caught:
            self.make(status=5, stderr="denied\n").load("x", "/p.plist", True)
        self.assertEqual(caught.exception.message, "launchctl bootstrap of x from /p.plist failed: denied")
        with self.assertRaises(FleetError) as caught:
            self.make(status=5).load("x", "/p.plist", True)
        self.assertTrue(caught.exception.message.endswith("status 5"))

    def test_the_default_runner_runs_a_command(self):
        done = unit_move_launchd.run_command([sys.executable, "-c", "print('ok')"])
        self.assertEqual((done.returncode, done.stdout), (0, "ok\n"))
        self.assertIsInstance(unit_move_launchd.Launchd().uid, int)


class StartTests(unittest.TestCase):
    """The detached start of the helper."""

    def test_the_helper_starts_in_a_new_session_and_a_thread_waits_for_it(self):
        waited = []
        process = mock.Mock(wait=lambda: waited.append(1))
        popen = mock.Mock(return_value=process)
        thread = unit_move_start.start("/usr/bin/python3", "demo", "com.x.daemon", popen)
        thread.join(5)
        argv = popen.call_args.args[0]
        self.assertEqual((argv[0], argv[2:]), ("/usr/bin/python3", ["--fleet", "demo", "--label", "com.x.daemon"]))
        self.assertTrue(argv[1].endswith("fleet_unit_move.py"))
        self.assertTrue(popen.call_args.kwargs["start_new_session"])
        self.assertEqual((waited, thread.daemon), ([1], True))
        self.assertEqual(unit_move_start.HELPER, SCRIPTS_TOOL / "fleet_unit_move.py")


class CliTests(MoveCase):
    """The command line and the script."""

    def call(self, *argv):
        """Run the command line; return the status, the document, and standard error."""
        out, err = io.StringIO(), io.StringIO()
        process = cli_run.Process(self.env, self.tmp, stdin=io.StringIO())
        status = unit_move_cli.main(list(argv), out, err, process, self.launchd)
        return status, yaml_subset.loads(out.getvalue()), err.getvalue()

    def test_a_finished_handover_prints_the_jobs_and_a_note_for_each_on_standard_error(self):
        self.write_record()
        status, doc, err = self.call("--fleet", "demo", "--label", "com.x.daemon", "--lock-seconds", "5")
        self.assertEqual(status, 0)
        self.assertEqual(doc["result"], {"outcome": "finished", "kind": "unit_move", "fleet": "demo",
                                         "label": "com.x.daemon", "reloaded": ["com.x.daemon", "com.x.watch"]})
        self.assertEqual(err.count("Note: reloaded "), 2)

    def test_a_failure_is_an_error_record_with_the_error_exit(self):
        self.write_record()
        self.ctl.flags["refuse"].add("com.x.watch")
        status, doc, _err = self.call("--fleet-name", "demo", "--job", "com.x.daemon")
        self.assertEqual((status, doc["error"]["code"]), (1, "unit_move_failed"))

    def test_a_bad_lock_wait_is_a_usage_error_and_nothing_is_read(self):
        for bad in ("soon", "-1"):
            status, doc, _err = self.call("--fleet", "demo", "--label", "x", "--lock-seconds", bad)
            self.assertEqual((status, doc["error"]["code"]), (2, "usage"))

    def test_the_fleet_and_the_label_are_required(self):
        status, doc, _err = self.call("--fleet", "demo")
        self.assertNotEqual(status, 0)
        self.assertIn("error", doc)

    def test_the_script_runs_the_command_line(self):
        out = io.StringIO()
        argv = ["fleet_unit_move.py", "--fleet", "demo", "--label", "x"]
        with mock.patch.dict(os.environ, self.env), mock.patch.object(sys, "argv", argv), \
                mock.patch.object(sys, "stdout", out), self.assertRaises(SystemExit) as stop:
            runpy.run_path(str(SCRIPTS_TOOL / "fleet_unit_move.py"), run_name="__main__")
        self.assertEqual(stop.exception.code, 10)
        self.assertEqual(yaml_subset.loads(out.getvalue())["error"]["code"], "file_missing")

    def test_importing_the_script_runs_nothing(self):
        found = runpy.run_path(str(SCRIPTS_TOOL / "fleet_unit_move.py"), run_name="fleet_unit_move")
        self.assertTrue(callable(found["main"]))

    def test_main_uses_the_real_launchd_and_standard_error_when_given_none(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            process = cli_run.Process(self.env, stdin=io.StringIO())
            status = unit_move_cli.main(["--fleet", "demo", "--label", "x"], process=process)
        self.assertNotEqual(status, 0)
        self.assertIn("file_missing", out.getvalue())


if __name__ == "__main__":
    unittest.main()
