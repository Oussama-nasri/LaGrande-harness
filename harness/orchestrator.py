"""Moves each request from feedback to release, one safe step at a time.

`advance` may be called at any moment, any number of times, by anyone: it reads
where the request stands and does the next thing. A crash at any point is
repaired by calling it again.

- A change of state is a conditional write, so only one caller can make it.
- A step that touches the outside world is claimed first and its result kept,
  so a repeat returns the result instead of doing it again.
"""
import hashlib
import secrets
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timezone

from .core import risk, rollout
from .core.models import BuildOrder, Code, Event, Feedback, Message, Press, Request
from .core.privacy import redact
from .core.spec import BadTriage, check_triage, digest, render
from .core.states import FINAL, State, allowed
from .ports import Builder, Clock, Conflict, Flags, Health, Messenger, Publisher, Store, Triage

DAY = 86400.0
GATES = ("tests", "client_build", "simulations", "replays", "screenshots")
DIGEST_SIZE = 8  # closed requests in one phone message: it must fit even if all are emoji
SNIPPET = 160  # characters of each player's message in it
LANGUAGES = ("en", "es", "pt", "fr", "de", "ar")


@dataclass(frozen=True)
class Settings:
    owner_user: str
    owner_chat: str
    monthly_cap_micro: int = 3_000_000  # $3
    max_attempts: int = 3
    max_feedback_chars: int = 2000
    per_player_per_day: int = 5
    triage_per_day: int = 50  # all players together: player IDs are easy to fake
    max_waiting: int = 200  # messages held for a later day
    approval_days: float = 14
    soak_seconds: float = DAY  # at each rollout stage
    keep_feedback_days: float = 90
    lease_seconds: float = 300  # how long a crashed step stays claimed
    max_step_failures: int = 5
    can_build: bool = True  # False: approved ideas have nowhere to go yet, so there is no button for it


class Waiting(Exception):
    """Nothing to do now. Try again later."""


class GaveUp(Exception):
    """A step failed too often."""


class NoBudget(Exception):
    """A cap leaves no room for the call. The text says which one."""


