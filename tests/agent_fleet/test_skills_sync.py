"""Tests of `skills_sync.py`: the target, pull, `pull --install`, behind, and the daily job.

Every test works on temporary git repositories and temporary home folders; none touches a real skills checkout.
Cites R-SETUP-008, R-SETUP-009, R-ROLE-026, and docs/specs/moved-specifications.md#skills-sync.
"""

import hashlib
import io
import os
import plistlib
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from agent_fleet_lib import yaml_subset
from agent_fleet_lib.errors import FleetError

from .support import CONFIG, SCRIPTS_TOOL, START, FleetCase, inbox, load, mail

cli = load("skills_sync_cli")
git_module = load("skills_git")
notify = load("skills_notify")
schedule = load("skills_schedule")
cli_run = load("cli_run")

GIT_ENV = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "Test",
           "GIT_AUTHOR_EMAIL": "test@example.com", "GIT_COMMITTER_NAME": "Test",
           "GIT_COMMITTER_EMAIL": "test@example.com", "GIT_TERMINAL_PROMPT": "0"}
INSTALL = "#!/bin/bash\necho installed >> \"$PWD/../install.log\"\necho install-output\n"


def git(folder, *args):
    """Run git in a temporary repository and return its output."""
    done = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, check=True)
    return done.stdout.strip()


class Recorder:
    """A launchctl and systemctl stand-in, since a test never starts a real scheduler job."""

    def __init__(self, fail=()):
        self.calls, self.fail = [], tuple(fail)

    def __call__(self, argv):
        self.calls.append(argv)
        failing = any(word in argv for word in self.fail)
        return subprocess.CompletedProcess(argv, 3 if failing else 0, "", "refused by the stub\n" if failing else "")


class RepoCase(unittest.TestCase):
    """A bare origin, a clone that is the skills checkout, and a second clone that makes upstream commits."""

    def setUp(self):
        patch = mock.patch.dict(os.environ, GIT_ENV)
        patch.start()
        self.addCleanup(patch.stop)
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        self.tmp = Path(tmp).resolve()
        self.origin, self.checkout, self.seed = self.tmp / "origin.git", self.tmp / "skills", self.tmp / "seed"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True)
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.seed)], check=True, capture_output=True)
        git(self.seed, "checkout", "-q", "-b", "main")
        (self.seed / "scripts").mkdir()
        (self.seed / "scripts" / "install.sh").write_text(INSTALL, encoding="utf-8")
        (self.seed / "skills" / "alpha").mkdir(parents=True)
        (self.seed / "skills" / "alpha" / "SKILL.md").write_text("one\n", encoding="utf-8")
        self.commit("first")
        git(self.seed, "push", "-q", "-u", "origin", "main")
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.checkout)], check=True, capture_output=True)

    def commit(self, subject, files=None):
        """Commit the files (path to text) in the seed clone, or one new file, and return the new commit."""
        for path, text in (files or {f"note-{subject}.txt": subject}).items():
            target = self.seed / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        git(self.seed, "add", "-A")
        git(self.seed, "commit", "-q", "-m", subject)
        return git(self.seed, "rev-parse", "HEAD")

    def push(self, subject="second", files=None, branch="main"):
        """Make a commit upstream and push it to origin."""
        sha = self.commit(subject, files)
        git(self.seed, "push", "-q", "origin", f"HEAD:{branch}")
        return sha

    def head(self):
        """Return the checkout's HEAD."""
        return git(self.checkout, "rev-parse", "HEAD")


