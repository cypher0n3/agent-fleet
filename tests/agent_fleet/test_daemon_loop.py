"""The daemon's tick loop: each captain's wake cycle, the send outcomes, backoff, health, and the stop."""

from dataclasses import replace

from agent_fleet_lib.errors import FleetError

from .daemon_support import (READY, DaemonCase, FakeAlerts, FakeBoard, FakeCapacity, FakeCards, FakeEvidence,
                             FakeReader, FakeSender, WORK, composed, daemon_loop,
                             daemon_ports,
                             notifier_health, sent, wake_log)


def report(outcome, **fields):
    """Return a send report that is not a delivery."""
    return daemon_ports.SendReport(outcome, **fields)


class CycleTests(DaemonCase):
    """What one tick does for one captain."""

    def test_a_ready_captain_with_a_reason_is_woken_and_the_tick_is_recorded(self):
        daemon = self.run_tick(sent())
        entry = self.entries()[0]
        self.assertEqual((entry["decision"], entry["result"], entry["captain"]), ("wake", "delivered", "captain"))
        self.assertEqual(entry["reasons"], [{"code": "work_pending", "subject": "t1"}])
        self.assertEqual(entry["send"]["wake_id"], "w1")
        self.assertEqual(self.sender.sent[0][0], "captain")
        record = self.captain()
        self.assertEqual((record["state"], record["pacing"]["last_wake_at"]), ("delivered", self.stamp()))
        self.assertEqual(self.stored()["daemon"]["state"], "running")
        self.assertEqual(self.stored()["heartbeat"]["next_tick_due"], "2026-12-27T10:01:00-05:00")
        self.assertEqual(daemon.tick(), 60)

    def test_each_precondition_skips_with_its_code_in_the_fixed_order(self):
        cases = (
            (daemon_ports.Observation("blocked"), "captain_not_wakeable", {"state": "blocked"}),
            (daemon_ports.Observation("ready", "draft"), "input_not_empty", None),
            (daemon_ports.Observation("ready", "unverified", "reflowing"), "input_unverified", {"cause": "reflowing"}),
            (daemon_ports.Observation("ready", "unverified"), "input_unverified", {"cause": "no_frame"}),
            (daemon_ports.Observation("ready", compacting=True), "compacting", None),
        )
        for seen, code, detail in cases:
            with self.subTest(code=code, detail=detail):
                self.reader.seen = {"captain": seen}
                self.run_tick()
                reason = self.entries()[-1]["reason"]
                self.assertEqual((reason["code"], reason.get("detail"), self.entries()[-1]["decision"]),
                                 (code, detail, "skip"))
        self.assertEqual(self.sender.sent, [])

    def test_a_blocked_captain_is_skipped_before_the_board_is_asked(self):
        self.reader.seen = {"captain": daemon_ports.Observation("blocked", "draft", compacting=True)}
        self.board.error = daemon_loop.BoardUnreadable()
        self.run_tick()
        self.assertEqual(self.entries()[0]["reason"]["code"], "captain_not_wakeable")

    def test_no_reason_skips_with_no_reason(self):
        self.board.given = {}
        self.run_tick()
        self.assertEqual(self.entries()[0]["reason"]["code"], "no_reason")

    def test_an_unreadable_board_ends_the_tick_as_board_unreadable(self):
        self.board.error = daemon_loop.BoardUnreadable()
        self.run_tick()
        self.assertEqual((self.entries()[0]["result"], self.captain()["state"]),
                         ("board_unreadable", "board_unreadable"))

    def test_an_unreadable_board_is_a_degraded_condition_with_the_path(self):
        self.board.error = daemon_loop.BoardUnreadable("/b.yaml")
        self.run_tick()
        self.assertEqual((self.entries()[0]["reason"]["detail"]["path"],
                          self.stored()["degraded"]["fleet-monitor.board_unparsable"]["condition"]),
                         ("/b.yaml", "board_unparsable"))

    def test_reasons_from_the_last_good_copy_carry_a_warning_until_the_board_parses_again(self):
        self.board.given = {"captain": {"reasons": [{"code": "work_pending", "subject": "t1"}], "stale": True}}
        daemon = self.run_tick(sent("w1"))
        warning = {"code": "degraded", "subject": "fleet-monitor", "message": "board unparsable, using last good copy"}
        self.assertIn(warning, self.entries()[0]["warnings"])
        self.assertIn("fleet-monitor.board_unparsable", self.stored()["degraded"])
        self.board.given = {"captain": {"reasons": [{"code": "work_pending", "subject": "t1"}]}}
        self.tick(seconds=400)
        self.sender.reports.append(sent("w2"))
        daemon.tick()
        self.assertNotIn("fleet-monitor.board_unparsable", self.stored()["degraded"])

    def test_the_cooldown_and_the_hourly_limit_skip_a_second_wake(self):
        daemon = self.run_tick(sent("w1"))
        self.tick(seconds=100)
        daemon.tick()
        self.assertEqual(self.entries()[-1]["reason"]["code"], "cooldown")
        self.tick(seconds=300)
        self.sender.reports.append(sent("w2"))
        daemon.tick()
        self.assertEqual(self.entries()[-1]["result"], "delivered")
        self.tick(seconds=301)
        daemon.tick()
        self.assertEqual(self.entries()[-1]["reason"]["code"], "rate_limit")
        self.assertEqual(len(self.captain()["pacing"]["wakes"]), 2)

    def test_a_hang_wake_is_exempt_from_the_hourly_limit(self):
        self.policy = daemon_ports.Policy(pacing=daemon_ports.Pacing(1, 1), captains=("captain",))
        self.board.given = {"captain": {"reasons": [{"code": "stall_likely", "subject": "w1"}]}}
        daemon = self.run_tick(sent("w1", "stall_likely"))
        self.tick(seconds=10)
        self.sender.reports.append(sent("w2", "stall_likely"))
        daemon.tick()
        self.assertEqual([item["result"] for item in self.entries()], ["delivered", "delivered"])

    def test_a_full_fleet_holds_work_pending_and_names_the_held_reason_in_the_entry(self):
        self.capacity = FakeCapacity(True)
        self.run_tick()
        entry = self.entries()[0]
        self.assertEqual((entry["result"], entry["reason"]["code"], entry["reason"]["detail"]),
                         ("skipped", "no_reason", {"why": "work-pending: fleet full"}))
        self.assertEqual(self.sender.sent, [])
        self.assertNotIn("pacing", self.captain())

    def test_the_held_reason_is_released_when_a_thread_frees(self):
        self.capacity = FakeCapacity(True)
        daemon = self.run_tick()
        self.capacity.full_now = False
        self.tick(seconds=60)
        self.sender.reports.append(sent("w1"))
        daemon.tick()
        self.assertEqual((self.entries()[-1]["result"], self.entries()[-1]["reasons"][0]["code"]),
                         ("delivered", "work_pending"))

    def test_a_full_fleet_holds_only_work_pending(self):
        self.capacity = FakeCapacity(True)
        self.board.given = {"captain": {"reasons": [{"code": "work_pending", "subject": "t1"},
                                                    {"code": "stall_likely", "subject": "w1"}]}}
        self.run_tick(sent("w1", "stall_likely"))
        entry = self.entries()[0]
        self.assertEqual(([item["code"] for item in entry["reasons"]], entry["result"]),
                         (["stall_likely"], "delivered"))
        self.assertEqual(self.capacity.asked, 1)

    def test_a_fleet_at_its_minimum_or_a_working_captain_holds_work_pending_and_names_why(self):
        self.capacity = FakeCapacity(False, "minimum")
        daemon = self.run_tick()
        self.assertEqual(self.entries()[0]["reason"]["detail"], {"why": "work-pending: fleet at its minimum"})
        self.capacity.at = None
        self.reader.seen = {"captain": daemon_ports.Observation("working")}
        self.tick(seconds=60)
        daemon.tick()
        self.assertEqual(self.entries()[-1]["reason"]["detail"], {"why": "work-pending: captain not idle"})
        self.assertEqual(self.sender.sent, [])

    def test_the_held_reason_is_named_even_when_another_reason_goes_out(self):
        self.capacity = FakeCapacity(True)
        self.board.given = {"captain": {"reasons": [{"code": "work_pending", "subject": "t1"},
                                                    {"code": "stall_likely", "subject": "w1"}]}}
        self.run_tick(sent("w1", "stall_likely"))
        self.assertEqual(self.entries()[0]["held"], "work-pending: fleet full")

    def test_a_wake_for_work_pending_carries_the_backends_section_or_the_degraded_warning(self):
        self.capacity = FakeCapacity(False, lines=["Backends: x", "  gpu-a: 1"])
        daemon = self.run_tick(sent())
        self.assertIn("Backends: x\n  gpu-a: 1", self.sender.bodies[0].text)
        self.capacity.lines = None
        self.tick(seconds=600)
        self.sender.reports.append(sent("w2"))
        daemon.tick()
        self.assertNotIn("Backends", self.sender.bodies[1].text)
        self.assertIn("backend registry unreadable", [item.get("message") for item in self.entries()[-1]["warnings"]])

    def test_a_fleet_that_is_not_full_and_a_board_with_no_ready_work_ask_nothing_more(self):
        self.capacity = FakeCapacity(False)
        self.run_tick(sent())
        self.assertEqual(self.entries()[0]["result"], "delivered")
        self.board.given = {}
        self.capacity = FakeCapacity(True)
        self.run_tick()
        self.assertEqual((self.capacity.asked, self.entries()[-1]["reason"].get("detail")), (0, None))

    def test_a_board_warning_goes_into_the_entry(self):
        self.board.given = {"captain": {"reasons": WORK["captain"]["reasons"],
                                        "warnings": [{"code": "pool_low", "subject": "main"}]}}
        self.run_tick(sent())
        self.assertEqual(self.entries()[0]["warnings"], [{"code": "pool_low", "subject": "main"}])


