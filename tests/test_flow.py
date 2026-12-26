from pathlib import Path

from harness.adapters.local.simulated import SimPublisher
from harness.orchestrator import DAY, GATES
from tests.helpers import FILES, GOOD, PASSED, Case, spec


class WholeLoop(Case):
    def test_from_feedback_to_release(self):
        rid = self.to_canary()
        self.assertEqual(self.flags.file[self.h.flag(rid)]["percent"], 0)
        for _ in range(4):
            self.wait()
        self.assertEqual(self.flags.history, [0, 10, 50, 100])
        self.assertEqual(self.state(rid), "released")
        self.assertFalse(self.publisher.replies)  # nothing is sent before a yes
        self.press("Publish both")
        self.assertEqual(self.state(rid), "announced")
        self.assertEqual([p for p, _ in self.publisher.replies.values()], ["p1"])

    def test_publishing_can_be_declined(self):
        rid = self.to_canary()
        for _ in range(4):
            self.wait()
        self.press("Publish nothing")
        self.assertEqual(self.state(rid), "announced")
        self.assertFalse(self.publisher.notes or self.publisher.replies)

    def test_the_rollout_does_not_hurry(self):
        rid = self.to_canary()
        for _ in range(5):
            self.wait(DAY / 10)
        self.assertEqual(self.flags.file[self.h.flag(rid)]["percent"], 0)

    def test_notes_in_five_languages_are_not_published(self):
        class NoArabic(SimPublisher):
            def draft(self, spec, language):
                draft = super().draft(spec, language)
                del draft["notes"]["ar"]
                return draft
        self.publisher = NoArabic()
        self.h = self.harness()
        rid = self.to_canary()
        for _ in range(4):
            self.wait()
        self.assertEqual(self.state(rid), "needs_human")

    def test_errors_turn_the_flag_off(self):
        rid = self.to_canary()
        self.wait()
        self.health.ok = False
        self.wait(60)
        self.assertEqual((self.state(rid), self.flags.file), ("rolled_back", {}))
        self.assertEqual(self.messenger.sent[-1][1].title, "Rolled back")

    def test_no_health_answer_holds_the_rollout(self):
        rid = self.to_canary()
        self.health.healthy = lambda *_: 1 / 0
        self.wait(DAY * 3)
        self.assertEqual((self.state(rid), self.flags.history), ("canary", [0]))

    def test_a_change_without_a_flag_says_so(self):
        self.answer_with({**GOOD, "flaggable": False})
        rid = self.send()
        self.press("Approve")
        self.press("Yes, build it")
        self.build(rid)
        self.h.on_gates(rid, 1, "sha1", PASSED)
        self.assertIn("NO flag", self.messenger.sent[-1][1].body)
        self.h.on_merge(rid, "sha1")
        self.health.ok = False
        self.wait(60)
        self.assertEqual((self.state(rid), self.flags.history), ("needs_human", []))


class Attempts(Case):
    def test_three_builds_at_most(self):
        rid = self.send()
        self.press("Approve")
        for n in (1, 2, 3):
            self.build(rid, n)
            self.h.on_gates(rid, n, f"sha{n}", {**PASSED, "tests": False})
        self.assertEqual((self.state(rid), len(self.builder.starts)), ("build_failed", 3))
        self.wait()
        self.assertEqual(len(self.builder.starts), 3)

    def test_a_missing_gate_is_a_failed_gate(self):
        for n, gate in enumerate(GATES):
            with self.subTest(gate=gate):
                self.answer_with(spec(title=f"Wish {n}"))
                rid = self.send(message=gate, player=gate)
                self.press("Approve")
                self.build(rid)
                self.h.on_gates(rid, 1, "sha1", {g: True for g in GATES if g != gate})
                self.assertEqual(self.state(rid), "building")

    def test_an_empty_build_does_not_pass(self):
        rid = self.send()
        self.press("Approve")
        self.build(rid, files=[])
        self.assertEqual(self.store.get(rid).data["attempt"], 2)

    def test_high_risk_files_raise_the_risk(self):
        rid = self.send()
        self.press("Approve")
        self.build(rid, files=["client/src/game/controller.ts"])
        self.h.on_gates(rid, 1, "sha1", PASSED)
        self.assertIn("Risk: high", self.messenger.sent[-1][1].body)


