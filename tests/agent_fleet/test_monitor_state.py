"""Tests of the monitor state file: its schema, its owners, and its locked update.

Cites R-STATE-039, R-STATE-040, R-STATE-012, R-STATE-013, R-STATE-027, R-STATE-030, R-STATE-037, R-STATE-038,
R-STATE-057, R-FMT-009, R-FMT-024.
"""

import copy
import re
import unittest
from pathlib import Path

from agent_fleet_lib import yaml_subset
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.schema_lite import iter_errors

from .event_support import EventCase, monitor_state, state_paths

SPEC = Path(__file__).resolve().parents[2] / "docs" / "specs" / "file-formats-agent-fleet.md"
AT = "2026-12-27T10:00:00-05:00"
READING = {"read_at": AT, "result": "ok", "dry_run": False, "type": "used_percent", "used": 41.5, "start": AT,
           "resets": AT, "drift": "none", "early_reset": False}
FULL = {
    "heartbeat": {"at": AT, "next_tick_due": AT},
    "daemon": {"state": "backing_off", "backoff_seconds": 60, "since": AT},
    "seats": {"worker1@demo": {
        "state": "blocked", "blocked_cause": "approval", "herdr_status": "odd", "output_hash": "ab", "since": AT,
        "pane": "w1:p2", "tui": "claude",
        "anchor": {"server_instance": "s", "pane_id": "p", "terminal_id": "t", "tui": "claude", "cwd": "/w",
                   "session": "x"},
        "session": {"state": "pending", "id": None}, "watch": {"state": "missing", "misses": 2}}},
    "captains": {"captain": {
        "state": "skipped",
        "backoff": {"lookup": {"delay_seconds": 60, "until": AT}, "send": {"delay_seconds": 30, "until": AT}},
        "pacing": {"last_wake_at": None, "wakes": [AT]}, "hold": {"reasons": ["work_pending"]},
        "dispatch": {"last_work_pending_at": None, "running_at_last_work_pending": 2},
        "routine_duties": {"state": "due", "last_wake_at": None}, "cadence": {"duty_at": AT, "hang_at": None},
        "stuck": {"state": "counting", "draft_hash": "h", "ticks": 2, "card_key": None}}},
    "checks": {"captain:captain": {
        "scope": "captain", "subject": "captain", "state": "window_open", "trigger_reason": "work_pending",
        "wake_ids": ["w1"], "wake_at": AT, "due_at": AT, "digest": "d", "miss_count": 0, "rung": "none",
        "card": "none", "card_key": None, "flagged": False, "outcome": "read", "reset_outcome": "board"}},
    "wakes": {"w1": {"actor": "captain@demo", "role": "captain", "reasons": [{"code": "c", "subject": "s"}],
                     "form": "file", "file": "/x", "first_attempt_at": AT, "state": "ambiguous",
                     "outcome": "acting"}},
    "episodes": {"hung_pane": {"worker1": {"state": "missing", "since": AT, "last_card_at": None, "cards": ["k"],
                                           "end_condition": "lookup"}}, "missing_captain": {}, "board_unparsable": {}},
    "degraded": {"fleet-monitor.herdr_unreachable": {"component": "fleet-monitor", "condition": "herdr_unreachable",
                                                     "since": AT, "subject": "herdr", "detail": "down"}},
    "notifications": {"k": {"state": "held_rate_limit", "at": AT, "detail": "d"}},
    "seat_anchor": {"worker1": {"server_instance": "7:99", "pane_id": "w1:p2", "terminal_id": "t", "tui": "claude",
                                "cwd": "/w", "session": "x", "unrestored": "no unnamed seat matches"}},
    "readings": {"main": {"latest": READING, "latest_ok": READING,
                          "latest_live": {"read_at": AT, "result": "unreadable", "dry_run": True,
                                          "error": "command_timeout"},
                          "latest_settled": None, "last_no_drift": READING, "day_start": None,
                          "recent": [READING, {**READING, "free_resets": 1, "applicable": True,
                                               "free_expires": AT}]}},
    "notional": {"main": {"seats": {"s1": {"tui": "claude", "model": "m", "effort": "high", "started_at": AT,
                                           "used": 3, "resets": AT}},
                          "burn_check": {"started_at": AT, "used": 3, "resets": AT},
                          "burn": {"m": {"high": [1.5, 2]}}}},
    "notes": {"last_shown": {"info": AT}, "held": [{"key": "k", "at": AT, "cause": "quiet_hours"}],
              "recent": [{"at": AT, "level": "fyi", "result": "sent"}]},
    "send_exceptions": {"x": {"target": "t", "wrapper_error": "e", "result": "r", "at": AT}},
    "grants": {"g1": {"status": "started", "started_at": AT, "baseline": 12}},
}