MARKER = "2027-01-01T00:00:00-05:00"


class PortsTests(DaemonCase):
    """What the daemon does with its ports beyond the wake: renewal, detected agents, and the notes of cards."""

    def test_new_ports_from_the_renewal_serve_the_next_tick_and_the_memory_of_the_ladder_is_kept(self):
        daemon = self.run_tick(sent("w1"))
        daemon.ladder.memory.hung["w1"] = 1
        fresh_sender = FakeSender([sent("w2")])
        fresh = daemon_ports.Ports(self.reader, self.board, fresh_sender, self.clock)
        daemon.ports = replace(daemon.ports, upkeep=replace(daemon.ports.upkeep, renew=lambda: fresh))
        self.tick(seconds=600)
        daemon.tick()
        self.assertEqual(len(fresh_sender.sent), 1)
        self.assertEqual(len(self.sender.sent), 1)
        self.assertEqual((daemon.ports, daemon.ladder.ports), (fresh, fresh))
        self.assertEqual(daemon.ladder.memory.hung, {"w1": 1})

    def test_a_captain_whose_work_area_changed_in_a_reload_starts_with_a_fresh_state(self):
        self.policy = replace(self.policy, captains=daemon_ports.Roster(("captain",), {"captain": "/a"}))
        daemon = self.run_tick(sent("w1"))
        self.seed(lambda body: body["captains"]["captain"]["routine_duties"].update(last_wake_at=MARKER))
        self.tick(seconds=600)
        self.sender.reports.append(sent("w2"))
        daemon.tick()
        self.assertEqual(self.stored()["captains"]["captain"]["routine_duties"]["last_wake_at"], MARKER)
        self.policy = replace(self.policy, captains=daemon_ports.Roster(("captain",), {"captain": "/b"}))
        self.tick(seconds=600)
        self.sender.reports.append(sent("w3"))
        daemon.tick()
        self.assertNotEqual(self.stored()["captains"]["captain"].get("routine_duties", {}).get("last_wake_at"), MARKER)

    def test_the_state_of_a_captain_that_left_the_policy_is_dropped_with_its_check(self):
        self.policy = replace(self.policy, captains=daemon_ports.Roster(("captain", "old"), {}))
        self.reader.seen["old"] = READY
        daemon = self.run_tick(sent("w1"), sent("w1b"))
        self.seed(lambda body: (body["captains"].update(old={"state": "skipped"}),
                                body["checks"].update({"captain:old": {
                                    "scope": "captain", "subject": "old", "state": "no_check", "wake_ids": [],
                                    "miss_count": 0, "rung": "none", "card": "none"}})))
        self.policy = replace(self.policy, captains=daemon_ports.Roster(("captain",), {}))
        self.tick(seconds=600)
        self.sender.reports.append(sent("w2"))
        daemon.tick()
        self.assertEqual(("old" in self.stored()["captains"], "captain:old" in self.stored()["checks"]),
                         (False, False))

    def test_the_detector_runs_each_tick_and_a_name_it_refuses_is_noted_once(self):
        answers = [{"Odd Name": "bad name"}, {"Odd Name": "bad name"}, {}, {"Odd Name": "bad name"}]
        daemon = self.started()
        daemon.ports = replace(daemon.ports, upkeep=replace(daemon.ports.upkeep, detector=lambda: answers.pop(0)))
        for _ in range(4):
            self.tick(seconds=60)
            self.sender.reports.append(sent())
            daemon.tick()
        notes = [item for item in self.events_written if item[0] == "note"]
        self.assertEqual([(item[1], item[3]) for item in notes],
                         [("Odd Name", "Odd Name was not recorded as a temporary agent: bad name")] * 2)

    def test_a_detector_that_cannot_read_herdr_is_left_to_the_reader(self):
        def broken():
            raise FleetError("herdr_error", "herdr is not on the PATH")

        daemon = self.started()
        daemon.ports = replace(daemon.ports, upkeep=replace(daemon.ports.upkeep, detector=broken))
        self.sender.reports.append(sent())
        daemon.tick()
        self.assertEqual(self.entries()[-1]["result"], "delivered")

    def test_the_notes_shown_for_new_cards_are_written_as_notify_events(self):
        cards = FakeCards()
        self.escalation = daemon_ports.Escalation(FakeEvidence(), cards, FakeAlerts())
        cards.notes = [("no-idle:captain", "failed", "notifier_failing", "notify-send exited 1")]
        self.run_tick(sent())
        data = {"key": "no-idle:captain", "result": "failed", "cause": "notifier_failing"}
        self.assertEqual([item for item in self.events_written if item[0] == "notify"],
                         [("notify", "no-idle:captain", data, "notify-send exited 1")])


