"""Tests of the backend seats record and the temporary-agent rows.

Cite docs/specs/file-formats-agent-fleet.md#backend-seats-file and #temp-agents-file, and
docs/specs/backend-capacity.md#seats-with-no-entry (rows with no live seat are pruned on a read, never on a read-only
one; a temporary-agent row matches a seat by both name and pane).
"""

from agent_fleet_lib import envelope

from .budget_support import START
from .backend_support import BackendCase, backend_seats, read_yaml, seat


class SeatRecords(BackendCase):
    """`backend-seats.yaml`."""

    def test_the_files_live_beside_the_budget_records(self):
        folder = self.dir / "state" / "quartermaster"
        self.assertEqual(backend_seats.seats_path(self.env), folder / "backend-seats.yaml")
        self.assertEqual(backend_seats.temp_path(self.env).name, "temp-agents.yaml")

    def test_a_start_is_recorded_and_a_second_start_replaces_it(self):
        backend_seats.record_start(self.env, "alpha", "worker1", "gpu-a", START)
        backend_seats.record_start(self.env, "alpha", "Worker1", "example-cloud", START)
        backend_seats.record_start(self.env, "beta", "worker1", "gpu-a", START)
        rows = read_yaml(backend_seats.seats_path(self.env))["seats"]
        self.assertEqual([(row["fleet"], row["backend"]) for row in rows],
                         [("alpha", "example-cloud"), ("beta", "gpu-a")])
        self.assertEqual(backend_seats.recorded(rows, "alpha", "WORKER1"), "example-cloud")
        self.assertIsNone(backend_seats.recorded(rows, "alpha", "other"))

    def test_a_read_prunes_the_closed_seats_on_disk(self):
        backend_seats.record_start(self.env, "alpha", "worker1", "gpu-a", START)
        backend_seats.record_start(self.env, "alpha", "gone", "gpu-a", START)
        kept = backend_seats.read_seats(self.env, [seat("Worker1")])
        self.assertEqual([row["agent"] for row in kept], ["worker1"])
        self.assertEqual([row["agent"] for row in read_yaml(backend_seats.seats_path(self.env))["seats"]], ["worker1"])

    def test_a_read_only_read_skips_the_closed_seats_and_writes_nothing(self):
        backend_seats.record_start(self.env, "alpha", "gone", "gpu-a", START)
        self.assertEqual(backend_seats.read_seats(self.env, [seat("worker1")], False), [])
        self.assertEqual(len(read_yaml(backend_seats.seats_path(self.env))["seats"]), 1)

    def test_a_missing_file_has_no_rows(self):
        for write in (True, False):
            self.assertEqual(backend_seats.read_seats(self.env, [], write), [])
            self.assertEqual(backend_seats.read_temp(self.env, [], write), [])


class TempRows(BackendCase):
    """`temp-agents.yaml`: a row matches only by name and pane."""

    def write(self, *rows):
        """Write the rows."""
        path = backend_seats.temp_path(self.env)
        path.parent.mkdir(parents=True)
        envelope.save(path, backend_seats.TEMP_SCHEMA, {"agents": list(rows)})

    def test_only_a_row_with_the_same_name_and_pane_is_live(self):
        mine = {"fleet": "alpha", "agent": "temp1", "pane": "p-temp1", "started_at": "2026-12-27T09:00:00-05:00"}
        reused = {**mine, "agent": "temp2", "pane": "p-old"}
        self.write(mine, reused)
        live = [seat("Temp1", "p-temp1"), seat("temp2", "p-new")]
        self.assertEqual(backend_seats.read_temp(self.env, live, False), [mine])
        self.assertEqual(len(read_yaml(backend_seats.temp_path(self.env))["agents"]), 2)
        self.assertEqual(backend_seats.read_temp(self.env, live), [mine])
        self.assertEqual(len(read_yaml(backend_seats.temp_path(self.env))["agents"]), 1)


class SeatValues(BackendCase):
    """A seat is a thread in use only while herdr reports it working."""

    def test_only_working_counts(self):
        self.assertTrue(seat("a", status="working").working)
        self.assertFalse(seat("a", status="idle").working)
        self.assertFalse(seat("a", status="done").working)
