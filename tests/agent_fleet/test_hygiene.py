"""Tests of `repo_hygiene.py` and the repositories it counts.

Cite R-FLEET-028, R-FLEET-033, docs/specs/agent-fleet.md#tooling-placement, docs/specs/meta-repos.md#inventory, and
docs/specs/cli-tolerance.md (the tool's synonyms).
"""

import io
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agent_fleet_lib import yaml_subset

from .budget_support import START
from .support import SCRIPTS_TOOL, Run, load

hygiene_cli = load("hygiene_cli")
hygiene_repos = load("hygiene_repos")


class Git:
    """A fake git: each folder has branch and worktree counts, or a failure."""

    def __init__(self, counts, failing=()):
        self.counts, self.failing, self.calls = counts, set(failing), []

    def __call__(self, argv, _text, _environ):
        self.calls.append(argv)
        folder = Path(argv[2])
        if folder.name in self.failing:
            return 128, ""
        branches, worktrees = self.counts[folder.name]
        if argv[3] == "for-each-ref":
            return 0, "".join(f"refs/heads/b{n}\n" for n in range(branches))
        return 0, "".join(f"worktree /x/{n}\nHEAD abc\n\n" for n in range(worktrees))


class HygieneCase(unittest.TestCase):
    """A work root with declared checkouts and a way to run the tool."""

    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        self.root = Path(tmp).resolve()
        self.env = {"HOME": str(self.root), "XDG_CONFIG_HOME": str(self.root / "cfg"),
                    "AGENT_WORK_ROOT": str(self.root)}
        (self.root / "agents").mkdir()
        for name in ("alpha", "beta"):
            (self.root / "repos" / name / ".git").mkdir(parents=True)
        (self.root / "repos" / "linked").mkdir()
        (self.root / "repos" / "linked" / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
        (self.root / "repos" / "plain").mkdir()
        (self.root / "repos" / "note.txt").write_text("x", encoding="utf-8")
        self.git = Git({"alpha": (3, 1), "beta": (25, 2)})

    def policy(self, text, fleet="qm"):
        """Write a fleet's policy."""
        folder = self.root / "cfg" / "agent-fleet" / "fleets" / fleet
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "policy.yaml").write_text(text, encoding="utf-8")

    def run_tool(self, *argv, git=None):
        """Run the tool against the fake git."""
        process = hygiene_cli.Process(self.env, self.root, lambda: START, io.StringIO(), lambda pane: None,
                                      seams=hygiene_cli.Seams(git or self.git))
        out, err = io.StringIO(), io.StringIO()
        status = hygiene_cli.main(list(argv), out, err, process)
        return Run(status, out.getvalue(), err.getvalue())

    def fails(self, *argv, code, status, **kwargs):
        """Run a call that must give an error record."""
        run = self.run_tool(*argv, **kwargs)
        self.assertEqual((run.error["code"], run.status), (code, status), run.out)
        return run


