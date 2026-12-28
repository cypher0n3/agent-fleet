"""The seat watcher: new seats, refreshes, gone seats and their reasons, the miss count, the stream, degraded states.

Cites R-FLEET-032, R-FLEET-041, R-FLEET-034, R-STATE-012, R-STATE-040, and docs/specs/agent-fleet.md#tooling-placement.
"""

import re
from types import SimpleNamespace

from agent_fleet_lib import yaml_subset

from .daemon_support import daemon_ports
from .event_support import START
from .seat_support import CAPTAIN, FLEET, WORKSPACE, FakeStream, SeatCase, row, seat_ports, seat_watch

KEY = f"worker1@{FLEET}"
EVENT_PANE = {"event": "pane_closed", "data": {"type": "pane_closed", "pane_id": "w1:p2", "workspace_id": "w1"}}


def event(kind, **data):
    """Return an event as herdr's socket sends it."""
    return {"event": kind, "data": {"type": kind, "pane_id": "w1:p2", "workspace_id": WORKSPACE, **data}}


class NewSeatTests(SeatCase):
    """A seat that appears in the listing."""

    def test_a_new_seat_goes_on_its_captains_list_in_the_state_file_and_the_event_log(self):
        self.herdr.listings = [[row("Worker1", status="working")]]
        counts = self.run_lease()
        self.assertEqual(self.lists.entries, {CAPTAIN: ["worker1"]})
        self.assertEqual(self.seats(), {KEY: {"state": "working", "tui": "claude"}})
        self.assertEqual(self.changes()[0], ("seat_new", KEY, {"agent": KEY, "pane": "w1:p2"}, None))
        self.assertEqual((counts["seats_new"], counts["seats_gone"], counts["seats"]), (1, 0, 1))

    def test_a_seat_already_on_the_list_is_not_added_again(self):
        self.lists.entries = {CAPTAIN: ["worker1"]}
        self.herdr.listings = [[row("worker1")]]
        self.run_lease()
        self.assertEqual(self.lists.calls, [])
        self.assertEqual(self.names(), ["seat_new"])

    def test_a_captain_and_a_seat_outside_every_worker_workspace_are_not_watched(self):
        self.herdr.listings = [[row("Captain"), row("elsewhere", workspace="w9"), row("worker1", pane="w1:p3")]]
        self.run_lease()
        self.assertEqual(list(self.seats()), [KEY])

    def test_a_pane_herdr_cannot_name_is_watched_by_its_pane(self):
        self.herdr.listings = [[row(None, pane="w1:p4"), {"workspace_id": WORKSPACE}]]
        self.run_lease()
        self.assertEqual(self.lists.entries, {CAPTAIN: ["pane:w1:p4"]})
        self.assertEqual(self.changes()[-1][2], {"pane": "w1:p4"})
        self.assertEqual(list(self.seats()), [f"pane:w1:p4@{FLEET}"])

    def test_a_name_that_is_no_address_still_names_the_seat_but_not_the_agent_field(self):
        self.herdr.listings = [[row("my agent")]]
        self.run_lease()
        self.assertEqual(self.changes()[-1][1:3], (f"my agent@{FLEET}", {"pane": "w1:p2"}))

    def test_a_failed_add_leaves_no_record_is_logged_once_and_is_tried_again(self):
        self.herdr.listings = [[row("worker1")]]
        self.lists.add_error = "locked"
        self.run_lease(lease_seconds=60)
        self.assertEqual(self.seats(), {})
        failures = [line for line in self.lines if "list add failed" in line]
        self.assertEqual(len(failures), 1)
        self.assertIn("{component: seat-watch, event: seat_new, seat: worker1, message: 'list add failed: locked'}",
                      failures[0])
        self.assertGreater(len(self.lists.calls), 1)
        self.lists.add_error = None
        self.run_lease()
        self.assertEqual(list(self.seats()), [KEY])


class UnadmittedTests(SeatCase):
    """A seat that is not yet on its list is not yet a seat of the watcher."""

    def test_a_release_of_a_seat_that_could_not_be_added_is_ignored(self):
        self.herdr.listings = [[row("worker1")]]
        self.lists.add_error = "locked"
        self.stream(event("pane_agent_detected", released=True), EVENT_PANE)
        counts = self.run_lease(lease_seconds=30)
        self.assertEqual((counts["seats_gone"], self.events_written), (0, []))