class LookupTests(DaemonCase):
    """A captain herdr does not show, and a send that finds no pane."""

    def test_a_missing_captain_backs_off_with_doubling_delays_and_a_rename_remedy(self):
        self.reader.seen = {}
        daemon = self.run_tick()
        first = self.entries()[0]
        self.assertEqual((first["result"], first["reason"]["code"], first["remedy"]["code"]),
                         ("captain_missing", "captain_missing", "rename_pane"))
        self.assertEqual(first["remedy"]["command"][-1], "captain")
        self.assertEqual(self.captain()["backoff"]["lookup"]["delay_seconds"], 60)
        daemon.tick()
        self.assertEqual(self.entries()[-1]["result"], "captain_missing_backoff")
        self.tick(seconds=61)
        daemon.tick()
        self.assertEqual(self.captain()["backoff"]["lookup"]["delay_seconds"], 120)

    def test_a_captain_that_returns_clears_the_lookup_backoff(self):
        self.reader.seen = {}
        daemon = self.run_tick()
        self.tick(seconds=61)
        self.reader.seen = {"captain": READY}
        self.sender.reports.append(sent())
        daemon.tick()
        self.assertEqual(self.entries()[-1]["result"], "delivered")
        self.assertNotIn("lookup", self.captain().get("backoff", {}))

    def test_a_send_that_finds_no_pane_backs_the_send_off_until_it_passes(self):
        daemon = self.run_tick(report("target_missing", exit_code=1))
        self.assertEqual((self.entries()[0]["result"], self.captain()["backoff"]["send"]["delay_seconds"]),
                         ("captain_missing", 60))
        daemon.tick()
        self.assertEqual((self.entries()[-1]["result"], self.entries()[-1]["reason"]["code"]),
                         ("send_backoff", "send_missing_backoff"))
        self.tick(seconds=61)
        self.sender.reports.append(sent())
        daemon.tick()
        self.assertEqual(self.entries()[-1]["result"], "delivered")
        self.assertNotIn("send", self.captain()["backoff"])


