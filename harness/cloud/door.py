"""The public address. Checks what arrives and puts it in a queue.

This function may do two things on AWS: add to the queues, and read the two
settings it checks against. It cannot read the database, call a model or send a
message, so breaking in here gains little.
"""
import base64
import hmac
import json
import os
import re
import time
from functools import cache

from ..core.privacy import redact

UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
BIGGEST = 16_000  # bytes: 2,000 characters, even if each is an emoji
MAX_CHARS = 2000
COMMANDS = ("/stop", "/status")
SECRET_HEADER = "x-telegram-bot-api-secret-token"


def read_feedback(body: str) -> dict | None:
    """The three fields the game sends, or None. Anything else is refused."""
    try:
        sent = json.loads(body)
    except ValueError:
        return None
    if not isinstance(sent, dict) or set(sent) != {"id", "player", "text"} or not all(isinstance(v, str) for v in sent.values()):
        return None
    text = sent["text"].strip()
    if not text or len(text) > MAX_CHARS or _broken(text):
        return None
    if not UUID.fullmatch(sent["id"]) or not UUID.fullmatch(sent["player"]):
        return None
    # Contact details are gone before the message is stored anywhere.
    return {"kind": "feedback", "id": sent["id"], "player": sent["player"], "text": redact(text)}


def _broken(text: str) -> bool:
    """Half an emoji cannot be stored, and would fail later on."""
    try:
        text.encode()
    except UnicodeEncodeError:
        return True
    return False


def read_update(body: str, owner: str) -> dict | None:
    """A button or a command from the owner, in their private chat with the
    bot. None for everyone and everything else."""
    try:
        update = json.loads(body)
        if press := update.get("callback_query"):
            who, chat = press["from"]["id"], press["message"]["chat"]["id"]
            job = {"kind": "press", "code": press["data"], "user": str(who), "chat": str(chat), "query": press["id"]}
        else:
            message = update["message"]
            who, chat = message["from"]["id"], message["chat"]["id"]
            job = {"kind": "command", "command": message["text"].strip().lower()}
            if job["command"] not in COMMANDS:
                return None
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    # In a private chat with a bot, the chat has the person's own number.
    return job if str(who) == str(chat) == owner else None


@cache
def _aws(service: str):
    import boto3
    return boto3.client(service)


_settings: dict[str, tuple[float, str]] = {}


def setting(name: str) -> str:
    """From AWS's parameter store. Kept for five minutes, so that a changed
    secret takes over soon."""
    at, value = _settings.get(name, (0.0, ""))
    if not value or time.monotonic() - at > 300:
        value = _aws("ssm").get_parameter(Name=os.environ["SETTINGS"] + name, WithDecryption=True)["Parameter"]["Value"]
        _settings[name] = time.monotonic(), value
    return value


def put(queue: str, job: dict) -> None:
    _aws("sqs").send_message(QueueUrl=os.environ[queue], MessageBody=json.dumps(job))


def answer(status: int) -> dict:
    return {"statusCode": status, "headers": {"content-type": "application/json", "cache-control": "no-store"},
            "body": json.dumps({"ok": status < 300})}


def handler(event, context=None):
    try:
        return answer(_handle(event))
    except Exception as e:
        # The type only: the text of an error could quote a player.
        print(json.dumps({"error": type(e).__name__}))
        return answer(500)


def _handle(event) -> int:
    headers, body = event.get("headers") or {}, event.get("body") or ""
    if len(body) > BIGGEST:
        return 413
    if event.get("isBase64Encoded"):
        try:
            body = base64.b64decode(body).decode()
        except ValueError:
            return 400
    match event["routeKey"]:
        case "POST /feedback":
            # Keeps other websites out. A script can fake this header, which is
            # what the limits are for.
            if headers.get("origin") not in os.environ["ORIGINS"].split(","):
                return 403
            job = read_feedback(body)
            if not job:
                return 400
            put("FEEDBACK_QUEUE", job)
            return 202
        case "POST /telegram":
            if not hmac.compare_digest(headers.get(SECRET_HEADER, "").encode(), setting("webhook-secret").encode()):
                return 403
            if job := read_update(body, setting("owner")):
                put("OWNER_QUEUE", job)
            return 200  # anything else would make Telegram send it again
    return 404