class RefreshTests(SeatCase):
    """A seat that stays in the listing."""

    def test_the_record_follows_the_herdr_status(self):
        self.herdr.listings = [[row("worker1", status="working")], [row("worker1", status="blocked")],
                               [row("worker1", status="strange", agent="pi")]]
        self.run_lease(lease_seconds=25)
        self.assertEqual(self.seats()[KEY], {"state": "unknown", "unknown_cause": "unclassified",
                                             "herdr_status": "strange", "tui": "pi"})
        self.assertEqual(self.names().count("seat_new"), 1)

    def test_a_blocked_seat_keeps_its_cause_and_a_cause_that_ends_is_removed(self):
        self.herdr.listings = [[row("worker1", status="blocked")], [row("worker1", status="done")]]
        self.run_lease(lease_seconds=5)
        self.assertEqual(self.seats()[KEY], {"state": "blocked", "blocked_cause": "dialog", "tui": "claude"})
        self.run_lease(lease_seconds=5)
        self.assertEqual(self.seats()[KEY], {"state": "ready", "tui": "claude"})

    def test_an_unchanged_record_is_not_written_again(self):
        self.herdr.listings = [[row("worker1")]]
        self.run_lease(lease_seconds=5)
        before = self.stored()["meta"]["updated"]
        self.tick(seconds=30)
        self.run_lease(lease_seconds=5)
        self.assertEqual(self.stored()["meta"]["updated"], before)

    def test_the_fields_the_daemon_owns_are_left_as_they_are(self):
        self.herdr.listings = [[row("worker1", status="working")]]
        self.seed_seat(KEY, pane="w1:p2", output_hash="ab", since=self.stamp(), watch={"state": "watched", "misses": 0})
        since = self.stamp()
        self.run_lease(lease_seconds=5)
        self.assertEqual(self.seats()[KEY], {"state": "working", "tui": "claude", "pane": "w1:p2", "output_hash": "ab",
                                             "since": since, "watch": {"state": "watched", "misses": 0}})


class GoneByEventTests(SeatCase):
    """A seat that herdr reports closed, exited, in a closed workspace, or released."""

    def lease_with(self, *items, after=(), **timing):
        """Run a lease with a stream that serves the items after the first listing; `after` is what herdr then lists."""
        self.herdr.listings = [[row("worker1"), row("worker2", pane="w1:p3")], list(after)]
        self.stream(*items)
        return self.run_lease(**{"lease_seconds": 100, **timing})

    def gone(self):
        """Return the seat_gone events as (subject, data, detail)."""
        return [item[1:] for item in self.events_written if item[0] == "seat_gone"]

    def test_a_closed_pane_is_gone_with_the_reason_closed(self):
        self.lease_with(EVENT_PANE, after=[row("worker2", pane="w1:p3")])
        self.assertEqual(self.gone(), [(KEY, {"agent": KEY, "pane": "w1:p2", "reason": "closed"}, None)])
        self.assertEqual(self.lists.entries, {CAPTAIN: ["worker2"]})
        self.assertEqual(list(self.seats()), [f"worker2@{FLEET}"])
        self.assertIn("{component: seat-watch, event: seat_gone, seat: worker1, pane: 'w1:p2', reason: closed}",
                      self.lines)

    def test_an_exited_pane_is_gone_with_the_reason_exited(self):
        self.lease_with(event("pane_exited", pane_id="w1:p3"), after=[row("worker1")])
        self.assertEqual([item[1]["reason"] for item in self.gone()], ["exited"])
        self.assertEqual(list(self.seats()), [KEY])

    def test_a_closed_workspace_takes_every_seat_in_it(self):
        self.lease_with({"event": "workspace_closed", "data": {"type": "workspace_closed", "workspace_id": "w1"}})
        self.assertEqual([item[1]["reason"] for item in self.gone()], ["closed"] * 2)
        self.assertEqual((self.seats(), self.lists.entries), ({}, {CAPTAIN: []}))

    def test_a_pane_that_is_not_a_seat_is_ignored(self):
        self.lease_with(event("pane_closed", pane_id="w9:p1"), {"event": "pane_closed"}, {"data": "odd"},
                        after=[row("worker1"), row("worker2", pane="w1:p3")], lease_seconds=30)
        self.assertEqual(self.gone(), [])

    def test_any_other_event_reads_the_listing_again(self):
        self.herdr.listings = [[row("worker1")], [row("worker1"), row("worker2", pane="w1:p3")]]
        self.stream({"event": "pane_created", "data": {"pane": {"pane_id": "w1:p3"}}})
        self.run_lease(lease_seconds=30)
        self.assertEqual(self.names().count("seat_new"), 2)

    def test_an_agent_detected_event_that_releases_nothing_reads_the_listing_again(self):
        self.lease_with(event("pane_agent_detected", released=False), lease_seconds=30,
                        after=[row("worker1"), row("worker2", pane="w1:p3")])
        self.assertEqual((self.herdr.listed, self.gone()), (2, []))

    def test_an_event_read_does_not_count_a_miss(self):
        self.herdr.listings = [[row("worker1")], []]
        self.stream(*[{"event": "pane_created", "data": {}}] * 4)
        self.run_lease(lease_seconds=30)
        self.assertEqual(self.names().count("seat_gone"), 0)
        self.assertEqual(list(self.seats()), [KEY])


