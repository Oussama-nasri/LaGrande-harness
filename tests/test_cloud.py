"""The parts that run on AWS, tried here with Telegram, the queues and the
settings faked. Nothing reaches the internet."""
import base64
import io
import json
import os
import re
import unittest
import urllib.error
from contextlib import redirect_stdout
from unittest import mock

from harness.adapters.later import Later, NotBuiltYet
from harness.adapters.telegram import LONGEST, Telegram, TelegramError, TelegramMessenger, _size, pages
from harness.cloud import __main__ as cli
from harness.cloud import door, worker
from harness.core.models import Message
from harness.orchestrator import DAY
from tests.helpers import GOOD, Case

ID, PLAYER = "0b0e7c1a-3f52-4c8e-9d1a-5a7f0c2b9e11", "7d9f1a52-8c3b-4e6f-a1b2-c3d4e5f60718"
GAME, SECRET, OWNER = "https://game.example", "the-webhook-secret", "42"
SETTINGS = {"webhook-secret": SECRET, "owner": OWNER, "telegram-token": "123:TOKEN"}


class FakeTelegram(Telegram):
    def __init__(self):
        self.calls, self.fail, self.updates = [], set(), []

    def call(self, method, **fields):
        if method in self.fail:
            raise TelegramError(f"{method}: status 400")
        self.calls.append((method, fields))
        return self.updates.pop(0) if method == "getUpdates" else {}

    def sent(self):
        return [f["text"] for m, f in self.calls if m == "sendMessage"]


class Door(unittest.TestCase):
    def setUp(self):
        self.queued = []
        for patch in (mock.patch.dict(os.environ, ORIGINS=GAME), mock.patch.object(door, "setting", SETTINGS.__getitem__),
                      mock.patch.object(door, "put", lambda q, job: self.queued.append((q, job)))):
            patch.start()
            self.addCleanup(patch.stop)

    def post(self, route, body, **headers):
        body = body if isinstance(body, str) else json.dumps(body)
        with redirect_stdout(io.StringIO()) as self.log:
            return door.handler({"routeKey": f"POST /{route}", "headers": headers, "body": body})["statusCode"]

    def feedback(self, origin=GAME, **over):
        return self.post("feedback", {"id": ID, "player": PLAYER, "text": "the hint button is small", **over}, origin=origin)

    def telegram(self, update, secret=SECRET):
        return self.post("telegram", update, **{door.SECRET_HEADER: secret})

    def test_a_message_from_the_game_is_queued(self):
        self.assertEqual(self.feedback(), 202)
        self.assertEqual(self.queued, [("FEEDBACK_QUEUE", {"kind": "feedback", "id": ID, "player": PLAYER, "text": "the hint button is small"})])

    def test_contact_details_never_reach_the_queue(self):
        self.feedback(text="write to sam@example.com or +33 6 12 34 56 78")
        self.assertEqual(self.queued[0][1]["text"], "write to [email] or [phone]")

    def test_bad_feedback_is_refused(self):
        for over in ({"text": ""}, {"text": "  "}, {"text": "x" * 2001}, {"text": 5}, {"text": None}, {"id": "1"}, {"player": "michel"},
                     {"player": PLAYER.upper()}, {"player": PLAYER + "\n"}, {"approved": True}, {"text": "half an emoji \ud83d"}):
            with self.subTest(over=over):
                self.assertEqual(self.feedback(**over), 400)
        for body in ("", "null", "[]", "5", "{", '"text"', "[" * 15000):
            with self.subTest(body=body[:9]):
                self.assertIn(self.post("feedback", body, origin=GAME), (400, 500))
        self.assertEqual(self.feedback(text="😀" * 2000 + "x" * 12000), 413)
        self.assertEqual(self.queued, [])

    def test_the_longest_message_passes_in_any_script(self):
        for text in ("ا" * 2000, "x" * 2000):
            body = json.dumps({"id": ID, "player": PLAYER, "text": text}, ensure_ascii=False)
            self.assertEqual(self.post("feedback", body, origin=GAME), 202)

    def test_other_websites_are_refused(self):
        for origin in ("https://evil.example", "", "null", GAME + ".evil.example"):
            self.assertEqual(self.feedback(origin=origin), 403)
        self.assertEqual(self.queued, [])

    def test_a_body_in_base64_is_read(self):
        body = base64.b64encode(json.dumps({"id": ID, "player": PLAYER, "text": "hi"}).encode()).decode()
        event = {"routeKey": "POST /feedback", "headers": {"origin": GAME}, "body": body, "isBase64Encoded": True}
        self.assertEqual(door.handler(event)["statusCode"], 202)

    @staticmethod
    def pressed(who=42, chat=42):
        return {"update_id": 1, "callback_query": {"id": "q1", "from": {"id": who}, "message": {"chat": {"id": chat}}, "data": "code"}}

    @staticmethod
    def wrote(text, who=42, chat=42):
        return {"update_id": 1, "message": {"from": {"id": who}, "chat": {"id": chat, "type": "private"}, "text": text}}

    def test_the_owner_gets_through(self):
        self.assertEqual(self.telegram(self.pressed()), 200)
        self.assertEqual(self.telegram(self.wrote("/stop")), 200)
        self.assertEqual([(q, j["kind"]) for q, j in self.queued], [("OWNER_QUEUE", "press"), ("OWNER_QUEUE", "command")])

    def test_nobody_else_does(self):
        """Also not in a group the owner is in, where others could read along."""
        for update in (self.pressed(who=7), self.pressed(chat=-100), self.pressed(7, 7), self.wrote("/stop", who=7), self.wrote("/stop", chat=-100)):
            self.assertEqual(self.telegram(update), 200)
        self.assertEqual(self.queued, [])

    def test_without_telegrams_secret_nothing_passes(self):
        for secret in ("", "wrong", SECRET + "x", "é"):
            self.assertEqual(self.telegram(self.wrote("/stop"), secret), 403)
        self.assertEqual(self.post("telegram", self.wrote("/stop")), 403)
        self.assertEqual(self.queued, [])

    def test_anything_unknown_is_ignored(self):
        for update in ({}, [], 5, {"message": {}}, {"message": None}, self.wrote("hello"), self.wrote("/restart"), self.wrote("/approve"),
                       {"edited_message": self.wrote("/stop")["message"]}):
            self.assertEqual(self.telegram(update), 200)
        self.assertEqual(self.queued, [])

    def test_an_error_is_not_told_to_anyone(self):
        with mock.patch.object(door, "put", side_effect=ValueError("the hint button is small")):
            self.assertEqual(self.feedback(), 500)
        self.assertEqual(self.log.getvalue(), '{"error": "ValueError"}\n')