class Counting(HygieneCase):
    """The counts and the over-cap flag."""

    def test_an_over_cap_repository_is_flagged_and_exits_one_without_an_error_record(self):
        run = self.run_tool()
        self.assertEqual(run.status, 1)
        self.assertNotIn("error", run.doc)
        rows = {row["repository"]: row for row in run.doc["repositories"]}
        self.assertEqual(list(rows), ["alpha", "beta"])
        self.assertEqual((rows["alpha"]["over_cap"], rows["beta"]["over_cap"]), (False, True))
        self.assertEqual((rows["beta"]["branches"], rows["beta"]["worktrees"], rows["beta"]["branch_cap"]), (25, 2, 20))
        self.assertEqual(run.doc["summary"]["counts"], {"repositories": 2, "over_cap": 1})

    def test_a_unit_that_starts_elsewhere_finds_the_work_root_from_the_policys_work_area(self):
        home = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, home)
        env = {key: value for key, value in self.env.items() if key != "AGENT_WORK_ROOT"}
        self.policy(f"captains:\n  - name: captain\n    work_area: {self.root}\n")
        process = hygiene_cli.Process(env, home, lambda: START, io.StringIO(), lambda pane: None,
                                      seams=hygiene_cli.Seams(self.git))
        out = io.StringIO()
        status = hygiene_cli.main(["--fleet", "qm"], out, io.StringIO(), process)
        self.assertEqual(status, 1, out.getvalue())
        self.assertEqual([row["repository"] for row in yaml_subset.loads(out.getvalue())["repositories"]],
                         ["alpha", "beta"])

    def test_the_fleet_counter_loops_over_each_distinct_work_area_and_every_row_names_its_area(self):
        other = self.root / "other"
        for name in ("alpha", "gamma"):
            (other / "repos" / name / ".git").mkdir(parents=True)
        (other / "agents").mkdir()
        self.git = Git({"alpha": (3, 1), "beta": (25, 2), "gamma": (1, 1)})
        self.policy(f"captains:\n  - name: one\n    work_area: {self.root}\n  - name: two\n    work_area: {other}\n"
                    f"  - name: three\n    work_area: {self.root}\n")
        env = {key: value for key, value in self.env.items() if key != "AGENT_WORK_ROOT"}
        process = hygiene_cli.Process(env, Path(tempfile.gettempdir()), lambda: START, io.StringIO(),
                                      lambda pane: None, seams=hygiene_cli.Seams(self.git))
        out = io.StringIO()
        hygiene_cli.main(["--fleet", "qm"], out, io.StringIO(), process)
        rows = yaml_subset.loads(out.getvalue())["repositories"]
        self.assertEqual([(row["work_area"], row["repository"]) for row in rows],
                         [(str(self.root), "alpha"), (str(self.root), "beta"), (str(other), "alpha"),
                          (str(other), "gamma")])

    def test_without_a_fleet_the_rows_name_the_work_root_as_their_area(self):
        rows = self.run_tool().doc["repositories"]
        self.assertEqual({row["work_area"] for row in rows}, {str(self.root)})

    def test_worktrees_over_their_cap_flag_too_and_the_cap_itself_is_not_over(self):
        self.git = Git({"alpha": (20, 21), "beta": (20, 20)})
        rows = self.run_tool("--branch-cap", "20", "--worktree-cap", "20").doc["repositories"]
        self.assertEqual([row["over_cap"] for row in rows], [True, False])

    def test_all_within_caps_exits_zero(self):
        self.git = Git({"alpha": (1, 1), "beta": (1, 1)})
        run = self.run_tool()
        self.assertEqual((run.status, [row["over_cap"] for row in run.doc["repositories"]]), (0, [False, False]))

    def test_no_declared_repository_is_an_empty_list(self):
        shutil.rmtree(self.root / "repos")
        self.assertEqual(self.run_tool().doc["repositories"], [])

    def test_the_synonyms_set_the_caps_and_the_result_file(self):
        result = self.root / "hygiene.yaml"
        run = self.run_tool("--max-branches", "30", "--max-worktrees", "1", "--output", str(result))
        rows = run.doc["repositories"]
        self.assertEqual([(row["branch_cap"], row["worktree_cap"], row["over_cap"]) for row in rows],
                         [(30, 1, False), (30, 1, True)])
        stored = yaml_subset.loads(result.read_text(encoding="utf-8"))
        self.assertEqual((stored["schema"], stored["kind"], stored["generated_at"]),
                         (1, "agent-fleet-hygiene", run.doc["generated_at"]))
        self.assertEqual(stored["repositories"], rows)
        self.assertNotIn("summary", stored)
        self.assertTrue(all(call[:3] == ["git", "-C", call[2]] for call in self.git.calls))

    def test_a_failing_count_is_an_error_record_and_writes_no_result(self):
        result = self.root / "hygiene.yaml"
        self.fails("--result", str(result), code="count_failed", status=1, git=Git(self.git.counts, ["beta"]))
        self.assertFalse(result.exists())

    def test_it_changes_nothing_under_the_work_root(self):
        before = sorted(self.root.rglob("*"))
        self.run_tool()
        self.assertEqual(sorted(self.root.rglob("*")), before)


class Caps(HygieneCase):
    """Where the caps come from."""

    def test_a_fleet_policy_sets_the_caps_and_a_switch_wins(self):
        self.policy("quartermaster:\n  hygiene:\n    branch_cap: 30\n    worktree_cap: 1\n")
        rows = self.run_tool("--fleet", "qm").doc["repositories"]
        self.assertEqual([(row["branch_cap"], row["worktree_cap"], row["over_cap"]) for row in rows],
                         [(30, 1, False), (30, 1, True)])
        rows = self.run_tool("--fleet-name", "qm", "--branch-cap", "2").doc["repositories"]
        self.assertEqual([(row["branch_cap"], row["worktree_cap"]) for row in rows], [(2, 1), (2, 1)])

    def test_a_fleet_without_a_policy_or_hygiene_keys_uses_the_defaults(self):
        self.assertEqual(self.run_tool("--fleet", "qm").doc["repositories"][0]["branch_cap"], 20)
        self.policy("quartermaster: 3\n")
        self.assertEqual(self.run_tool("--fleet", "qm").doc["repositories"][0]["branch_cap"], 20)
        self.policy("quartermaster:\n  hygiene: 3\n")
        self.assertEqual(self.run_tool("--fleet", "qm").doc["repositories"][0]["worktree_cap"], 20)
        self.policy("- 1\n")
        self.assertEqual(self.run_tool("--fleet", "qm").doc["repositories"][0]["worktree_cap"], 20)

    def test_a_bad_cap_or_an_unreadable_policy_is_an_integrity_failure(self):
        self.policy("quartermaster:\n  hygiene:\n    branch_cap: many\n")
        self.fails("--fleet", "qm", code="config_invalid", status=16)
        self.policy("quartermaster:\n  hygiene:\n    worktree_cap: true\n")
        self.fails("--fleet", "qm", code="config_invalid", status=16)
        self.policy("a: [\n")
        self.fails("--fleet", "qm", code="config_invalid", status=16)
        self.fails("--branch-cap", "0", code="config_invalid", status=16)

    def test_a_policy_that_is_a_folder_is_unreadable(self):
        self.policy("")
        (self.root / "cfg" / "agent-fleet" / "fleets" / "qm" / "policy.yaml").unlink()
        (self.root / "cfg" / "agent-fleet" / "fleets" / "qm" / "policy.yaml").mkdir()
        self.fails("--fleet", "qm", code="config_invalid", status=16)


