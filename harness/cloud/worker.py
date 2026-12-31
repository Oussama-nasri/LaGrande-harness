"""Does the work: one message from a queue at a time, or the timer's round."""
import json
import os
import time
from functools import cache

from ..adapters.aws.dynamo import DynamoStore
from ..adapters.aws.mantle import MantleTriage, connect
from ..adapters.later import Later
from ..adapters.telegram import Telegram, TelegramError, TelegramMessenger
from ..core.models import Feedback, Press
from ..orchestrator import Orchestrator, Settings
from .door import setting

#: One triage may take 150 seconds. The timer starts nothing it cannot finish.
ROOM = 170


class SystemClock:
    def now(self) -> float:
        return time.time()


@cache
def table():
    import boto3
    return DynamoStore(boto3.client("dynamodb"), os.environ["TABLE"])


@cache
def model():
    return MantleTriage(connect(None, os.environ["AWS_REGION"]), os.environ["MODEL"])


def harness() -> tuple[Orchestrator, Telegram]:
    owner, bot, later = setting("owner"), Telegram(setting("telegram-token")), Later()
    settings = Settings(owner, owner, monthly_cap_micro=int(os.environ["CAP_MICRO"]),
                        # Until phase 4 there is no builder, so requests are kept, not timed out.
                        can_build=False, approval_days=365,
                        # Longer than this function may run (infra/stack.py).
                        lease_seconds=360)
    return Orchestrator(settings, table(), model(), TelegramMessenger(bot, owner), later, later, later, later, SystemClock()), bot


def status(h: Orchestrator) -> str:
    counts = {}
    for req in h.store.all():
        counts[req.state] = counts.get(req.state, 0) + 1
    month = h._day(h.clock.now())[:7]
    lines = ["Stopped: nothing new is accepted." if h.store.stopped() else "Running."]
    lines += [f"{str(state).replace('_', ' ').capitalize()}: {n}" for state, n in sorted(counts.items())]
    lines.append(f"AI cost this month: ${h.store.spent(month) / 1e6:.4f} of ${h.cfg.monthly_cap_micro / 1e6:.2f}")
    return "\n".join(lines)


def work(job: dict, h: Orchestrator, bot: Telegram):
    match job["kind"]:
        case "feedback":
            return h.receive(Feedback(job["id"], job["player"], job["text"]))[0]
        case "press":
            answer = h.press(Press(job["code"], job["user"], job["chat"]))
            _say(bot, "answerCallbackQuery", callback_query_id=job["query"], text=answer)
            return answer
        case "command" if job["command"] == "/stop":
            h.kill()  # it sends its own message
        case "command" if job["command"] == "/status":
            _say(bot, "sendMessage", chat_id=h.cfg.owner_chat, text=status(h))


def _say(bot, method, **fields) -> None:
    """An answer on the screen. If it is lost, the work it speaks of is still done."""
    try:
        bot.call(method, **fields)
    except TelegramError as e:
        print(json.dumps({"error": str(e)}))


def handler(event, context):
    try:
        h, bot = harness()
        if "Records" in event:
            for record in event["Records"]:  # one, as infra/stack.py sets it
                work(json.loads(record["body"]), h, bot)
            return None
        if "command" in event:  # from the owner's own computer: see __main__.py
            match event["command"]:
                case "stop":
                    return h.kill()
                case "restart":
                    h.restart()
                case "tell":
                    bot.call("sendMessage", chat_id=h.cfg.owner_chat, text="The harness is connected. Send /status or /stop at any time.")
            return status(h)
        h.tick(lambda: context.get_remaining_time_in_millis() > ROOM * 1000)
    except Exception as e:
        # The type only: the text of an error could quote a player. Raised
        # again, clean, so that the queue delivers the message once more.
        print(json.dumps({"error": type(e).__name__}))
        raise RuntimeError(type(e).__name__) from None