class ReleasedTests(SeatCase):
    """A seat whose agent herdr released."""

    def release(self, *later, final="idle", listings=None, **timing):
        """Run a lease in which worker1 is released after the first listing."""
        self.herdr.listings = listings or [[row("worker1", status="working")], []]
        self.stream(event("pane_agent_detected", released=True, final_status=final), *later)
        return self.run_lease(**timing)

    def test_a_released_seat_is_reported_gone_and_stays_on_its_list_and_in_its_record(self):
        self.herdr.pane_ids = {"w1:p2"}
        self.release(lease_seconds=200)
        self.assertEqual(self.changes()[-1], ("seat_gone", KEY, {"agent": KEY, "pane": "w1:p2", "reason": "released"},
                                              "final_status: idle"))
        self.assertEqual(self.seats()[KEY], {"state": "unknown", "unknown_cause": "pane_without_agent",
                                             "tui": "claude"})
        self.assertEqual(self.lists.entries, {CAPTAIN: ["worker1"]})
        self.assertEqual(self.names().count("seat_gone"), 1)

    def test_a_release_without_a_final_status_names_only_the_reason(self):
        self.herdr.pane_ids = {"w1:p2"}
        self.release(final=None, lease_seconds=100)
        self.assertEqual(self.changes()[-1][2]["reason"], "released")

    def test_the_pane_vanishing_forgets_the_seat(self):
        self.release(lease_seconds=200)
        self.assertEqual(self.names(), ["seat_new", "seat_gone", "seat_gone"])
        self.assertEqual(self.changes()[-1][2]["reason"], "pane_vanished")
        self.assertEqual((self.seats(), self.lists.entries), ({}, {CAPTAIN: []}))

    def test_a_seat_that_herdr_lists_again_is_a_live_seat_again(self):
        self.herdr.pane_ids = {"w1:p2"}
        self.release(listings=[[row("worker1")], [], [row("worker1", status="working")]], lease_seconds=200)
        self.assertEqual(self.seats()[KEY]["state"], "working")
        self.assertEqual(self.names().count("seat_gone"), 1)

    def test_a_release_of_an_unknown_pane_or_an_already_released_seat_is_ignored(self):
        self.herdr.pane_ids = {"w1:p2"}
        self.release(event("pane_agent_detected", released=True, pane_id="w9:p9"),
                     event("pane_agent_detected", released=True), lease_seconds=100)
        self.assertEqual(self.names().count("seat_gone"), 1)

    def test_a_released_seat_is_found_again_by_the_next_lease_from_its_record(self):
        self.herdr.pane_ids = {"w1:p2"}
        self.release(lease_seconds=100)
        monitor_pane = {"pane": "w1:p2"}
        self.seed_seat(KEY, state="unknown", unknown_cause="pane_without_agent", **monitor_pane)
        self.herdr = type(self.herdr)([[]], panes={"w1:p2"}, streams=[FakeStream(self.clock)])
        self.events_written.clear()
        self.run_lease(lease_seconds=100)
        self.assertEqual(self.events_written, [])
        self.assertEqual(list(self.seats()), [KEY])
        self.herdr.pane_ids = set()
        self.herdr.streams.append(FakeStream(self.clock))
        self.run_lease(lease_seconds=100)
        self.assertEqual(self.names(), ["seat_gone"])

    def test_herdr_failing_to_list_the_panes_is_herdr_unreachable_and_keeps_the_seat(self):
        self.herdr.pane_error = daemon_ports.HerdrDown("no socket")
        self.release(lease_seconds=100)
        self.assertEqual(list(self.degraded()), ["seat-watch.herdr_unreachable"])
        self.assertEqual(list(self.seats()), [KEY])