class Orchestrator:
    def __init__(self, settings: Settings, store: Store, triage: Triage, messenger: Messenger, builder: Builder,
                 flags: Flags, health: Health, publisher: Publisher, clock: Clock):
        self.cfg, self.store, self.triage, self.messenger, self.builder = settings, store, triage, messenger, builder
        self.flags, self.health, self.publisher, self.clock = flags, health, publisher, clock

    # ---------- what happens outside ----------

    def receive(self, fb: Feedback) -> tuple[str, str | None]:
        """New feedback. Returns what became of it, and its request id."""
        if self.store.stopped():
            return "stopped", None
        text = fb.text.strip()
        if not text or len(text) > self.cfg.max_feedback_chars or not fb.player_id or not fb.message_id:
            return "refused", None
        # The same message always gets the same id, so a repeat finds itself.
        rid = hashlib.sha256(f"{len(fb.player_id)}:{fb.player_id}{fb.message_id}".encode()).hexdigest()[:16]
        now = self.clock.now()
        result = self.store.create(
            Request(rid, State.RECEIVED, 1, now, now), replace(fb, text=redact(text)),
            Event(rid, now, "state", State.RECEIVED, {"characters": len(text)}),
            self.cfg.per_player_per_day, now - DAY, self.cfg.max_waiting)
        if result in ("limited", "full"):
            return result, None
        self.advance(rid)
        return result, rid

    def press(self, p: Press) -> str:
        """A button on the phone. Returns the short answer to show there."""
        if (p.user_id, p.chat_id) != (self.cfg.owner_user, self.cfg.owner_chat):
            self.store.log(Event("", self.clock.now(), "refused", "press", {"reason": "not the owner"}))
            return "Not allowed."
        for _ in range(3):
            if self.store.stopped():
                return "The harness is stopped."
            code = self.store.code(p.code)
            if not code:
                return "This button was already used."
            req = self.store.get(code.request_id)
            if req.version != code.version or req.data.get("spec_hash", "") != code.spec_hash:
                self._log(req, "refused", code.action, reason="the request has moved on")
                return "This button is out of date."
            try:
                answer = self._decide(req, code)
            except Conflict:
                continue
            except Waiting:
                return "The harness is stopped."
            self.advance(req.id)
            return answer
        return "Busy. Please press again."

    def _decide(self, req: Request, code: Code) -> str:
        def move(to: State, **data):
            self._move(req, to, code=code, **data)
        match code.action:
            case "approve_spec" if not self.cfg.can_build:
                return "Building is not possible yet."
            case "approve_spec" if req.data["risk"] == "high" and not req.data.get("confirming"):
                move(State.AWAITING_SPEC_APPROVAL, confirming=True)
                return "High risk: please confirm."
            case "approve_spec":
                move(State.BUILDING, attempt=1, approved_hash=code.spec_hash)
                return "Approved. Building."
            case "reject_spec" | "drop_release":
                move(State.REJECTED, reason="you turned it down")
                return "Dropped."
            case "publish" | "stay_quiet":
                move(State.RELEASED, publish=code.action == "publish")
                return "Publishing." if code.action == "publish" else "Nothing will be sent."
        raise ValueError(code.action)

    def on_build(self, rid: str, attempt: int, ok: bool, sha: str = "", files: list[str] | None = None, link: str = "") -> bool:
        """The builder finished. False if the report is stale or a repeat."""
        def act(req):
            if not ok:
                return self._retry(req, "the build failed")
            blocked, high = risk.check_paths(files or [])
            if not files or not sha:
                return self._retry(req, "the build changed nothing")
            if blocked:
                return self._retry(req, "it changed files it may not touch", files=blocked)
            extra = {}
            if high and req.data["risk"] != "high":
                extra = {"risk": "high", "risk_why": req.data["risk_why"] + ["the files it changed are high risk"]}
            self._move(req, State.GATING, sha=sha, link=link, **extra)
        return self._report(rid, State.BUILDING, lambda r: r.data["attempt"] == attempt, act)

    def on_gates(self, rid: str, attempt: int, sha: str, results: dict[str, bool]) -> bool:
        def act(req):
            # A missing gate is a failed gate.
            failed = [g for g in GATES if results.get(g) is not True]
            if failed:
                return self._retry(req, "gates failed", gates=failed)
            self._move(req, State.AWAITING_RELEASE)
        return self._report(rid, State.GATING, lambda r: (r.data["attempt"], r.data["sha"]) == (attempt, sha), act)

    def on_merge(self, rid: str, sha: str) -> bool:
        def act(req):
            if sha != req.data["sha"]:
                return self._move(req, State.NEEDS_HUMAN, reason="the merged commit is not the one that passed the gates")
            self._move(req, State.MERGED_DARK)
        return self._report(rid, State.AWAITING_RELEASE, lambda r: True, act)

    def _report(self, rid, state, fits, act) -> bool:
        for _ in range(3):
            req = self.store.get(rid)
            if self.store.stopped() or req.state != state or not fits(req):
                self._log(req, "refused", "report", reason="stale or repeated", expected=state)
                return False
            try:
                act(req)
            except Conflict:
                continue
            except Waiting:
                return False
            self.advance(rid)
            return True
        raise Conflict

    def tick(self, time_left: Callable[[], bool] = lambda: True) -> None:
        """Runs now and then: finishes what a crash left, and lets time pass.
        Takes up no new request once `time_left` says no."""
        self.store.purge_feedback(self.clock.now() - self.cfg.keep_feedback_days * DAY)
        for req in self.store.unfinished():
            if not time_left():
                break
            self.advance(req.id)
        if not self.store.stopped():
            self._digest()

    def _digest(self) -> None:
        """Tells the owner, once a day, what ended without them. A fooled model
        could otherwise bury a player's message by calling it a duplicate."""
        now = self.clock.now()
        today = self._day(now)
        # An hour's grace, so that nothing can still be added to a day once told.
        settled, days = self._day(now - 3600), {}
        waiting = 0
        for req in self.store.all():
            if req.closed and req.data.get("quiet") and self._day(req.updated) < settled:
                days.setdefault(self._day(req.updated), []).append(req)
            waiting += req.state == State.RECEIVED
        for day, reqs in sorted(days.items()):
            for n in range(0, len(reqs), DIGEST_SIZE):
                part = reqs[n:n + DIGEST_SIZE]
                self._tell(f"{day}:{n // DIGEST_SIZE + 1}", f"Closed without you on {day}",
                           lambda part=part: "\n\n".join(map(self._quiet_line, part)))
        if waiting and self.store.spent(f"triage:{today}") >= self.cfg.triage_per_day:
            self._tell(f"{today}:full", "Today's message limit is reached",
                       lambda: f"{waiting} messages wait until tomorrow. New ones are refused once {self.cfg.max_waiting} are waiting.")

    def _tell(self, name: str, title: str, body) -> None:
        """One message that belongs to no request."""
        now = self.clock.now()
        try:
            self._effect(Request("digest", State.RECEIVED, 1, now, now), name,
                         lambda key: self.messenger.send(key, Message(title, body())))
        except (Waiting, GaveUp):
            pass  # the next tick tries again

    def _quiet_line(self, req: Request) -> str:
        """The player's words go to the owner's phone only, and on one line, so
        that they cannot pass for a message from the harness."""
        return f"{req.id}: {req.data['quiet']}\n{self._words(req)}"

    def _words(self, req: Request) -> str:
        fb = self.store.feedback(req.id)
        words = " ".join("".join(c if c.isprintable() else " " for c in fb.text).split()) if fb else "(deleted)"
        said = words[:SNIPPET] + ("..." if len(words) > SNIPPET else "")
        return f"Player: \"{said}\""

    def kill(self) -> list[str]:
        """Stops everything. Returns what could not be stopped."""
        self.store.set_stopped(True)
        problems = []

        def attempt(what, fn, *args):
            try:
                fn(*args)
            except Exception as e:
                problems.append(f"{what}: {type(e).__name__}")
        attempt("flags", self.flags.all_off)
        for req in self.store.unfinished():
            for n in range(1, req.data.get("attempt", 0) + 1):
                attempt(f"build {req.id}", self.builder.cancel, self._key(req, f"build:{n}"))
            while req.state not in FINAL:
                try:
                    self._write(req, State.KILLED, closed=True)
                    break
                except Conflict:
                    req = self.store.get(req.id)
        note = "All flags are off, builds are cancelled and open requests are closed."
        if problems:
            note = "Not everything stopped. Check: " + "; ".join(problems)
        attempt("message", self.messenger.send, f"kill:{self.clock.now()}", Message("Harness stopped", note))
        return problems

    def restart(self) -> None:
        """Accepts new work again. Killed requests stay closed."""
        self.store.set_stopped(False)

    # ---------- the steps ----------

    def advance(self, rid: str) -> None:
        for _ in range(50):
            req = self.store.get(rid)
            if req.closed or self.store.stopped():
                return
            try:
                if not self._step(req):
                    return
            except Conflict:
                continue
            except Waiting:
                return
            except GaveUp as e:
                try:
                    if req.state in FINAL:  # even the notice failed: leave it in the trace
                        self._write(req, req.state, closed=True)
                    else:
                        self._move(req, State.NEEDS_HUMAN, reason=f"a step kept failing: {e}")
                except Conflict:
                    continue
                except Waiting:
                    return

    def _step(self, req: Request) -> bool:
        """Does the next thing. False when the request waits for something."""
        d, now = req.data, self.clock.now()
        late = now - req.updated > self.cfg.approval_days * DAY
        match req.state:
            case State.RECEIVED:
                self._after_triage(req, self._effect(req, "triage", self._run_triage))
            case State.TRIAGED:
                self._move(req, State.AWAITING_SPEC_APPROVAL)
            case State.AWAITING_SPEC_APPROVAL:
                if late:
                    self._move(req, State.EXPIRED, reason="no answer in time")
                    return True
                if not self.cfg.can_build:
                    why = "; ".join(d["risk_why"])
                    self._ask(req, "New request", f"{d['spec_text']}\n\nRisk: {d['risk']}{f' ({why})' if why else ''}. It is kept until building is possible.",
                              ("Reject", "reject_spec"))
                    return False
                again = "Please confirm. " if d.get("confirming") else ""
                why = f" ({'; '.join(d['risk_why'])})" if d["risk_why"] else ""
                self._ask(req, f"{again}Risk: {d['risk']}{why}", d["spec_text"],
                          ("Yes, build it" if again else "Approve", "approve_spec"), ("Reject", "reject_spec"))
                return False
            case State.BUILDING:
                self._start_build(req)
                return False
            case State.GATING:
                return False
            case State.AWAITING_RELEASE:
                if late:
                    self._move(req, State.EXPIRED, reason="it was not merged in time")
                    return True
                body = f"{d['spec']['title']}\n\nAll gates passed on attempt {d['attempt']}. Risk: {d['risk']}.\n"
                body += "It goes live switched off." if d["flaggable"] else "It has NO flag: merging makes it live for everyone."
                self._ask(req, "Ready to merge", body, ("Drop it", "drop_release"), link=d["link"])
                return False
            case State.MERGED_DARK:
                self._move(req, State.CANARY, stage=0)
            case State.CANARY:
                return self._canary(req)
            case State.RELEASED:
                return self._announce(req)
            case State.REJECTED | State.DUPLICATE | State.ANNOUNCED | State.KILLED:
                self._write(req, req.state, closed=True)
                return False
            case _:
                self._effect(req, "notice", lambda key: self.messenger.send(
                    key, Message(req.state.replace("_", " ").capitalize(), self._story(req), link=d.get("link", ""))))
                self._write(req, req.state, closed=True)
                return False
        return True

    def _story(self, req: Request) -> str:
        why = f"Why: {req.data.get('reason', 'unknown')}."
        if "spec" in req.data:
            return f"{req.data['spec']['title']}\n\n{why}"
        # Without a spec, the player's own words are all there is to go by.
        return f"Request {req.id}\n\n{why}\n{self._words(req)}"

    def _run_triage(self, key: str) -> dict:
        rid = key.split(":")[0]
        fb = self.store.feedback(rid)
        if not fb:
            return {"bad": "the feedback was deleted before triage"}
        today = self._day(self.clock.now())
        month = today[:7]
        most = self.triage.max_cost_micro(fb.text)
        # Reserved before the call. After a crash the reservation stays, so the
        # total can be too high but never too low.
        if not self.store.reserve(month, most, self.cfg.monthly_cap_micro):
            raise NoBudget("the monthly cap is reached")
        if not self.store.reserve(f"triage:{today}", 1, self.cfg.triage_per_day):
            self.store.settle(month, -most)
            raise NoBudget("the daily limit for all players is reached")
        # Asking again for something that was dropped or failed is not a duplicate.
        skip = FINAL - {State.ANNOUNCED}
        known = {r.id: r.data["spec"]["title"] for r in self.store.all() if r.id != rid and "spec" in r.data and r.state not in skip}
        out = self.triage.run(fb.text, known)
        self.store.settle(month, out["cost_micro"] - most)
        usage = {k: out[k] for k in ("tokens_in", "tokens_out", "cost_micro")}
        try:
            return {"ok": check_triage(out["answer"], fb.text, set(known)), "usage": usage}
        except BadTriage as e:
            return {"bad": str(e), "usage": usage}

    def _after_triage(self, req: Request, result: dict) -> None:
        if "bad" in result:
            return self._move(req, State.NEEDS_HUMAN, reason=f"triage was refused: {result['bad']}")
        t = result["ok"]
        about = {"category": t["category"], "language": t["language"]}
        if t["duplicate_of"]:
            twin = self.store.get(t["duplicate_of"]).data["spec"]["title"]
            return self._move(req, State.DUPLICATE, duplicate_of=t["duplicate_of"], quiet=f"called a duplicate of \"{twin}\"", **about)
        spec = t["spec"]
        if not spec:
            return self._move(req, State.REJECTED, reason="there is nothing to build", quiet="nothing to build", **about)
        text = render(spec)
        fb = self.store.feedback(req.id)
        level, why = risk.assess(t["risk"], t["flaggable"], spec["areas"], text, fb.text if fb else "")
        self._move(req, State.TRIAGED, spec=spec, spec_text=text, spec_hash=digest(text), risk=level, risk_why=why,
                   flaggable=t["flaggable"], **about)

    def _start_build(self, req: Request) -> None:
        d = req.data
        if digest(d["spec_text"]) != d["approved_hash"]:
            return self._move(req, State.NEEDS_HUMAN, reason="the spec is not the one you approved")
        order = BuildOrder(req.id, d["attempt"], d["spec_text"], d["approved_hash"])
        self._effect(req, f"build:{d['attempt']}", lambda key: self.builder.start(key, order), find=self.builder.find,
                     undo=self.builder.cancel)

    def _retry(self, req: Request, reason: str, **detail) -> None:
        if req.data["attempt"] >= self.cfg.max_attempts:
            return self._move(req, State.BUILD_FAILED, reason=f"{reason}, {req.data['attempt']} times in all", **detail)
        self._move(req, State.BUILDING, attempt=req.data["attempt"] + 1, reason=reason, **detail)

    def _canary(self, req: Request) -> bool:
        d, flag = req.data, self.flag(req.id)
        if d["flaggable"]:
            fb = self.store.feedback(req.id)
            tag = rollout.requester_tag(fb.player_id, flag) if fb else ""
            self._effect(req, f"flag:{d['stage']}", lambda _: self.flags.set(flag, tag, rollout.STAGES[d["stage"]]),
                         undo=lambda _: self.flags.off(flag), percent=rollout.STAGES[d["stage"]])
        try:
            healthy = self.health.healthy(flag, req.updated)
        except Exception as e:  # no answer is not good news: stay where we are
            self._log(req, "error", "health", error=type(e).__name__)
            return False
        if not healthy:
            if not d["flaggable"]:
                self._move(req, State.NEEDS_HUMAN, reason="errors after the release, and there is no flag: revert the merge")
                return True
            self._effect(req, "flag:off", lambda _: self.flags.off(flag))
            self._move(req, State.ROLLED_BACK, reason="errors appeared, so the flag was turned off")
            return True
        if self.clock.now() - req.updated < self.cfg.soak_seconds:
            return False
        if d["flaggable"] and d["stage"] + 1 < len(rollout.STAGES):
            self._move(req, State.CANARY, stage=d["stage"] + 1)
        else:
            self._move(req, State.RELEASED)
        return True

    def _announce(self, req: Request) -> bool:
        d = req.data
        draft = self._effect(req, "draft", lambda _: self.publisher.draft(d["spec"], d["language"]))
        if missing := [x for x in LANGUAGES if not draft["notes"].get(x, "").strip()]:
            self._move(req, State.NEEDS_HUMAN, reason=f"the release notes lack {', '.join(missing)}")
            return True
        if "publish" not in d:
            notes = "\n".join(f"{x}: {draft['notes'][x]}" for x in LANGUAGES)
            self._ask(req, "Released to everyone", f"Notes:\n{notes}\n\nReply to the player:\n{draft['reply']}",
                      ("Publish both", "publish"), ("Publish nothing", "stay_quiet"))
            return False
        if d["publish"]:
            self._effect(req, "notes", lambda key: self.publisher.publish_notes(key, draft["notes"]))
            if fb := self.store.feedback(req.id):
                self._effect(req, "reply", lambda key: self.publisher.reply(key, fb.player_id, draft["reply"]))
        self._move(req, State.ANNOUNCED)
        return True

    # ---------- the three safe operations ----------

    @staticmethod
    def flag(rid: str) -> str:
        return f"req-{rid}"

    @staticmethod
    def _day(at: float) -> str:
        return datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%d")

    @staticmethod
    def _key(req: Request, name: str) -> str:
        return f"{req.id}:{name}"

    def _log(self, req: Request, kind: str, name: str, **detail) -> None:
        self.store.log(Event(req.id, self.clock.now(), kind, name, detail))

    def _ask(self, req: Request, title: str, body: str, *buttons: tuple[str, str], link: str = "") -> None:
        """Sends one message with fresh one-time buttons for this exact version."""
        def send(key):
            codes = [Code(secrets.token_urlsafe(24), req.id, action, req.version, req.data["spec_hash"]) for _, action in buttons]
            self.store.add_codes(codes)
            self.messenger.send(key, Message(title, body, tuple((label, c.code) for (label, _), c in zip(buttons, codes)), link))
        self._effect(req, f"ask:{req.version}", send)

    def _effect(self, req: Request, name: str, do, find=None, undo=None, **detail):
        """Does something outside, once. `find` looks for a try that a crash
        hid; `undo` takes it back if the kill switch was thrown meanwhile."""
        key = self._key(req, name)
        status, result = self.store.claim(key, self.clock.now(), self.cfg.lease_seconds)
        if status == "busy":
            raise Waiting
        if status != "done":
            try:
                value = find(key) if find and status == "again" else None
                if value is None:
                    value = do(key)
            except NoBudget as e:
                self.store.release(key)
                last = self.store.trace(req.id)[-1]
                if (last.kind, last.detail.get("reason")) != ("refused", str(e)):  # once, not at every tick
                    self._log(req, "refused", name, reason=str(e))
                raise Waiting from None
            except Exception as e:
                # The type only: an error's text could quote the feedback.
                fails = self.store.fail(key, Event(req.id, self.clock.now(), "error", name, {"error": type(e).__name__}))
                raise (GaveUp(name) if fails >= self.cfg.max_step_failures else Waiting) from e
            usage = value.get("usage", {}) if isinstance(value, dict) else {}
            result = self.store.finish(key, {"value": value}, Event(req.id, self.clock.now(), "step", name, detail, **usage))
        if undo and self.store.stopped():
            undo(key)
            raise Waiting
        return result["value"]

    def _move(self, req: Request, to: State, code: Code | None = None, **data) -> None:
        if self.store.stopped():
            raise Waiting
        self._write(req, to, code=code, **data)

    def _write(self, req: Request, to: State, code: Code | None = None, closed: bool = False, **data) -> None:
        now, events = self.clock.now(), []
        if code:
            events.append(Event(req.id, now, "decision", code.action, {"by": "owner", "spec": code.spec_hash[:12]}))
        if not (closed and to == req.state):
            if not allowed(req.state, to):
                raise ValueError(f"{req.state} cannot become {to}")
            events.append(Event(req.id, now, "state", to, {k: v for k, v in data.items() if k not in ("spec", "spec_hash", "quiet")}))
        self.store.save(replace(req, state=to, version=req.version + 1, updated=now, data={**req.data, **data}, closed=closed),
                        req.version, events, code.code if code else None)