class Repeats(Case):
    def test_the_same_message_makes_one_request(self):
        self.assertEqual(self.send(), self.send())
        self.assertEqual((self.triage.calls, len(self.messenger.sent)), (1, 1))

    def test_the_same_wish_from_someone_else_is_a_duplicate(self):
        self.send()
        self.triage.script = [("", GOOD)]
        self.assertEqual(self.state(self.send(message="m2", player="p2")), "duplicate")
        self.assertEqual(len(self.messenger.sent), 1)

    def test_a_failed_wish_can_be_asked_again(self):
        self.send()
        self.press("Reject")
        self.assertEqual(self.state(self.send(message="m2")), "awaiting_spec_approval")

    def test_repeated_reports_change_nothing(self):
        rid = self.send()
        self.press("Approve")
        self.build(rid)
        self.assertFalse(self.h.on_build(rid, 1, True, "other", FILES))
        self.assertFalse(self.h.on_gates(rid, 1, "other", PASSED))
        self.assertFalse(self.h.on_gates(rid, 2, "sha1", PASSED))
        self.assertTrue(self.h.on_gates(rid, 1, "sha1", PASSED))
        self.assertFalse(self.h.on_gates(rid, 1, "sha1", PASSED))
        self.assertEqual(len(self.builder.starts), 1)

    def test_a_late_report_from_an_old_attempt_is_ignored(self):
        rid = self.send()
        self.press("Approve")
        self.h.on_build(rid, 1, False)
        self.assertFalse(self.h.on_build(rid, 1, True, "sha1", FILES))
        self.assertEqual(self.store.get(rid).data["attempt"], 2)

    def test_calling_again_does_nothing_new(self):
        rid = self.send()
        self.press("Approve")
        before = self.store.trace(rid)
        for _ in range(3):
            self.h.tick()
        self.assertEqual(self.store.trace(rid), before)


class Limits(Case):
    def test_five_messages_a_day(self):
        for i in range(5):
            self.assertIsNotNone(self.send(message=f"m{i}"))
        self.assertIsNone(self.send(message="m5"))
        self.assertIsNotNone(self.send(message="m5", player="p2"))
        self.clock.forward(DAY + 1)
        self.assertIsNotNone(self.send(message="m6"))

    def test_empty_and_huge_messages_are_refused(self):
        self.assertIsNone(self.send(" "))
        self.assertIsNone(self.send("x" * 2001))
        self.assertEqual(self.triage.calls, 0)

    def test_no_money_no_call(self):
        self.triage.cost_micro = 40
        self.h = self.harness(monthly_cap_micro=100)
        ids = [self.send(message=f"m{i}") for i in range(3)]
        self.assertEqual((self.triage.calls, self.state(ids[2])), (2, "received"))
        self.wait(32 * DAY)  # a new month
        self.assertEqual(self.triage.calls, 3)

    def test_unanswered_requests_expire(self):
        rid = self.send()
        self.wait(15 * DAY)
        self.assertEqual(self.state(rid), "expired")
        self.assertIn("out of date", self.press("Approve"))
        self.assertFalse(self.builder.starts)

    def test_a_step_that_keeps_failing_goes_to_a_person(self):
        self.triage.run = lambda *_: 1 / 0
        rid = self.send()
        for _ in range(5):
            self.wait(60)
        self.assertEqual(self.state(rid), "needs_human")

    def test_a_broken_messenger_does_not_loop(self):
        self.messenger.send = lambda *_: 1 / 0
        rid = self.send()
        for _ in range(12):
            self.wait(60)
        self.assertTrue(self.store.get(rid).closed)

    def test_feedback_is_deleted_after_90_days(self):
        rid = self.send("the hint button is small, write to sam@example.com")
        self.assertNotIn("sam@", self.store.feedback(rid).text)
        self.wait(91 * DAY)
        self.assertIsNone(self.store.feedback(rid))
        self.assertNotIn(b"hint button is small", Path(self.store.path).read_bytes())


class KillSwitch(Case):
    def test_it_stops_everything(self):
        live = self.to_canary()
        self.answer_with(spec(title="Another"))
        building = self.send(message="m2")
        self.press("Approve")
        self.assertEqual(self.h.kill(), [])
        self.assertEqual({self.state(live), self.state(building)}, {"killed"})
        self.assertEqual(self.flags.file, {})
        self.assertIn(f"{building}:build:1", self.builder.cancelled)
        self.assertIsNone(self.send(message="m3"))
        self.assertFalse(self.h.on_build(building, 1, True, "s", FILES))

    def test_old_buttons_die_with_it(self):
        rid = self.send()
        self.h.kill()
        self.assertEqual(self.press("Approve"), "The harness is stopped.")
        self.h.restart()
        self.press("Approve")
        self.assertEqual((self.state(rid), self.builder.starts), ("killed", []))

    def test_a_build_that_slips_past_it_is_cancelled(self):
        start = self.builder.start

        def slow(key, order):
            self.h.kill()  # thrown while the builder is starting
            return start(key, order)
        self.builder.start = slow
        self.send()
        self.press("Approve")
        self.assertEqual(self.builder.cancelled, set(self.builder.starts))

    def test_a_flag_that_slips_past_it_is_turned_off(self):
        set_flag = self.flags.set

        def slow(*args):
            self.h.kill()
            set_flag(*args)
        self.flags.set = slow
        rid = self.send()
        self.press("Approve")
        self.build(rid)
        self.h.on_gates(rid, 1, "sha1", PASSED)
        self.h.on_merge(rid, "sha1")
        self.assertEqual((self.state(rid), self.flags.file), ("killed", {}))

    def test_one_failure_does_not_save_the_rest(self):
        self.builder.cancel = lambda *_: 1 / 0
        rid = self.send()
        self.press("Approve")
        self.assertEqual(len(self.h.kill()), 1)
        self.assertEqual(self.state(rid), "killed")
        self.assertIn("Not everything", self.messenger.sent[-1][1].body)