class MissTests(SeatCase):
    """A seat that only the listing lost."""

    def test_a_seat_missing_from_three_listings_in_a_row_is_gone(self):
        self.herdr.listings = [[row("worker1")], [], [], []]
        self.run_lease(lease_seconds=60)
        self.assertEqual(self.changes()[-1], ("seat_gone", KEY, {"agent": KEY, "pane": "w1:p2", "reason": "missing"},
                                              None))
        self.assertEqual((self.seats(), self.lists.entries), ({}, {CAPTAIN: []}))

    def test_two_misses_and_a_return_start_the_count_again(self):
        self.herdr.listings = [[row("worker1")], [], [], [row("worker1")], [], []]
        self.run_lease(lease_seconds=55)
        self.assertEqual(list(self.seats()), [KEY])
        self.assertEqual(self.names().count("seat_gone"), 0)

    def test_the_count_is_the_policys_miss_ticks(self):
        self.scope = seat_watch.Scope({WORKSPACE: CAPTAIN}, (CAPTAIN,), 1)
        self.herdr.listings = [[row("worker1")], []]
        self.run_lease(lease_seconds=20)
        self.assertEqual(self.names().count("seat_gone"), 1)

    def test_a_seat_stored_by_an_earlier_lease_that_herdr_no_longer_lists_is_counted_too(self):
        self.seed_seat(KEY)
        self.lists.entries = {CAPTAIN: ["worker1"]}
        self.run_lease(lease_seconds=60)
        self.assertEqual(self.changes()[-1], ("seat_gone", KEY, {"agent": KEY, "reason": "missing"}, None))
        self.assertEqual(self.lists.entries, {CAPTAIN: []})

    def test_a_gone_seat_that_is_on_no_list_is_removed_without_a_list_edit(self):
        self.seed_seat(KEY)
        self.run_lease(lease_seconds=60)
        self.assertEqual(self.lists.calls, [])
        self.assertEqual(self.seats(), {})

    def test_a_failed_removal_keeps_the_record_logs_once_and_is_tried_again(self):
        self.seed_seat(KEY)
        self.lists.entries = {CAPTAIN: ["worker1"]}
        self.lists.remove_error = "locked"
        self.run_lease(lease_seconds=100)
        self.assertEqual(list(self.seats()), [KEY])
        self.assertEqual(len([line for line in self.lines if "list remove failed" in line]), 1)
        self.assertGreater(len(self.lists.calls), 1)
        self.lists.remove_error = None
        self.run_lease(lease_seconds=60)
        self.assertEqual(self.seats(), {})


class StreamTests(SeatCase):
    """The event stream and the polling that stands in for it."""

    def test_while_subscribed_the_listing_is_read_every_resync_interval(self):
        stream = self.stream()
        self.run_lease()
        self.assertEqual((self.herdr.listed, stream.waits, stream.closed), (5, [60.0] * 5, True))

    def test_without_a_stream_the_listing_is_read_every_poll_interval_and_the_subscription_retried_with_backoff(self):
        self.run_lease()
        self.assertEqual((self.herdr.listed, self.herdr.subscribed), (30, 5))
        self.assertEqual(self.degraded()["seat-watch.seat_watch_stream_dropped"]["detail"], "no socket")
        self.assertEqual(self.names(), [])
        self.assertEqual([item[0] for item in self.events_written], ["degraded"])
        self.assertEqual(self.events_written[0][2],
                         {"component": "seat-watch", "condition": "seat_watch_stream_dropped"})

    def test_a_subscription_that_works_again_ends_the_condition_and_reads_the_listing(self):
        self.herdr.listings = [[row("worker1")], [row("worker1"), row("worker2", pane="w1:p3")]]
        self.herdr.streams = [seat_ports.StreamDown("no socket")]
        self.stream()
        self.run_lease(lease_seconds=100)
        self.assertEqual([item[0] for item in self.events_written], ["degraded", "seat_new", "recovered", "seat_new"])
        self.assertEqual(self.degraded(), {})
        self.assertEqual(self.events_written[2], ("recovered", "seat-watch",
                                                  {"component": "seat-watch", "condition": "seat_watch_stream_dropped"},
                                                  None))

    def test_a_stream_that_fails_is_closed_and_polled_instead(self):
        stream = self.stream(seat_ports.StreamDown("closed"))
        self.run_lease(lease_seconds=60)
        self.assertTrue(stream.closed)
        self.assertEqual(self.degraded()["seat-watch.seat_watch_stream_dropped"]["detail"], "closed")
        self.assertGreater(self.herdr.listed, 5)

    def test_a_condition_that_is_already_active_writes_nothing_again(self):
        self.run_lease(lease_seconds=20)
        self.run_lease(lease_seconds=20)
        self.assertEqual([item[0] for item in self.events_written], ["degraded"])