class SendOutcomeTests(DaemonCase):
    """What each send outcome does."""

    def test_a_retryable_refusal_is_a_skip_that_keeps_the_cooldown_free_and_sweeps_a_kept_message(self):
        self.run_tick(report("refused_retryable", reason="typed_text", retryable=True, kept=True, exit_code=10))
        entry = self.entries()[0]
        self.assertEqual((entry["decision"], entry["result"], entry["reason"]["code"]), ("skip", "not_delivered",
                                                                                         "send_refused"))
        self.assertEqual(entry["reason"]["detail"], {"send_outcome": "refused_retryable", "exit_code": 10})
        self.assertEqual((entry["send"]["retryable"], entry["send"]["reason"]), (True, "typed_text"))
        self.assertEqual(self.sender.swept, ["captain", "captain"])
        self.assertNotIn("pacing", self.captain())

    def test_a_herdr_error_and_a_dead_message_are_skips_that_retry_next_tick(self):
        for outcome in ("herdr_error", "message_dead", "target_not_ready"):
            with self.subTest(outcome=outcome):
                self.run_tick(report(outcome, exit_code=1))
                self.assertEqual(self.entries()[-1]["reason"]["detail"]["send_outcome"], outcome)

    def test_a_configuration_fault_stops_the_daemon_with_an_error_entry(self):
        faults = (report("usage_error"), report("invalid_input"), report("not_in_herdr"), report("target_invalid"),
                  report("refused_retryable", reason="no_profile"))
        for fault in faults:
            with self.subTest(outcome=fault.outcome):
                self.sender.reports.append(fault)
                daemon = self.daemon()
                daemon.start()
                with self.assertRaises(daemon_loop.ConfigFatal):
                    daemon.tick()
                entry = self.entries()[-1]
                self.assertEqual((entry["decision"], entry["result"], entry["reason"]["code"]),
                                 ("error", "error", "send_refused"))
                self.assertEqual(entry["reason"]["detail"]["send_outcome"], fault.outcome)
                self.assertEqual(self.captain()["state"], "error")

    def test_an_uncertain_send_leaves_an_ambiguous_record_and_a_retry_settles_it(self):
        daemon = self.run_tick(report("uncertain", composed=composed("w1")))
        entry = self.entries()[0]
        self.assertEqual((entry["result"], entry["reason"]["code"]), ("not_delivered", "send_ambiguous"))
        record = self.stored()["wakes"]["w1"]
        self.assertEqual((record["state"], record["actor"], record["role"]), ("ambiguous", "captain", "captain"))
        self.tick(seconds=400)
        self.sender.reports.append(sent("w1"))
        daemon.tick()
        self.assertEqual(self.sender.sent[1][2], "w1")
        self.assertEqual(self.stored()["wakes"]["w1"]["state"], "acknowledged")

    def test_a_retry_with_other_reasons_supersedes_the_ambiguous_record(self):
        daemon = self.run_tick(report("uncertain", composed=composed("w1")))
        self.tick(seconds=400)
        self.board.given = {"captain": {"reasons": [{"code": "blocked", "subject": "t2"}]}}
        self.sender.reports.append(sent("w2", "blocked"))
        daemon.tick()
        self.assertIsNone(self.sender.sent[1][2])
        self.assertEqual(self.stored()["wakes"]["w1"]["state"], "superseded")

    def test_a_second_uncertain_send_while_one_is_pending_is_logged_as_refused(self):
        daemon = self.run_tick(report("uncertain", composed=composed("w1")))
        self.tick(seconds=400)
        self.sender.reports.append(report("uncertain", composed=composed("w1"), exit_code=1))
        daemon.tick()
        self.assertEqual(self.entries()[-1]["reason"]["code"], "send_refused")
        self.assertEqual(len(self.stored()["wakes"]), 1)

    def test_an_uncertain_send_with_no_composed_wake_is_logged_as_refused(self):
        self.run_tick(report("uncertain"))
        self.assertEqual(self.entries()[0]["reason"]["code"], "send_refused")
        self.assertEqual(self.stored()["wakes"], {})