def full():
    """Return a fresh complete body."""
    return {**monitor_state.new_body(AT), **copy.deepcopy(FULL)}


def problems(body):
    """Return the paths of the schema problems of a body."""
    document = {"schema": 1, "kind": "agent-fleet-monitor-state", **body}
    return [item["path"] for item in iter_errors(document, monitor_state.SCHEMA.root)]


class SchemaTests(unittest.TestCase):
    """The schema accepts every record the specification describes and refuses a wrong one."""

    def test_a_new_body_and_a_complete_body_are_valid(self):
        self.assertEqual(problems(monitor_state.new_body(AT)), [])
        self.assertEqual(problems(full()), [])

    def test_the_specification_example_is_valid(self):
        text = SPEC.read_text(encoding="utf-8")
        start = text.index("kind: agent-fleet-monitor-state\nmeta:")
        example = text[text.rfind("```yaml", 0, start) + 8:text.index("```", start)]
        self.assertEqual(iter_errors(yaml_subset.loads(example), monitor_state.SCHEMA.root), [])

    def test_the_top_level_keys_equal_the_published_list(self):
        text = SPEC.read_text(encoding="utf-8")
        listed = text[text.index("The top-level keys are these."):text.index("The seat record holds")]
        keys = re.findall(r"^- `(\w+)`:", listed, re.MULTILINE)
        self.assertEqual(sorted(keys), sorted(set(monitor_state.SCHEMA.root["properties"]) - {"schema", "kind"}))

    def test_wrong_records_are_each_refused(self):
        wrong = [
            ("daemon", {"state": "asleep", "backoff_seconds": 0, "since": AT}),
            ("daemon", {"state": "running", "backoff_seconds": -1, "since": AT}),
            ("heartbeat", {"at": "yesterday", "next_tick_due": AT}),
            ("seats", {"a@demo": {"state": "busy"}}),
            ("seats", {"a@demo": {"state": "ready", "session": {"state": "known"}}}),
            ("seats", {"a@demo": {"state": "ready", "watch": {"state": "watched", "misses": -1}}}),
            ("seats", {"a@demo": {"state": "ready", "extra": 1}}),
            ("captains", {"c": {"state": "tick_start"}}),
            ("captains", {"c": {"state": "delivered", "routine_duties": {"state": "later", "last_wake_at": None}}}),
            ("checks", {"k": {"scope": "captain", "subject": "s", "state": "open", "wake_ids": [], "miss_count": 0,
                              "rung": "none", "card": "none"}}),
            ("checks", {"k": {"scope": "captain", "subject": "s", "state": "reset", "wake_ids": [], "miss_count": 0,
                              "rung": "none", "card": "none", "outcome": "maybe"}}),
            ("wakes", {"w": {"actor": "a@demo", "role": "boss", "reasons": [], "form": "inline",
                             "first_attempt_at": AT, "state": "ambiguous"}}),
            ("episodes", {"hung_pane": {}}),
            ("episodes", {"hung_pane": {}, "missing_captain": {}, "board_unparsable": {"a": {"state": "gone"}}}),
            ("episodes", {"hung_pane": {}, "missing_captain": {
                "a": {"state": "gone", "since": AT, "cards": [], "end_condition": "lookup"}}}),
            ("degraded", {"k": {"component": "other", "condition": "herdr_unreachable", "since": AT}}),
            ("degraded", {"k": {"component": "seat-watch", "condition": "slow", "since": AT}}),
            ("notifications", {"k": {"state": "queued", "at": AT}}),
            ("seat_anchor", {"worker1": {"pane_id": "w1:p2"}}),
            ("readings", {"p": {"latest": {"read_at": AT, "result": "unreadable", "dry_run": False,
                                           "error": "boom"}}}),
            ("readings", {"p": {**FULL["readings"]["main"], "latest": {**READING, "drift": "wobbly"}}}),
            ("readings", {"p": {**FULL["readings"]["main"], "latest": {**READING, "used": "high"}}}),
            ("notional", {"p": {"seats": {}, "burn_check": {"started_at": AT}, "burn": {}}}),
            ("notes", {"last_shown": {}, "held": [{"key": "k", "at": AT, "cause": "bored"}], "recent": []}),
            ("send_exceptions", {"x": {"target": "t"}}),
            ("grants", {"g": {"status": "started", "started_at": AT}}),
            ("grants", {"g": {"status": "pending", "started_at": None, "baseline": None}}),
        ]
        for key, value in wrong:
            with self.subTest(key=key, value=value):
                body = full()
                body[key] = value
                self.assertTrue(problems(body))

    def test_a_grant_that_has_not_started_holds_null_times(self):
        body = full()
        body["grants"] = {"g": {"status": "granted", "started_at": None, "baseline": None}}
        self.assertEqual(problems(body), [])

    def test_the_daemon_and_heartbeat_are_optional_and_every_other_key_is_required(self):
        body = monitor_state.new_body(AT)
        self.assertFalse({"heartbeat", "daemon"} & set(body))
        for key in body:
            with self.subTest(key=key):
                short = {name: value for name, value in body.items() if name != key}
                self.assertTrue(problems(short))