class UnreachableTests(SeatCase):
    """Herdr that cannot be reached."""

    def test_the_last_known_seats_are_kept_and_the_return_is_reported_once(self):
        down = daemon_ports.HerdrDown("no herdr")
        self.herdr.listings = [[row("worker1")], down, down, down, down, down, down, [row("worker1")]]
        self.stream()
        self.run_lease(lease_seconds=200)
        self.assertEqual([item[0] for item in self.events_written], ["seat_new", "degraded", "recovered"])
        self.assertEqual(self.events_written[1][2], {"component": "seat-watch", "condition": "herdr_unreachable"})
        self.assertEqual(self.degraded(), {})
        self.assertEqual(list(self.seats()), [KEY])

    def test_the_first_listing_failing_starts_the_state_file(self):
        self.herdr.listings = [daemon_ports.HerdrDown("no herdr")]
        self.stream()
        self.run_lease(lease_seconds=30)
        self.assertEqual(self.degraded()["seat-watch.herdr_unreachable"]["detail"], "no herdr")
        self.assertEqual(self.herdr.listed, 3)

    def test_a_failed_read_for_an_event_is_tried_again_at_the_next_poll(self):
        self.herdr.listings = [daemon_ports.HerdrDown("no herdr")]
        self.stream({"event": "pane_created", "data": {}})
        self.run_lease(lease_seconds=30)
        self.assertEqual([item[0] for item in self.events_written].count("degraded"), 1)


class RecordTests(SeatCase):
    """What the watcher writes beside the seats: the event log, the log lines, and the lease."""

    def test_an_event_log_that_cannot_be_written_is_a_log_line_and_the_watch_goes_on(self):
        self.event_error = OSError("disk full")
        self.herdr.listings = [[row("worker1")]]
        self.run_lease(lease_seconds=20)
        self.assertEqual(list(self.seats()), [KEY])
        self.assertTrue(any("event log not written" in line and "disk full" in line for line in self.lines))

    def test_each_start_and_end_of_a_condition_is_a_log_line(self):
        self.run_lease(lease_seconds=20)
        self.assertEqual(self.lines[:3], [
            "{component: seat-watch, event: lease_start, lease_seconds: '20'}",
            "{component: seat-watch, event: stream_down, message: no socket}",
            self.lines[2]])
        self.assertIn("event: lease_end", self.lines[-1])

    def test_a_ready_seat_whose_screen_shows_its_kinds_blocked_pattern_is_blocked(self):
        self.kinds = lambda tui: SimpleNamespace(blocked=re.compile("Allow\\?") if tui == "claude" else None)
        self.herdr.listings = [[row("worker1", status="idle"), row("worker2", pane="w1:p3", agent="other")]]
        self.herdr.screens = {"w1:p2": "Allow?"}
        self.run_lease(lease_seconds=20)
        found = {key: item["state"] for key, item in self.seats().items()}
        self.assertEqual(found, {KEY: "blocked", "worker2@demo": "ready"})
        self.assertEqual(self.seats()[KEY]["blocked_cause"], "screen_pattern")

    def test_a_screen_that_cannot_be_read_leaves_the_state_as_herdr_gave_it(self):
        self.kinds = lambda tui: SimpleNamespace(blocked=re.compile("Allow"))
        self.herdr.listings = [[row("worker1", status="idle")]]
        self.run_lease(lease_seconds=20)
        self.assertEqual(self.seats()[KEY]["state"], "ready")

    def test_only_closed_service_events_can_be_logged(self):
        with self.assertRaises(ValueError):
            self.watcher().log("tick")

    def test_a_service_line_is_one_flow_mapping_that_reads_back(self):
        fields = {"component": "seat-watch", "error": "a: b\nc", "pane": "w1:p2", "count": 3}
        line = seat_watch.service_line(fields)
        self.assertNotIn("\n", line)
        self.assertEqual(yaml_subset.loads("line: " + line)["line"], {**fields, "count": "3"})

    def test_the_lease_ends_at_its_length(self):
        self.run_lease(lease_seconds=95)
        self.assertEqual((self.now - START).total_seconds(), 95)
