"""The evergreen pool: which tasks are unstarted pool units, how the board is counted, and the low-pool warning.

Cites R-FLEET-062, OQ-17g and docs/specs/agent-fleet.md#fleet-monitor-daemon.
"""

from pathlib import Path

from agent_fleet_lib import yaml_subset

from .daemon_support import DaemonCase, FakeBoard, daemon_ports, sent
from .support import load

pool_tasks, pool_board, board_source = load("pool_tasks"), load("pool_board"), load("board_source")


def unit(status="pending", assignee=None, tags=("pool",), **more):
    """Return a board task."""
    task = {"id": "t", "status": status, "tags": list(tags) if tags is not None else None, **more}
    if assignee:
        task["assignee"] = assignee
    return task


class UnitTests(DaemonCase):
    """What counts as an unstarted pool unit."""

    def test_a_pending_unassigned_pool_task_counts(self):
        self.assertTrue(pool_tasks.is_unstarted(unit()))

    def test_every_other_task_does_not(self):
        cases = {"assigned": unit(assignee="worker"), "started": unit("in_progress"), "paused": unit("blocked"),
                 "closed": unit("done"), "not a pool task": unit(tags=["notional"]), "no tags": unit(tags=None),
                 "malformed tags": unit(tags="pool"), "tag that is not a string": {**unit(), "tags": ["pool", 3]},
                 "unknown status": unit("sleeping")}
        for name, task in cases.items():
            with self.subTest(name):
                self.assertFalse(pool_tasks.is_unstarted(task))


class BoardTests(DaemonCase):
    """The real pool port."""

    def setUp(self):
        super().setUp()
        self.board_file = self.dir / "board.yaml"
        self.answers, self.calls = [], []
        source = board_source.TodosBoard(Path("/skills/task-management/scripts/todos.py"), self.board_file, self.env,
                                         self.execute, pool_board.PENDING)
        self.pool = pool_board.TodosPool(source)

    def execute(self, argv, text, environ):
        """Answer with the next canned list."""
        self.calls.append((argv, text, environ))
        return self.answers.pop(0)

    @staticmethod
    def listing(*items):
        """Return a successful `todos.py list` answer."""
        return 0, yaml_subset.dumps({"items": list(items)})

    def test_the_unstarted_pool_units_are_counted_from_the_pending_tasks(self):
        self.answers.append(self.listing(unit(), unit(assignee="w"), unit(tags=["x"]), unit(), "junk"))
        self.assertEqual(self.pool.unstarted(), 2)
        argv = ["list", "--file", str(self.board_file), "--status", "pending", "--all"]
        self.assertEqual(self.calls[0][0][2:], argv)

    def test_the_units_of_every_captains_board_are_counted_once_each(self):
        source = board_source.TodosBoard(Path("/t.py"), self.board_file, self.env, self.execute, pool_board.PENDING)
        pool = pool_board.TodosPool(source, [Path("/a/b.yaml"), Path("/c/b.yaml"), Path("/a/b.yaml")])
        self.answers += [self.listing(unit()), self.listing(unit(), unit())]
        self.assertEqual(pool.unstarted(), 3)
        self.assertEqual([call[0][4] for call in self.calls], ["/a/b.yaml", "/c/b.yaml"])

    def test_a_board_that_does_not_read_is_counted_from_the_last_good_copy(self):
        self.pool.board.copy.parent.mkdir(parents=True)
        self.pool.board.copy.write_text("todos: []\n", encoding="utf-8")
        self.answers += [(1, "error: {code: file_invalid}\n"), self.listing(unit())]
        self.assertEqual(self.pool.unstarted(), 1)
        self.assertEqual(self.calls[1][0][4], str(self.pool.board.copy))

    def test_a_board_with_no_copy_is_unreadable(self):
        for answer in ((1, "error: {code: file_invalid}\n"), (0, "{{ no"), (0, "items: nope\n"), (0, "- a\n")):
            with self.subTest(answer=answer):
                self.answers[:] = [answer]
                with self.assertRaises(daemon_ports.BoardUnreadable):
                    self.pool.unstarted()


class FakePool:
    """Counts what a test sets, or fails."""

    def __init__(self, count):
        self.count = count

    def unstarted(self):
        """Return the count, or raise it when it is an exception."""
        if isinstance(self.count, Exception):
            raise self.count
        return self.count


class DaemonPoolTests(DaemonCase):
    """The warning in the tick."""

    def test_a_pool_below_the_minimum_is_a_warning_in_the_entry_and_a_line_in_the_wake(self):
        self.pool = FakePool(2)
        self.run_tick(sent())
        warning = {"code": "pool_low", "count": 2, "limit": 3}
        self.assertEqual(self.entries()[0]["warnings"], [warning])
        self.assertIn(" | pool_low count=2 limit=3", self.sender.bodies[0].text)

    def test_the_warning_is_not_a_reason_to_wake(self):
        self.pool = FakePool(0)
        self.board = FakeBoard({})
        self.run_tick()
        entry = self.entries()[0]
        self.assertEqual((entry["decision"], entry["reason"]["code"]), ("skip", "no_reason"))
        self.assertEqual(entry["warnings"][0]["code"], "pool_low")

    def test_a_pool_at_the_minimum_or_with_no_port_or_an_unreadable_board_says_nothing(self):
        for pool in (FakePool(3), None, FakePool(daemon_ports.BoardUnreadable("b"))):
            with self.subTest(pool=pool):
                self.pool = pool
                self.run_tick(sent())
                self.assertNotIn("warnings", self.entries()[-1])
