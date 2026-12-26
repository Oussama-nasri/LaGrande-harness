"""Stops the program at every point where it touches the store or the outside
world, starts it again, and checks that nothing is lost or done twice."""
import threading
from collections import Counter
from contextlib import nullcontext
from dataclasses import replace

from harness.core.models import Event, Feedback, Press
from harness.orchestrator import Orchestrator, Settings
from harness.ports import Conflict
from tests.helpers import FILES, PASSED, Case


class Crash(BaseException):
    """Not an Exception, so nothing can catch it by accident."""


class Fragile:
    """Passes calls on, and crashes before or after the chosen one."""

    def __init__(self, inner, counter):
        self._inner, self._counter = inner, counter

    def __getattr__(self, name):
        real = getattr(self._inner, name)

        def call(*args, **kwargs):
            c = self._counter
            c["n"] += 1
            if c["n"] == c["at"] and not c["after"]:
                raise Crash
            out = real(*args, **kwargs)
            if c["n"] == c["at"] and c["after"]:
                raise Crash
            return out
        return call


class CrashAnywhere(Case):
    def fragile(self, counter):
        parts = (self.store, self.triage, self.messenger, self.builder, self.flags, self.health, self.publisher)
        return Orchestrator(Settings("owner", "chat"), *(Fragile(p, counter) for p in parts), self.clock)

    def drive(self):
        """Pushes the request to the end the way the world would: every
        delivery is repeated until the request has moved on."""
        self.h.receive(Feedback("m1", "p1", "the hint button is small"))
        rid = self.store.all()[0].id
        for _ in range(60):
            # First the clean-up run, then the reports: otherwise a report could
            # move the request on before the crashed step is ever repeated.
            self.wait(400)
            req = self.store.get(rid)
            if req.closed:
                break
            match req.state:
                case "awaiting_spec_approval" if self.messenger.sent:
                    self.press("Approve")
                case "building" if self.builder.starts:
                    self.h.on_build(rid, req.data["attempt"], True, "sha", FILES)
                case "gating":
                    self.h.on_gates(rid, req.data["attempt"], "sha", PASSED)
                case "awaiting_release":
                    self.h.on_merge(rid, "sha")
                case "released" if self.messenger.sent[-1][1].title.startswith("Released"):
                    self.press("Publish both")
            self.wait()
        return rid

    def crash_at(self, n, after):
        self.setUp()
        counter = {"n": 0, "at": n, "after": after}
        steady, self.h = self.h, self.fragile(counter)
        try:
            self.drive()
        except Crash:
            self.h = steady
        else:
            return False  # the run was over before call n
        rid = self.drive()
        self.assertEqual(self.state(rid), "announced", self.reason(rid))
        self.assertEqual(self.builder.starts, [f"{rid}:build:1"])
        self.assertEqual(len(self.store.all()), 1)
        self.assertEqual(self.flags.file[self.h.flag(rid)]["percent"], 100)
        self.assertEqual((len(self.publisher.notes), len(self.publisher.replies)), (1, 1))
        # A message can arrive twice if the crash hid that it was sent. Never more.
        sent = Counter(key for key, _ in self.messenger.sent)
        self.assertLessEqual(sum(sent.values()) - len(sent), 1)
        self.assertLessEqual(self.triage.calls, 2)
        return True

    def run_all(self, start):
        """Every fourth point from `start`, so four processes can share the work."""
        tried, n = 0, start
        while True:
            hit = [self.crash_at(n, after) for after in (False, True)]
            if not any(hit):
                break
            tried += 1
            n += 4
        self.assertGreater(tried, 20)

    def test_crash_points_1(self):
        self.run_all(1)

    def test_crash_points_2(self):
        self.run_all(2)

    def test_crash_points_3(self):
        self.run_all(3)

    def test_crash_points_4(self):
        self.run_all(4)


class AtTheSameTime(Case):
    def test_a_step_in_progress_is_not_started_again(self):
        run = self.triage.run

        def meanwhile(*args):
            self.h.tick()  # another caller arrives during the call
            return run(*args)
        self.triage.run = meanwhile
        self.send()
        self.assertEqual((self.triage.calls, len(self.messenger.sent)), (1, 1))

    def test_a_stale_write_changes_nothing(self):
        rid = self.send()
        old, code = self.store.get(rid), self.messenger.button("Approve")
        self.store.save(replace(old, version=old.version + 1), old.version, [])
        with self.assertRaises(Conflict):
            self.store.save(replace(old, state="building"), old.version, [Event(rid, 0, "state", "x")], code)
        self.assertEqual(self.state(rid), "awaiting_spec_approval")
        self.assertIsNotNone(self.store.code(code))
        self.assertNotIn("x", [e.name for e in self.store.trace(rid)])

    def test_a_used_code_blocks_the_write(self):
        rid = self.send()
        code = self.messenger.button("Approve")
        for expected in (nullcontext(), self.assertRaises(Conflict)):
            req = self.store.get(rid)
            with expected:
                self.store.save(replace(req, version=req.version + 1), req.version, [], code)

    def together(self, *jobs):
        gate, errors = threading.Barrier(len(jobs)), []

        def run(job):
            gate.wait()
            try:
                job()
            except Exception as e:
                errors.append(e)
        threads = [threading.Thread(target=run, args=(j,)) for j in jobs]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual([e for e in errors if not isinstance(e, Conflict)], [])

    def test_the_same_message_eight_times(self):
        self.together(*[lambda: self.h.receive(Feedback("m1", "p1", "hint"))] * 8)
        self.assertEqual((len(self.store.all()), self.triage.calls, len(self.messenger.sent)), (1, 1, 1))

    def test_the_same_button_eight_times(self):
        self.send()
        code = self.messenger.button("Approve")
        self.together(*[lambda: self.h.press(Press(code, "owner", "chat"))] * 8)
        self.assertEqual(len(self.builder.starts), 1)

    def test_approve_and_reject_together(self):
        rid = self.send()
        yes, no = self.messenger.button("Approve"), self.messenger.button("Reject")
        self.together(lambda: self.h.press(Press(yes, "owner", "chat")), lambda: self.h.press(Press(no, "owner", "chat")))
        self.assertEqual(len(self.builder.starts), int(self.state(rid) == "building"))

    def test_spending_together_stays_under_the_cap(self):
        self.together(*[lambda: self.store.reserve("2027-01", 30, 100)] * 8)
        self.assertEqual(self.store.spent("2027-01"), 90)