class OwnerTests(unittest.TestCase):
    """Only the owning module may change a key."""

    def refuses(self, owner, change):
        """Assert that `owner` making `change` to a complete body is refused, and return the error."""
        before, after = full(), full()
        change(after)
        with self.assertRaises(FleetError) as caught:
            monitor_state.check_owner(owner, monitor_state.plain(before), monitor_state.plain(after))
        self.assertEqual(caught.exception.code, "internal_error")
        return caught.exception

    def allows(self, owner, change):
        """Assert that `owner` making `change` to a complete body is allowed."""
        before, after = full(), full()
        change(after)
        monitor_state.check_owner(owner, monitor_state.plain(before), monitor_state.plain(after))

    def test_the_owners_equal_the_published_owners(self):
        text = SPEC.read_text(encoding="utf-8")
        listed = text[text.index("The top-level keys are these."):text.index("The seat record holds")]
        published = {}
        for block in re.split(r"\n(?=- `)", listed):
            key = re.match(r"- `(\w+)`", block)
            if key is None:
                continue
            owner_text = re.sub(r"[^,;.]*`\w+\.py`, never writes it", "", block.split("Owner:", 1)[1])
            published[key.group(1)] = set(re.findall(r"`(\w+)\.py`", owner_text))
        expected = {key: {owner} for key, owner in monitor_state.WHOLE.items() if owner}
        expected.update(meta={"fleet_monitor"}, degraded=set(monitor_state.DEGRADED_PREFIX))
        for owner, key in monitor_state.FIELDS:
            expected[key].add(owner)
        self.assertEqual(published, expected)

    def test_each_key_is_changeable_by_its_owner(self):
        for key, owner in monitor_state.WHOLE.items():
            if owner is None:
                continue
            with self.subTest(key=key):
                self.allows(owner, lambda body, key=key: body.update({key: {}} if key != "daemon" else {key: {
                    "state": "running", "backoff_seconds": 0, "since": AT}}))

    def test_another_module_may_not_change_a_key(self):
        error = self.refuses("event_log", lambda body: body["grants"].clear())
        self.assertEqual((error.subject, error.details["owner"]), ("grants", "event_log"))
        self.refuses("fleet_monitor", lambda body: body["readings"].clear())
        self.refuses("fleet_agents", lambda body: body["checks"].clear())

    def test_an_unknown_key_has_no_owner(self):
        self.assertIn("None", self.refuses("fleet_monitor", lambda body: body.update(extra={})).message)

    def test_meta_and_the_header_belong_to_every_writer(self):
        self.allows("event_log", lambda body: body["meta"].update(updated="2026-12-27T11:00:00-05:00"))
        monitor_state.check_owner("event_log", {"schema": 1}, {"schema": 1, "kind": "k"})

    def test_a_seat_watcher_changes_everything_of_a_seat_but_its_session(self):
        self.allows("seat_watch", lambda body: body["seats"]["worker1@demo"].update(state="ready"))
        self.allows("seat_watch", lambda body: body["seats"].pop("worker1@demo"))
        self.allows("seat_watch", lambda body: body["seats"].update({"w2@demo": {"state": "ready"}}))
        self.refuses("seat_watch", lambda body: body["seats"]["worker1@demo"]["session"].update(id="new"))
        self.refuses("seat_watch", lambda body: body["seats"]["worker1@demo"].pop("session"))
        self.refuses("seat_watch", lambda body: body["seats"].update(
            {"w2@demo": {"state": "ready", "session": {"state": "unknown", "id": None}}}))

    def test_the_agent_commands_change_only_the_session_of_a_seat(self):
        self.allows("fleet_agents", lambda body: body["seats"]["worker1@demo"].update(
            session={"state": "known", "id": "9"}))
        self.refuses("fleet_agents", lambda body: body["seats"]["worker1@demo"].update(state="ready"))
        self.refuses("fleet_agents", lambda body: body["seats"].pop("worker1@demo"))
        self.refuses("fleet_agents", lambda body: body["seats"].update({"w2@demo": {"state": "ready"}}))

    def test_the_agent_commands_may_start_a_seat_only_as_unknown_with_a_session(self):
        session = {"state": "known", "id": "S1"}
        self.allows("fleet_agents", lambda body: body["seats"].update(
            {"w2@demo": {"state": "unknown", "session": session}}))
        for record in ({"state": "unknown", "session": session, "pane": "w1:p1"}, {"state": "working"}):
            self.refuses("fleet_agents", lambda body, record=record: body["seats"].update({"w2@demo": record}))
        self.refuses("event_log", lambda body: body["wakes"].update({"w1": {"state": "x"}}))

    def test_the_degraded_conditions_are_split_by_component(self):
        def enter(prefix):
            return lambda body: body["degraded"].update({f"{prefix}.heartbeat_stale": {
                "component": "seat-watch", "condition": "heartbeat_stale", "since": AT}})

        self.allows("seat_watch", enter("seat-watch"))
        self.allows("fleet_monitor", enter("fleet-monitor"))
        self.refuses("fleet_monitor", enter("seat-watch"))
        self.refuses("seat_watch", lambda body: body["degraded"].clear())
        self.refuses("fleet_notify", enter("fleet-monitor"))

    def test_the_event_log_tool_sets_only_the_ack_fields_of_existing_wakes_and_checks(self):
        self.allows("event_log", lambda body: body["wakes"]["w1"].update(state="acknowledged", outcome="read"))
        self.allows("event_log", lambda body: body["checks"]["captain:captain"].update(
            state="reset", outcome="acted", reset_outcome="duty_acted"))
        self.refuses("event_log", lambda body: body["wakes"]["w1"].update(form="inline"))
        self.refuses("event_log", lambda body: body["wakes"].pop("w1"))
        self.refuses("event_log", lambda body: body["wakes"].update({"w2": dict(body["wakes"]["w1"])}))
        self.refuses("event_log", lambda body: body["checks"]["captain:captain"].update(miss_count=3))

    def test_an_unknown_owner_is_a_programming_error(self):
        with self.assertRaises(ValueError):
            monitor_state.check_owner("somebody", {}, {})