class TargetTests(RepoCase):
    """Which branch the checkout follows."""

    def test_the_default_target_is_origin_main_with_no_line_when_on_main(self):
        wanted = git_module.target(self.checkout)
        self.assertEqual((wanted.ref, wanted.via, wanted.on_branch, wanted.lines()),
                         ("origin/main", "origin_main", True, []))

    def test_another_branch_with_no_upstream_falls_back_with_a_warning_and_is_not_on_the_branch(self):
        git(self.checkout, "switch", "-q", "-c", "work")
        wanted = git_module.target(self.checkout)
        self.assertEqual((wanted.ref, wanted.on_branch), ("origin/main", False))
        self.assertEqual(len(wanted.lines()), 1)
        self.assertTrue(wanted.lines()[0].startswith("Warning:") and "origin/main" in wanted.lines()[0])

    def test_a_branch_with_an_upstream_follows_it_and_the_note_names_the_commands(self):
        git(self.checkout, "switch", "-q", "-c", "work")
        git(self.checkout, "push", "-q", "-u", "origin", "work")
        wanted = git_module.target(self.checkout)
        self.assertEqual((wanted.ref, wanted.via, wanted.on_branch), ("origin/work", "upstream", True))
        line = wanted.lines()[0]
        self.assertTrue(line.startswith("Note: following origin/work, the upstream of work"))
        self.assertIn("skills.privateFork.remote", line)
        self.assertIn("just private-fork-setup", line)

    def test_a_local_upstream_does_not_count(self):
        git(self.checkout, "switch", "-q", "-c", "work", "--track", "main")
        self.assertEqual(git_module.target(self.checkout).via, "origin_main")

    def test_a_detached_head_falls_back_to_origin_main(self):
        git(self.checkout, "checkout", "-q", "--detach")
        wanted = git_module.target(self.checkout)
        self.assertEqual((wanted.ref, wanted.on_branch, wanted.current), ("origin/main", False, None))

    def test_the_private_fork_setting_wins_and_the_branch_defaults_to_priv(self):
        git(self.checkout, "config", "skills.privateFork.remote", "origin")
        self.assertEqual(git_module.target(self.checkout).ref, "origin/priv")
        git(self.checkout, "config", "skills.privateFork.branch", "fork")
        wanted = git_module.target(self.checkout)
        self.assertEqual((wanted.ref, wanted.via, wanted.on_branch, wanted.lines()),
                         ("origin/fork", "private_fork", False, []))
        git(self.checkout, "switch", "-q", "-c", "fork")
        self.assertTrue(git_module.target(self.checkout).on_branch)


class Streams:
    """The two streams of one call."""

    def __init__(self):
        self.out, self.err = io.StringIO(), io.StringIO()


class SyncCase(RepoCase):
    """Runs the command line against the temporary checkout."""

    def setUp(self):
        super().setUp()
        self.now = START
        self.recorder = Recorder()
        self.home = self.tmp / "home"
        self.env = {"HOME": str(self.home), "XDG_CONFIG_HOME": str(self.home / ".config"), "PATH": "/usr/bin:/bin"}

    def host(self, checkout=None):
        """Return the host of the temporary checkout, or of another folder."""
        return schedule.Host(checkout or self.checkout, system="linux", uid=501, python="/usr/bin/python3",
                             run=self.recorder)

    def host_on(self, system, python="/usr/bin/python3"):
        """Return the host of the temporary checkout on another system."""
        return schedule.Host(self.checkout, system=system, uid=501, python=python, run=self.recorder)

    def call(self, *argv, env=None, host=None):
        """Run `skills_sync.py` and return its status, standard output, and standard error."""
        streams = Streams()
        process = cli_run.Process(self.env if env is None else env, self.tmp, lambda: self.now, io.StringIO())
        status = cli.main(list(argv), streams.out, streams.err, process, host or self.host())
        text = streams.out.getvalue()
        start = re.search(r"^(result|error|behind):", text, re.MULTILINE)
        return status, yaml_subset.loads(text[start.start():]) if start else None, text, streams.err.getvalue()

    def ok(self, *argv, **kwargs):
        """Run a command that must exit 0 and return its document."""
        status, doc, out, _err = self.call(*argv, **kwargs)
        self.assertEqual(status, 0, out)
        return doc