class DutiesTests(DaemonCase):
    """The routine-duties wake."""

    def setUp(self):
        super().setUp()
        self.policy = daemon_ports.Policy(duties=daemon_ports.Duties(1000, 500), pacing=daemon_ports.Pacing(1),
                                          captains=("captain",))
        self.board.given = {}
        self.duties_due = True

    def test_an_idle_captain_gets_the_wake_when_first_seen_and_the_next_a_period_later(self):
        daemon = self.run_tick(sent("w1", "routine_duties"))
        self.assertEqual((self.entries()[0]["result"], self.entries()[0]["reasons"][0]["code"]),
                         ("delivered", "routine_duties"))
        duties = self.captain()["routine_duties"]
        self.assertEqual((duties["state"], duties["last_wake_at"]), ("idle", self.stamp()))
        self.tick(seconds=10)
        daemon.tick()
        self.assertEqual(self.entries()[-1]["reason"]["code"], "no_reason")
        self.tick(seconds=1000)
        self.sender.reports.append(sent("w2", "routine_duties"))
        daemon.tick()
        self.assertEqual(self.entries()[-1]["result"], "delivered")

    def test_a_working_captain_delays_the_wake_with_one_event_until_the_bound_sends_it(self):
        self.reader.seen = {"captain": daemon_ports.Observation("working")}
        daemon = self.run_tick()
        daemon.tick()
        delayed = [item for item in self.events_written if item[0] == "wake_delayed"]
        self.assertEqual(len(delayed), 1)
        self.assertEqual(delayed[0][2]["reason"], "captain_working")
        self.assertEqual(self.entries()[0]["reason"]["code"], "no_reason")
        self.tick(seconds=600)
        self.sender.reports.append(sent("w1", "routine_duties"))
        daemon.tick()
        codes = [item["code"] for item in self.entries()[-1]["reasons"]]
        self.assertEqual((self.entries()[-1]["result"], codes), ("delivered", ["routine_duties", "delay_bound"]))