class UpdateTests(EventCase):
    """The locked update."""

    def test_a_missing_file_is_started_with_a_created_note_and_a_header(self):
        notes = []
        body = monitor_state.update(self.state, "fleet_monitor", lambda change: change["captains"].update(
            {"captain": {"state": "delivered"}}), self.stamp(), notes)
        self.assertEqual(body["meta"], {"created": self.stamp(), "updated": self.stamp()})
        self.assertEqual([note["code"] for note in notes], ["created"])
        text = self.state.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("schema: 1\nkind: agent-fleet-monitor-state\n"))
        self.assertEqual(monitor_state.load(self.state)["captains"]["captain"]["state"], "delivered")

    def test_a_later_update_sets_meta_updated_and_keeps_created(self):
        self.seed(lambda body: None)
        self.tick(minutes=5)
        monitor_state.update(self.state, "fleet_monitor", lambda body: body["captains"].update(
            {"captain": {"state": "skipped"}}), self.stamp())
        self.assertEqual(self.stored()["meta"], {"created": "2026-12-27T10:00:00-05:00",
                                                 "updated": "2026-12-27T10:05:00-05:00"})

    def test_a_change_to_a_key_of_another_module_writes_nothing(self):
        self.seed(lambda body: None)
        before = self.state.read_text(encoding="utf-8")
        with self.assertRaises(FleetError):
            monitor_state.update(self.state, "fleet_monitor", lambda body: body["grants"].update(
                {"g": {"status": "granted", "started_at": None, "baseline": None}}), self.stamp())
        self.assertEqual(self.state.read_text(encoding="utf-8"), before)

    def test_a_change_that_breaks_the_schema_writes_nothing(self):
        self.seed(lambda body: None)
        before = self.state.read_text(encoding="utf-8")
        with self.assertRaises(FleetError) as caught:
            monitor_state.update(self.state, "fleet_monitor", lambda body: body["captains"].update(
                {"captain": {"state": "napping"}}), self.stamp())
        self.assertEqual(caught.exception.code, "validation_failed")
        self.assertEqual(self.state.read_text(encoding="utf-8"), before)

    def test_a_stored_file_that_breaks_the_schema_is_refused_on_load(self):
        self.seed(lambda body: None)
        self.state.write_text(self.state.read_text(encoding="utf-8").replace("grants: {}", "grants: 3"),
                              encoding="utf-8")
        with self.assertRaises(FleetError) as caught:
            monitor_state.load(self.state)
        self.assertEqual(caught.exception.code, "file_invalid")

    def test_a_missing_file_is_file_missing_on_load(self):
        with self.assertRaises(FleetError) as caught:
            monitor_state.load(self.state)
        self.assertEqual(caught.exception.code, "file_missing")


if __name__ == "__main__":
    unittest.main()


class AccessTests(EventCase):
    """The budget and notifier modules' access to the file."""

    def test_the_access_starts_a_missing_file_with_the_full_schema(self):
        access = monitor_state.access(self.state, self.stamp)
        state_paths.ensure_folder(self.state, None)
        access.update("notes", lambda notes: notes["held"].append({"key": "k", "at": AT, "cause": "quiet_hours"}))
        body = monitor_state.load(self.state)
        self.assertEqual((body["meta"]["created"], body["notes"]["held"][0]["key"]), (self.stamp(), "k"))