class Phone(unittest.TestCase):
    def test_long_texts_are_cut_and_nothing_is_lost(self):
        for text in ("a\n" * 5000, "x" * 9000, "😀" * 5000, "short", "line\n" + "y" * 5000 + "\nend"):
            parts = pages(text)
            self.assertEqual("".join(parts), text)
            self.assertLessEqual(max(map(_size, parts)), LONGEST)

    def test_buttons_come_once_under_the_last_part(self):
        bot = FakeTelegram()
        TelegramMessenger(bot, OWNER).send("k", Message("T", "x" * 9000, (("Reject", "c1"),), "https://example.com"))
        *first, last = [f for _, f in bot.calls]
        self.assertTrue(first and not any("reply_markup" in f for f in first))
        self.assertEqual(last["reply_markup"]["inline_keyboard"],
                         [[{"text": "Open", "url": "https://example.com"}], [{"text": "Reject", "callback_data": "c1"}]])
        self.assertFalse(any("parse_mode" in f for _, f in bot.calls))

    def test_an_error_never_shows_the_token(self):
        def refuse(request, timeout):
            raise urllib.error.HTTPError(request.full_url, 401, request.full_url, {}, None)

        def lost(request, timeout):
            raise urllib.error.URLError(request.full_url)
        for broken in (refuse, lost):
            with self.assertRaises(TelegramError) as caught:
                Telegram("123:TOKEN", broken).call("getMe")
            self.assertNotIn("TOKEN", str(caught.exception))
            self.assertTrue(caught.exception.__suppress_context__)