class Meta(HygieneCase):
    """A work root whose configuration has a `meta` block."""

    def setUp(self):
        super().setUp()
        shutil.rmtree(self.root / "repos")
        (self.root / "agents" / "fleet-config.yaml").write_text(
            "schema: 1\nkind: agent-fleet-config\nmeta:\n  path: meta\n", encoding="utf-8")
        (self.root / "meta" / "kid" / "sub").mkdir(parents=True)
        (self.root / "meta" / "kid" / ".git").write_text("gitdir: ../.git/modules/kid\n", encoding="utf-8")
        (self.root / "meta" / ".gitmodules").write_text(
            '[submodule "kid"]\n\tpath = kid\n\turl = x\n[submodule "other"]\n\tpath = other\n', encoding="utf-8")
        self.git = Git({"kid": (2, 3), "other": (1, 1)})

    def test_the_children_of_the_inventory_are_counted_even_when_their_git_is_a_file(self):
        (self.root / "meta" / "other" / ".git").mkdir(parents=True)
        rows = self.run_tool().doc["repositories"]
        self.assertEqual([(row["repository"], row["worktrees"]) for row in rows], [("kid", 3), ("other", 1)])

    def test_a_child_that_is_not_initialized_is_a_failed_count_with_a_pointer_to_sync(self):
        run = self.fails(code="count_failed", status=1)
        self.assertIn("sync", run.error["message"])
        self.assertEqual(run.error["remedies"][0]["command"], ["just", "sync"])

    def test_an_unreadable_gitmodules_is_an_integrity_failure(self):
        (self.root / "meta" / ".gitmodules").unlink()
        self.fails(code="config_invalid", status=16)

    def test_two_children_with_one_name_are_an_integrity_failure(self):
        twins = "[submodule a]\n\tpath = x/kid\n\tpath = y/kid\n"
        (self.root / "meta" / ".gitmodules").write_text(twins, encoding="utf-8")
        self.fails(code="config_invalid", status=16)


class RealGit(HygieneCase):
    """The default runner reads a real repository."""

    def test_branches_and_worktrees_are_counted_from_git_itself(self):
        folder = self.root / "repos" / "real"
        folder.mkdir()
        commit = ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"]
        steps = [["init", "-q", "-b", "main"], commit, ["branch", "extra"],
                 ["worktree", "add", "-q", str(self.root / "wt"), "-b", "third"]]
        for step in steps:
            subprocess.run(["git", "-C", str(folder), *step], check=True, capture_output=True)
        process = hygiene_cli.Process(self.env, self.root, lambda: START, io.StringIO(), lambda pane: None)
        out = io.StringIO()
        shutil.rmtree(self.root / "repos" / "alpha")
        shutil.rmtree(self.root / "repos" / "beta")
        self.assertEqual(hygiene_cli.main([], out, io.StringIO(), process), 0)
        row = yaml_subset.loads(out.getvalue())["repositories"][0]
        self.assertEqual((row["repository"], row["branches"], row["worktrees"]), ("real", 3, 2))


class Script(HygieneCase):
    """The tool runs as a script."""

    def test_the_tool_runs_as_a_script(self):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["repo_hygiene.py", "--help"]), mock.patch.object(sys, "stdout", out):
            with self.assertRaises(SystemExit) as caught:
                runpy.run_path(str(SCRIPTS_TOOL / "repo_hygiene.py"), run_name="__main__")
        self.assertEqual(caught.exception.code, 0)
        self.assertIn("branch", out.getvalue())
        self.assertIn("main", runpy.run_path(str(SCRIPTS_TOOL / "repo_hygiene.py")))