class PullTests(SyncCase):
    """`pull` and `behind`."""

    def test_pull_fast_forwards_and_a_second_pull_changes_nothing(self):
        new = self.push()
        doc = self.ok("pull")
        self.assertEqual(self.head(), new)
        self.assertEqual((doc["result"]["outcome"], doc["result"]["new"], doc["result"]["target"]),
                         ("updated", new, "origin/main"))
        self.assertEqual(self.ok("pull")["result"]["outcome"], "unchanged")

    def test_pull_keeps_uncommitted_changes_to_files_it_does_not_update(self):
        self.push()
        (self.checkout / "scratch.txt").write_text("mine", encoding="utf-8")
        self.ok("pull")
        self.assertEqual((self.checkout / "scratch.txt").read_text(encoding="utf-8"), "mine")

    def test_pull_refuses_a_branch_that_does_not_follow_the_target_and_names_the_remedies(self):
        git(self.checkout, "switch", "-q", "-c", "work")
        before = self.head()
        status, doc, _out, err = self.call("pull")
        self.assertEqual((status, doc["error"]["code"], self.head()), (1, "sync_refused", before))
        self.assertIn("on work", doc["error"]["message"])
        self.assertIn("switch to main", doc["error"]["message"])
        self.assertIn("skills.privateFork.remote", doc["error"]["message"])
        self.assertIn("set-upstream-to", doc["error"]["message"])
        self.assertTrue(err.startswith("Warning:"))

    def test_pull_refuses_a_detached_head_and_a_private_fork_checkout_on_main(self):
        git(self.checkout, "checkout", "-q", "--detach")
        self.assertIn("detached HEAD", self.call("pull")[1]["error"]["message"])
        git(self.checkout, "switch", "-q", "main")
        git(self.checkout, "config", "skills.privateFork.remote", "origin")
        message = self.call("pull")[1]["error"]["message"]
        self.assertIn("git switch priv", message)
        self.assertNotIn("set-upstream-to", message)

    def test_pull_refuses_local_commits_the_target_lacks(self):
        (self.checkout / "mine.txt").write_text("x", encoding="utf-8")
        git(self.checkout, "add", "-A")
        git(self.checkout, "commit", "-q", "-m", "local")
        self.push()
        before = self.head()
        status, doc, _out, _err = self.call("pull")
        self.assertEqual((status, self.head()), (1, before))
        self.assertIn("local commits that origin/main lacks", doc["error"]["message"])
        self.assertIn("reset to origin/main", doc["error"]["message"])

    def test_pull_refuses_when_git_refuses_for_local_changes_to_updated_files(self):
        self.push("edit", {"skills/alpha/SKILL.md": "two\n"})
        (self.checkout / "skills" / "alpha" / "SKILL.md").write_text("mine\n", encoding="utf-8")
        before = self.head()
        status, doc, _out, _err = self.call("pull")
        self.assertEqual((status, self.head()), (1, before))
        self.assertIn("commit or discard", doc["error"]["message"])
        self.assertEqual((self.checkout / "skills" / "alpha" / "SKILL.md").read_text(encoding="utf-8"), "mine\n")

    def test_pull_refuses_a_checkout_that_is_not_a_clone(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        status, doc, _out, _err = self.call("pull", host=self.host(plain))
        self.assertEqual((status, doc["error"]["code"]), (1, "sync_refused"))
        self.assertIn("not a git clone", doc["error"]["message"])

    def test_pull_names_a_failed_fetch_and_a_fetch_that_times_out(self):
        git(self.checkout, "remote", "set-url", "origin", str(self.tmp / "nowhere.git"))
        message = self.call("pull")[1]["error"]["message"]
        self.assertIn("git fetch of origin/main failed", message)
        real = git_module.git

        def slow(checkout, *args, **kwargs):
            if "fetch" in args:
                raise subprocess.TimeoutExpired("git", 1)
            return real(checkout, *args, **kwargs)

        with mock.patch.object(git_module, "git", slow):
            self.assertIn("did not finish within", self.call("pull")[1]["error"]["message"])

    def test_behind_counts_the_last_fetched_commits_without_fetching(self):
        self.push()
        self.assertEqual(self.ok("behind")["behind"], {"target": "origin/main", "count": 0})
        git(self.checkout, "fetch", "-q")
        self.assertEqual(self.ok("behind")["behind"], {"target": "origin/main", "count": 1})

    def test_behind_on_another_branch_warns_and_a_target_never_fetched_is_refused(self):
        git(self.checkout, "switch", "-q", "-c", "work")
        status, _doc, _out, err = self.call("behind")
        self.assertEqual(status, 0)
        self.assertTrue(err.startswith("Warning:"))
        git(self.checkout, "config", "skills.privateFork.remote", "origin")
        status, doc, _out, _err = self.call("behind")
        self.assertEqual((status, doc["error"]["code"]), (1, "sync_refused"))
        self.assertIn("origin/priv has not been fetched", doc["error"]["message"])

    def test_the_default_checkout_is_four_levels_above_the_module_folder(self):
        self.assertEqual(cli.default_checkout(), SCRIPTS_TOOL.parents[2])


class LeadCase(SyncCase, FleetCase):
    """A fleet policy that names an admiral and a captain, so the notices have somewhere to go."""

    config_text = CONFIG + "  Admiral:\n    purpose: Sets strategy.\n    tui: claude\n    role: admiral\n"

    def setUp(self):
        FleetCase.setUp(self)
        SyncCase.setUp(self)
        self.env = {"HOME": str(self.dir), "XDG_CONFIG_HOME": str(self.dir / "xdg"), "PATH": "/usr/bin:/bin"}
        self.policy(captains=[{"name": "Captain", "work_area": str(self.dir)}], admiral={"name": "Admiral"})

    def policy(self, fleet="demo", **body):
        """Write a fleet's policy."""
        folder = self.dir / "xdg" / "agent-fleet" / "fleets" / fleet
        folder.mkdir(parents=True, exist_ok=True)
        text = "schema: 1\nkind: agent-fleet-policy\n" + yaml_subset.dumps(body)
        (folder / "policy.yaml").write_text(text, encoding="utf-8")

    def messages(self, name):
        """Return the (subject, from, body) of every message of an agent, oldest first."""
        folder = inbox.locate(self.config, name)
        return [(item.front.get("subject"), item.front["from"], item.body) for item in inbox.items(folder, True)]


class JobTests(LeadCase):
    """`pull --install`, the scheduled run."""

    def test_a_pull_that_moved_installs_and_tells_the_admiral_and_the_captain_once_each(self):
        self.push("alpha change", {"skills/alpha/SKILL.md": "two\n", "docs/guide.md": "g\n"})
        status, doc, out, err = self.call("pull", "--install")
        self.assertEqual(status, 0, out)
        self.assertIn("install-output", out)
        self.assertEqual((self.tmp / "install.log").read_text(encoding="utf-8"), "installed\n")
        self.assertEqual(len(doc["notified"]), 2)
        for name in ("Admiral", "Captain"):
            (subject, sender, body), = self.messages(name)
            self.assertEqual((subject, sender), ("Skills checkout updated", "skills-sync@demo"))
            self.assertIn("alpha change", body)
            self.assertIn("- skills/alpha", body)
            self.assertIn("- docs/guide.md", body)
            self.assertIn("scheduled sync", body)
            self.assertIn("Review the updates", body)
        self.assertEqual(err, "")

    def test_a_pull_that_moved_nothing_still_installs_and_sends_no_message(self):
        status, doc, out, _err = self.call("pull", "--install")
        self.assertEqual(status, 0)
        self.assertIn("install-output", out)
        self.assertNotIn("notified", doc)
        self.assertEqual(self.messages("Admiral"), [])

    def test_a_long_list_of_commits_is_capped_with_a_pointer_to_git_log(self):
        for number in range(23):
            self.push(f"commit {number}")
        self.call("pull", "--install")
        body = self.messages("Captain")[0][2]
        self.assertIn("Commits (23):", body)
        self.assertIn("- ... and 3 more; see git -C", body)
        self.assertEqual(body.count("- commit "), 20)

    def test_local_changes_are_refused_before_anything_changes_and_the_admiral_alone_is_told(self):
        self.push()
        (self.checkout / "scratch.txt").write_text("mine", encoding="utf-8")
        before = self.head()
        status, doc, out, _err = self.call("pull", "--install")
        self.assertEqual((status, self.head()), (1, before))
        self.assertIn("has local changes", doc["error"]["message"])
        self.assertFalse((self.tmp / "install.log").exists())
        (subject, _sender, body), = self.messages("Admiral")
        self.assertEqual(subject, "Skills checkout sync failed")
        self.assertIn("Error: ", body)
        self.assertIn("scheduled sync", body)
        self.assertEqual(self.messages("Captain"), [])
        self.assertNotIn("install-output", out)

    def test_a_failed_pull_skips_the_install_and_tells_the_admiral(self):
        git(self.checkout, "switch", "-q", "-c", "work")
        status, _doc, _out, _err = self.call("pull", "--install")
        self.assertEqual(status, 1)
        self.assertFalse((self.tmp / "install.log").exists())
        self.assertEqual(len(self.messages("Admiral")), 1)

    def test_an_install_that_exits_nonzero_names_the_script_and_the_status(self):
        self.push("break", {"scripts/install.sh": "#!/bin/bash\necho bad >&2\nexit 3\n"})
        status, doc, _out, err = self.call("pull", "--install")
        self.assertEqual(status, 1)
        self.assertEqual(doc["error"]["message"], "scripts/install.sh exited 3")
        self.assertIn("bad", err)
        self.assertEqual(self.messages("Captain"), [])
        self.assertIn("scripts/install.sh exited 3", self.messages("Admiral")[0][2])

    def test_an_install_that_does_not_finish_in_time_is_a_failure(self):
        self.push("slow", {"scripts/install.sh": "#!/bin/bash\nexec sleep 20\n"})
        with mock.patch.object(cli, "INSTALL_SECONDS", 0.3):
            status, doc, _out, _err = self.call("pull", "--install")
        self.assertEqual(status, 1)
        self.assertIn("did not finish within 0.005 minutes", doc["error"]["message"])

    def test_a_checkout_with_no_install_script_fails_like_any_failed_install(self):
        self.push("remove", {"docs/x.md": "x"})
        git(self.seed, "rm", "-q", "scripts/install.sh")
        git(self.seed, "commit", "-q", "-m", "drop install")
        git(self.seed, "push", "-q", "origin", "HEAD:main")
        status, doc, _out, _err = self.call("pull", "--install")
        self.assertEqual((status, doc["error"]["code"]), (1, "tool_failed"))

    def test_no_lead_is_a_note_and_a_bad_policy_or_an_unknown_lead_is_a_warning(self):
        self.policy(captains=[{"name": "Captain", "work_area": str(self.dir)}], admiral={"name": "Nobody"})
        self.push()
        status, _doc, _out, err = self.call("pull", "--install")
        self.assertEqual(status, 0)
        self.assertIn("Warning: could not tell nobody@demo", err)
        self.policy(captains=[{"name": "Captain", "work_area": str(self.dir)}], admiral={"name": "Admiral"})
        policy = self.dir / "xdg" / "agent-fleet" / "fleets" / "demo" / "policy.yaml"
        policy.write_text("old: format\n", encoding="utf-8")
        self.push("again")
        status, _doc, _out, err = self.call("pull", "--install")
        self.assertEqual(status, 0)
        self.assertIn("Warning: the policy of demo cannot be read", err)
        self.assertIn("Note: no lead to notify", err)
        shutil.rmtree(self.dir / "xdg")
        self.push("third")
        self.assertIn("Note: no lead to notify: no fleet policy on this host names an admiral or a captain",
                      self.call("pull", "--install")[3])

    def test_a_failure_with_no_admiral_says_so_in_a_note(self):
        self.policy(captains=[{"name": "Captain", "work_area": str(self.dir)}])
        git(self.checkout, "switch", "-q", "-c", "work")
        status, _doc, _out, err = self.call("pull", "--install")
        self.assertEqual(status, 1)
        self.assertIn("Note: no lead to notify: no fleet policy on this host names an admiral\n", err)

    def test_an_admiral_with_its_own_work_area_and_no_captains_is_placed_by_it(self):
        self.policy(captains=[], admiral={"name": "Admiral", "work_area": str(self.dir)})
        self.push()
        self.assertEqual(self.call("pull", "--install")[0], 0)
        self.assertEqual(len(self.messages("Admiral")), 1)
        self.policy(captains=[{"name": "Captain"}, "x"], admiral="Admiral")
        self.push("again")
        self.assertIn("no lead to notify", self.call("pull", "--install")[3])

    def test_the_kickoff_sync_installs_only_after_a_move_and_writes_install_output_to_standard_error(self):
        streams = Streams()
        sync = cli.Sync(self.host(), dict(self.env), lambda: self.now, streams.out, streams.err)
        document = cli.run_sync(sync, kickoff=True)
        self.assertEqual((document["result"]["outcome"], streams.out.getvalue(), streams.err.getvalue()),
                         ("unchanged", "", ""))
        self.assertFalse((self.tmp / "install.log").exists())
        self.push("later")
        document = cli.run_sync(sync, kickoff=True)
        self.assertEqual(document["result"]["outcome"], "updated")
        self.assertEqual((streams.out.getvalue(), streams.err.getvalue()), ("", "install-output\n"))
        self.assertIn("kickoff sync", self.messages("Captain")[0][2])
        git(self.checkout, "switch", "-q", "-c", "work")
        with self.assertRaises(FleetError):
            cli.run_sync(sync, kickoff=True)
        self.assertIn("kickoff sync", self.messages("Admiral")[-1][2])


class SystemSenderTests(FleetCase):
    """The one change to the mail library: a tool's own sender name."""

    def test_a_system_sender_is_not_an_agents_map_key_and_a_reserved_name_is_still_refused(self):
        path = mail.deliver_from_tool(self.config, "worker1@demo", "skills-sync@demo", "hello", "S",
                                      lambda: self.now)
        front, body = inbox.split(path.read_text(encoding="utf-8"), path)
        self.assertEqual((front["from"], body), ("skills-sync@demo", "hello"))
        with self.assertRaises(FleetError) as caught:
            mail.deliver(self.config, "worker1@demo", "skills-sync@demo", "hello")
        self.assertEqual(caught.exception.code, "agent_not_found")
        with self.assertRaises(FleetError) as caught:
            mail.deliver_from_tool(self.config, "worker1@demo", "fleet-monitor@demo", "hello", "S")
        self.assertEqual(caught.exception.code, "reserved_name")


LOCAL = timezone(timedelta(hours=-5))


class ScheduleTests(SyncCase):
    """`install`, `uninstall`, and the default time."""

    def test_the_command_runner_returns_the_finished_process(self):
        done = schedule.run_command([sys.executable, "-c", "print('hi')"])
        self.assertEqual((done.returncode, done.stdout), (0, "hi\n"))

    def systemd_files(self):
        """Return the service and timer paths of the temporary checkout."""
        ident = self.host().ident
        folder = self.home / ".config" / "systemd" / "user"
        return folder / f"host-skills-sync-{ident}.service", folder / f"host-skills-sync-{ident}.timer"

    def test_the_id_is_the_first_twelve_hex_digits_of_the_sha1_of_the_path(self):
        self.assertEqual(self.host().ident, hashlib.sha1(str(self.checkout).encode()).hexdigest()[:12])

    def test_install_on_linux_writes_a_service_and_a_timer_and_enables_the_timer(self):
        doc = self.ok("install", "--at", "06:30")
        service, timer = self.systemd_files()
        text = service.read_text(encoding="utf-8")
        self.assertIn('ExecStart="/usr/bin/python3" "', text)
        self.assertIn("skills_sync.py\" pull --install", text)
        self.assertIn('Environment="PATH=/usr/bin:/bin"', text)
        self.assertIn("OnCalendar=*-*-* 06:30:00\nPersistent=true", timer.read_text(encoding="utf-8"))
        self.assertEqual(doc["result"]["outcome"], "created")
        name = f"host-skills-sync-{self.host().ident}.timer"
        self.assertEqual(self.recorder.calls[-2:], [["systemctl", "--user", "daemon-reload"],
                                                    ["systemctl", "--user", "enable", "--now", name]])
        self.assertEqual(self.ok("install", "--at", "07:00")["result"]["outcome"], "updated")
        self.assertIn("07:00", timer.read_text(encoding="utf-8"))

    def test_install_quotes_unusual_paths_for_systemd(self):
        host = self.host_on("linux", '/odd path/py"thon%')
        self.ok("install", "--at", "06:30", host=host)
        self.assertIn('ExecStart="/odd path/py\\"thon%%"', self.systemd_files()[0].read_text(encoding="utf-8"))

    def test_install_on_macos_writes_an_escaped_plist_and_bootstraps_it(self):
        host = self.host_on("darwin")
        env = {**self.env, "PATH": "/a&b:/usr/bin"}
        doc = self.ok("install", "--at", "05:05", host=host, env=env)
        label = f"com.example.skills-sync.{host.ident}"
        path = self.home / "Library" / "LaunchAgents" / f"{label}.plist"
        loaded = plistlib.loads(path.read_bytes())
        self.assertEqual(loaded["Label"], label)
        self.assertEqual(loaded["ProgramArguments"][2:], ["pull", "--install"])
        self.assertEqual(loaded["EnvironmentVariables"]["PATH"], "/a&b:/usr/bin")
        self.assertEqual(loaded["StartCalendarInterval"], {"Hour": 5, "Minute": 5})
        log = self.home / "Library" / "Logs" / f"host-skills-sync.{host.ident}.log"
        self.assertEqual(loaded["StandardOutPath"], str(log))
        self.assertEqual(self.recorder.calls, [["launchctl", "bootout", f"gui/501/{label}"],
                                               ["launchctl", "bootstrap", "gui/501", str(path)]])
        self.assertEqual(doc["result"]["files"], [str(path)])

    def test_a_dry_run_prints_what_it_would_do_and_changes_nothing(self):
        doc = self.ok("install", "--at", "06:30", "--dry-run")
        self.assertEqual((doc["result"]["outcome"], len(doc["result"]["files"])), ("would_create", 2))
        self.assertEqual(self.recorder.calls, [])
        self.assertFalse(self.systemd_files()[0].exists())
        self.ok("install", "--at", "06:30")
        self.recorder.calls.clear()
        self.assertEqual(self.ok("install", "--at", "06:30", "--dry-run")["result"]["outcome"], "would_update")
        self.assertEqual(self.ok("uninstall", "--dry-run")["result"]["outcome"], "would_remove")
        self.assertTrue(self.systemd_files()[0].exists())
        self.assertEqual(self.recorder.calls, [])

    def test_a_time_that_is_not_hh_mm_fails_before_anything_is_written(self):
        for bad in ("5:00", "24:00", "12:60", "noon"):
            status, doc, _out, _err = self.call("install", "--at", bad)
            self.assertEqual((status, doc["error"]["code"]), (2, "usage"), bad)
        self.assertFalse(self.systemd_files()[0].exists())
        self.assertEqual(self.recorder.calls, [])

    def test_another_system_fails_with_a_message_to_schedule_the_pull_by_hand(self):
        for command in ("install", "uninstall"):
            status, doc, _out, _err = self.call(command, host=self.host_on("win32"))
            self.assertEqual((status, doc["error"]["code"]), (1, "sync_refused"))
            self.assertIn("schedule `skills_sync.py pull` by hand", doc["error"]["message"])

    def test_a_failing_scheduler_command_fails_the_install_but_a_failing_stop_does_not(self):
        self.recorder.fail = ("enable",)
        status, doc, _out, _err = self.call("install", "--at", "06:30")
        self.assertEqual((status, doc["error"]["code"]), (1, "tool_failed"))
        self.assertIn("refused by the stub", doc["error"]["message"])
        self.recorder.fail = ("disable",)
        self.assertEqual(self.ok("uninstall")["result"]["outcome"], "removed")

    def test_uninstall_stops_the_job_and_removes_only_the_files_install_wrote(self):
        self.ok("install", "--at", "06:30")
        other = self.systemd_files()[0].parent / "keep.service"
        other.write_text("x", encoding="utf-8")
        self.recorder.calls.clear()
        doc = self.ok("uninstall")
        self.assertEqual(doc["result"]["outcome"], "removed")
        self.assertEqual(len(doc["result"]["files"]), 2)
        self.assertEqual([call[:3] for call in self.recorder.calls], [["systemctl", "--user", "disable"],
                                                                      ["systemctl", "--user", "daemon-reload"]])
        self.assertTrue(other.exists())
        self.assertFalse(self.systemd_files()[1].exists())
        self.recorder.calls.clear()
        self.assertEqual(self.ok("uninstall")["result"], {"outcome": "unchanged", "kind": "skills_sync_job",
                                                          "files": [], "commands": []})
        self.assertEqual(self.recorder.calls, [])

    def test_uninstall_on_macos_boots_the_job_out_and_removes_the_plist(self):
        host = self.host_on("darwin")
        self.ok("install", "--at", "06:30", host=host)
        self.recorder.calls.clear()
        doc = self.ok("uninstall", host=host)
        self.assertEqual((doc["result"]["outcome"], [call[1] for call in self.recorder.calls]),
                         ("removed", ["bootout"]))

    def test_without_at_the_default_time_is_used(self):
        self.now = datetime(2026, 12, 27, 10, 0, tzinfo=LOCAL)
        self.ok("install")
        self.assertIn("OnCalendar=*-*-* 05:00:00", self.systemd_files()[1].read_text(encoding="utf-8"))

    @staticmethod
    def write_cron(workflow, cron):
        """Write the private fork sync workflow with a daily cron."""
        (workflow / "private-fork-sync.yml").write_text(
            f"on:\n  schedule:\n    - cron: '{cron} * * *'\n", encoding="utf-8")

    def test_the_default_time_follows_the_private_fork_sync(self):
        now = datetime(2026, 12, 27, 10, 0, tzinfo=LOCAL)
        self.assertEqual(schedule.default_time(self.checkout, self.env, now), "05:00")
        workflow = self.checkout / ".github" / "workflows"
        workflow.mkdir(parents=True)
        self.write_cron(workflow, "15 8")
        self.assertEqual(schedule.default_time(self.checkout, self.env, now), "03:45")
        self.write_cron(workflow, "40 4")
        self.assertEqual(schedule.default_time(self.checkout, self.env, now), "00:10")
        self.write_cron(workflow, "40 5")
        self.assertEqual(schedule.default_time(self.checkout, self.env, now), "01:10")

    def test_the_default_time_wraps_past_midnight(self):
        now = datetime(2026, 12, 27, 10, 0, tzinfo=LOCAL)
        workflow = self.checkout / ".github" / "workflows"
        workflow.mkdir(parents=True)
        (workflow / "private-fork-sync.yml").write_text("cron: '45 4 * * *'\n", encoding="utf-8")
        self.assertEqual(schedule.default_time(self.checkout, self.env, now), "00:15")

    def test_a_cron_that_is_not_a_plain_time_is_not_read(self):
        now = datetime(2026, 12, 27, 10, 0, tzinfo=LOCAL)
        workflow = self.checkout / ".github" / "workflows"
        workflow.mkdir(parents=True)
        (workflow / "private-fork-sync.yml").write_text("cron: '*/5 * * * *'\n", encoding="utf-8")
        self.assertEqual(schedule.default_time(self.checkout, self.env, now), "05:00")

    def test_the_default_time_falls_back_to_a_local_runner_plist_or_timer(self):
        now = datetime(2026, 12, 27, 10, 0, tzinfo=LOCAL)
        agents = self.home / "Library" / "LaunchAgents"
        agents.mkdir(parents=True)
        (agents / "x.private-fork-sync.plist").write_bytes(plistlib.dumps({"Label": "x"}))
        (agents / "y.private-fork-sync.plist").write_bytes(b"not a plist")
        self.assertEqual(schedule.default_time(self.checkout, self.env, now), "05:00")
        (agents / "z.private-fork-sync.plist").write_bytes(plistlib.dumps(
            {"StartCalendarInterval": [{"Hour": 23, "Minute": 50}]}))
        self.assertEqual(schedule.default_time(self.checkout, self.env, now), "00:20")
        (agents / "z.private-fork-sync.plist").write_bytes(plistlib.dumps({"StartCalendarInterval": {"Hour": 7}}))
        self.assertEqual(schedule.default_time(self.checkout, self.env, now), "05:00")
        timers = self.home / ".config" / "systemd" / "user"
        timers.mkdir(parents=True)
        (timers / "a-private-fork-sync.timer").write_text("[Timer]\nOnCalendar=*-*-* 02:10:00\n", encoding="utf-8")
        self.assertEqual(schedule.default_time(self.checkout, self.env, now), "02:40")
        (timers / "a-private-fork-sync.timer").write_text("[Timer]\nOnCalendar=weekly\n", encoding="utf-8")
        self.assertEqual(schedule.default_time(self.checkout, self.env, now), "05:00")

    def test_the_home_and_config_folder_come_from_the_environment_or_the_user(self):
        self.assertEqual(schedule.default_time(self.checkout, {"HOME": str(self.tmp)}, START), "05:00")
        with mock.patch.object(Path, "home", return_value=self.tmp):
            self.assertEqual(schedule.default_time(self.checkout, {}, START), "05:00")


class EntryScriptTests(SyncCase):
    """The script file."""

    def test_the_script_runs_the_command_line_and_exits_with_its_status(self):
        out = io.StringIO()
        env = {**os.environ, "HOME": str(self.home), "XDG_CONFIG_HOME": str(self.home / ".config")}
        argv = ["skills_sync.py", "install", "--at", "nine"]
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sys, "argv", argv), \
                mock.patch.object(sys, "stdout", out), self.assertRaises(SystemExit) as stop:
            runpy.run_path(str(SCRIPTS_TOOL / "skills_sync.py"), run_name="__main__")
        self.assertEqual(stop.exception.code, 2)
        self.assertEqual(yaml_subset.loads(out.getvalue())["error"]["code"], "usage")

    def test_importing_the_script_runs_nothing(self):
        found = runpy.run_path(str(SCRIPTS_TOOL / "skills_sync.py"), run_name="skills_sync")
        self.assertTrue(callable(found["main"]))

    def test_main_uses_the_standard_streams_and_the_checkout_of_the_module_when_given_none(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            status = cli.main(["uninstall", "--dry-run"], process=cli_run.Process(self.env, self.tmp))
        self.assertEqual(status, 0)
        self.assertEqual(yaml_subset.loads(out.getvalue())["result"]["outcome"], "unchanged")


if __name__ == "__main__":
    unittest.main()