class Worker(Case):
    """From the queue to the phone, with everything real but the model, the
    clock and Telegram."""
    def setUp(self):
        super().setUp()
        self.bot = FakeTelegram()
        for name, value in (("setting", SETTINGS.__getitem__), ("table", lambda: self.store), ("model", lambda: self.triage),
                            ("Telegram", lambda token: self.bot), ("SystemClock", lambda: self.clock)):
            patch = mock.patch.object(worker, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.dict(os.environ, CAP_MICRO="3000000")
        patch.start()
        self.addCleanup(patch.stop)

    def run_worker(self, event, left=300_000):
        with redirect_stdout(io.StringIO()) as self.log:
            return worker.handler(event, mock.Mock(get_remaining_time_in_millis=lambda: left))

    def job(self, **job):
        return self.run_worker({"Records": [{"body": json.dumps(job)}]})

    def say(self, text="the hint button is small", n=1):
        self.job(kind="feedback", id=f"m{n}", player=PLAYER, text=text)

    def buttons(self):
        return [b for _, f in self.bot.calls for row in f.get("reply_markup", {}).get("inline_keyboard", []) for b in row]

    def press(self, code, user=OWNER):
        self.job(kind="press", code=code, user=user, chat=user, query="q")
        return self.bot.calls[-1][1]["text"]

    def test_a_players_message_reaches_the_phone(self):
        self.say()
        self.say()  # the queue may deliver twice
        text, = self.bot.sent()
        self.assertIn("Bigger hint button", text)
        self.assertEqual({f["chat_id"] for _, f in self.bot.calls}, {OWNER})

    def test_there_is_no_button_that_builds(self):
        self.say()
        self.assertEqual([b["text"] for b in self.buttons()], ["Reject"])

    def test_a_forged_approval_builds_nothing(self):
        self.say()
        req, = self.store.all()
        code = self.store.code(self.buttons()[0]["callback_data"])
        from dataclasses import replace
        self.store.add_codes([replace(code, code="forged", action="approve_spec")])
        self.assertEqual(self.press("forged"), "Building is not possible yet.")
        self.assertEqual(self.state(req.id), "awaiting_spec_approval")

    def test_reject_works_once_and_for_the_owner_only(self):
        self.say()
        code = self.buttons()[0]["callback_data"]
        self.assertEqual(self.press(code, user="7"), "Not allowed.")
        self.assertEqual(self.press(code), "Dropped.")
        self.assertEqual(self.press(code), "This button was already used.")

    def test_requests_are_kept_for_months(self):
        self.say()
        self.clock.forward(200 * DAY)
        self.run_worker({"source": "aws.events"})
        self.assertEqual(self.store.all()[0].state, "awaiting_spec_approval")

    def test_stop_and_status_from_the_phone(self):
        self.say()
        self.job(kind="command", command="/status")
        self.assertIn("Awaiting spec approval: 1", self.bot.sent()[-1])
        self.job(kind="command", command="/stop")
        self.assertIn("Harness stopped", self.bot.sent()[-1])
        self.assertNotIn("Not everything", self.bot.sent()[-1])
        self.say(n=2)
        self.assertEqual([r.state for r in self.store.all()], ["killed"])

    def test_restart_needs_the_owners_computer(self):
        self.assertEqual(self.run_worker({"command": "stop"}), [])
        self.job(kind="command", command="/restart")
        self.assertTrue(self.store.stopped())
        self.assertIn("Running.", self.run_worker({"command": "restart"}))

    def test_telegram_down_means_later_not_lost(self):
        self.bot.fail = {"sendMessage"}
        self.say()
        self.bot.fail = set()
        self.clock.forward(400)
        self.run_worker({"source": "aws.events"})
        self.assertEqual(len(self.bot.sent()), 1)

    def test_a_refused_answer_still_shows_the_players_words(self):
        self.answer_with({**GOOD, "approved": True})
        self.say()
        self.assertIn('Player: "the hint button is small"', self.bot.sent()[-1])

    def test_without_the_model_the_words_still_arrive(self):
        self.triage.run = mock.Mock(side_effect=OSError)
        self.say()
        for _ in range(6):
            self.clock.forward(900)
            self.run_worker({"source": "aws.events"})
        self.assertEqual(self.triage.run.call_count, 5)
        text, = self.bot.sent()
        self.assertIn('Player: "the hint button is small"', text)

    def test_the_timer_starts_nothing_it_cannot_finish(self):
        self.triage.run = mock.Mock(side_effect=OSError)
        self.say()
        self.clock.forward(400)
        self.run_worker({"source": "aws.events"}, left=100_000)
        self.assertEqual(self.triage.run.call_count, 1)
        self.run_worker({"source": "aws.events"})
        self.assertEqual(self.triage.run.call_count, 2)

    def test_an_error_does_not_quote_the_player(self):
        with mock.patch.object(self.store, "create", side_effect=ValueError("hint button")), self.assertRaises(RuntimeError) as caught:
            self.say()
        self.assertEqual((str(caught.exception), self.log.getvalue()), ("ValueError", '{"error": "ValueError"}\n'))
        self.assertTrue(caught.exception.__suppress_context__)

    def test_what_does_not_exist_can_be_stopped_but_not_started(self):
        Later().all_off()
        with self.assertRaises(NotBuiltYet):
            Later().start("k", None)


class Pairing(unittest.TestCase):
    @staticmethod
    def update(n, text, who, kind="private"):
        return {"update_id": n, "message": {"text": text, "from": {"id": who}, "chat": {"id": who, "type": kind}}}

    def test_only_the_code_makes_an_owner(self):
        bot = FakeTelegram()
        bot.updates = [[self.update(1, "/start", 7), self.update(2, "12345678", 8, "group")], [], [self.update(3, "12345678", 42)]]
        self.assertEqual(cli.find_owner(bot, "12345678"), "42")
        self.assertEqual([f["offset"] for _, f in bot.calls], [0, 3, 3])

    def test_it_gives_up(self):
        self.assertIsNone(cli.find_owner(FakeTelegram(), "1", seconds=0))


class Limits(unittest.TestCase):
    """Numbers that must agree between the code and infra/stack.py."""
    def test_a_claim_outlives_the_function(self):
        with open("infra/stack.py", encoding="utf-8") as f:
            seconds = int(re.search(r"WORKER_SECONDS = (\d+)", f.read())[1])
        with mock.patch.object(worker, "setting", SETTINGS.__getitem__), mock.patch.object(worker, "table"), \
                mock.patch.object(worker, "model"), mock.patch.dict(os.environ, CAP_MICRO="1"):
            h, _ = worker.harness()
        self.assertGreater(h.cfg.lease_seconds, seconds)
        self.assertGreater(seconds, worker.ROOM)
        self.assertEqual(h.cfg.max_feedback_chars, door.MAX_CHARS)