class HealthTests(DaemonCase):
    """Herdr backoff, degraded conditions, the heartbeat, and the stop."""

    def test_herdr_down_backs_off_doubling_to_an_hour_and_recovery_clears_it(self):
        self.reader.seen = daemon_loop.HerdrDown()
        daemon = self.started()
        delays = [daemon.tick() for _ in range(8)]
        self.assertEqual(delays[:4], [60, 120, 240, 480])
        self.assertEqual(delays[-1], 3600)
        self.assertEqual(self.stored()["daemon"]["state"], "backing_off")
        self.assertEqual(self.entries()[0]["reason"], {"code": "herdr_unreachable", "subject": "captain"})
        self.assertEqual([item[0] for item in self.events_written], ["degraded"])
        self.assertIn("fleet-monitor.herdr_unreachable", self.stored()["degraded"])
        self.reader.seen = {"captain": READY}
        self.sender.swept.clear()
        self.sender.reports.append(sent())
        self.assertEqual(daemon.tick(), 60)
        self.assertEqual((self.stored()["daemon"]["state"], self.stored()["daemon"]["backoff_seconds"]),
                         ("running", 0))
        self.assertEqual(self.stored()["degraded"], {})
        self.assertEqual([item[0] for item in self.events_written], ["degraded", "recovered", "review_wake"])
        self.assertEqual(self.sender.swept, ["captain"])

    def test_a_late_heartbeat_puts_a_stale_warning_in_the_next_entries(self):
        daemon = self.run_tick(sent())
        self.tick(seconds=1000)
        self.sender.reports.append(sent("w2"))
        daemon.tick()
        warning = self.entries()[-1]["warnings"][0]
        self.assertEqual((warning["code"], warning["age_seconds"]), ("heartbeat_stale", 940))

    def test_a_stop_request_wakes_no_more_captains_and_logs_stopping(self):
        self.policy = daemon_ports.Policy(captains=("captain", "second"))
        daemon = self.started()
        self.stop = True
        daemon.tick()
        self.assertEqual([item["reason"]["code"] for item in self.entries()], ["stopping", "stopping"])
        self.assertEqual(self.entries()[0]["reason"]["detail"], {"why": "signal"})
        self.assertEqual(self.sender.sent, [])

    def test_run_ticks_sleeps_between_ticks_and_ends_stopped(self):
        self.sender.reports.extend([sent("w1"), sent("w2")])
        self.daemon().run(max_ticks=2)
        self.assertEqual(self.clock.slept, [60])
        self.assertEqual(self.stored()["daemon"]["state"], "stopped")
        self.assertEqual(self.sender.swept, ["captain"])

    def test_run_does_not_tick_once_stopped(self):
        self.stop = True
        self.daemon().run()
        self.assertEqual((self.reader.calls, self.stored()["daemon"]["state"]), (0, "stopped"))

    def test_a_stop_during_the_first_tick_skips_the_sleep(self):
        self.reader = FakeReader({"captain": READY}, lambda: setattr(self, "stop", True))
        self.board = FakeBoard({})
        self.daemon().run()
        self.assertEqual(self.clock.slept, [])

    def test_an_invalid_policy_at_start_is_config_fatal(self):
        def invalid():
            raise daemon_loop.PolicyInvalid("tick_seconds must be a whole number")

        daemon = daemon_loop.Daemon(self.folder, invalid, daemon_ports.Ports(
            self.reader, self.board, self.sender, self.clock), self.emit)
        with self.assertRaises(daemon_loop.ConfigFatal):
            daemon.start()

    def test_an_invalid_reload_keeps_the_old_policy_and_degrades_once_until_it_is_valid(self):
        state = {"bad": False}

        def read():
            if state["bad"]:
                raise daemon_loop.PolicyInvalid("bad")
            return self.policy

        daemon = daemon_loop.Daemon(self.folder, read, daemon_ports.Ports(
            self.reader, self.board, self.sender, self.clock), self.emit)
        daemon.start()
        self.sender.reports.append(sent())
        state["bad"] = True
        daemon.tick()
        daemon.tick()
        self.assertEqual([item[0] for item in self.events_written], ["degraded", "review_wake"])
        self.assertEqual(self.stored()["degraded"]["fleet-monitor.policy_invalid_reload"]["detail"], "bad")
        state["bad"] = False
        daemon.tick()
        self.assertEqual([item[0] for item in self.events_written], ["degraded", "review_wake", "recovered"])

    def test_a_tick_before_start_creates_the_state_file(self):
        self.reader.seen = {}
        self.daemon().tick()
        self.assertEqual(self.stored()["daemon"]["state"], "running")

    def test_an_event_log_that_cannot_be_written_becomes_an_error_entry_and_the_daemon_carries_on(self):
        def failing(event, subject, data, detail):
            raise FleetError("lock_timeout", "the log is locked")

        ports = daemon_ports.Ports(FakeReader(daemon_loop.HerdrDown()), self.board, self.sender, self.clock)
        daemon = daemon_loop.Daemon(self.folder, lambda: self.policy, ports, failing)
        daemon.start()
        daemon.tick()
        entry = [item for item in self.entries() if item["decision"] == "error"][0]
        self.assertEqual(entry["warnings"][0]["code"], "degraded")

    def test_the_wake_log_rotates_at_the_policy_limit(self):
        self.policy = daemon_ports.Policy(keep=daemon_ports.Keeping(2), captains=("captain",))
        self.board.given = {}
        daemon = self.started()
        for _ in range(3):
            daemon.tick()
        self.assertEqual(len(self.entries()), 1)
        self.assertTrue((self.folder / wake_log.ROTATED).exists())


class NotifierTests(DaemonCase):
    """The notifier's conditions in the `degraded` map."""

    def test_the_notifier_conditions_start_and_end_with_one_event_each(self):
        found = {"value": notifier_health.Found("on", False, True)}
        self.found = lambda: found["value"]
        self.board.given = {}
        daemon = self.started()
        daemon.tick()
        daemon.tick()
        self.assertEqual(list(self.stored()["degraded"]), ["notifier.notifier_missing"])
        found["value"] = notifier_health.Found("on", True, True)
        daemon.tick()
        self.assertEqual(self.stored()["degraded"], {})
        self.assertEqual([(item[0], item[2]["condition"]) for item in self.events_written],
                         [("degraded", "notifier_missing"), ("recovered", "notifier_missing")])
        self.assertEqual(self.events_written[0][1], "notifier")


class ClockTests(DaemonCase):
    """The rest of the time arithmetic the loop relies on."""

    def test_the_sleep_after_a_tick_is_the_tick_clamped_to_one_minute_at_least(self):
        self.policy = daemon_ports.Policy(tick_seconds=5, captains=("captain",))
        self.board.given = {}
        daemon = self.started()
        self.assertEqual(daemon.tick(), 60)
