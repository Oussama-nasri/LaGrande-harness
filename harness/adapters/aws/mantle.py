"""Triage by open-weight models on Amazon Bedrock. Every call costs money.

They answer at Bedrock's newer address, "mantle", which speaks the chat format
most providers share. Claude has its own file: it needs Anthropic's SDK.
"""
import json
import re
import urllib.request

from ...triage import INSTRUCTIONS, SCHEMA, plain, user_turn
from .bedrock import HIDDEN_TOKENS

MAX_TOKENS = 4000
#: Name: (AWS's id, dollars per million tokens in, and out). From the AWS price
#: list for us-east-2, published 22 December 2026.
MODELS = {
    "gpt-oss-120b": ("openai.gpt-oss-120b", 0.15, 0.60),
    "ministral-3-14b": ("mistral.ministral-3-14b-instruct", 0.20, 0.20),
    "qwen3-235b": ("qwen.qwen3-235b-a22b-2507", 0.22, 0.88),
    "mistral-large-3": ("mistral.mistral-large-3-675b-instruct", 0.50, 1.50),
}


def connect(profile: str | None, region: str = "us-east-2"):
    """Returns a function that sends one signed request. The profile is always
    named, so that no other account is used because it happened to be the
    default. None is for code that runs on AWS, under its own role. It never
    retries: the harness counts the tries."""
    import boto3
    from botocore.auth import SigV4Auth
    from botocore.awsrequest import AWSRequest
    session, url = boto3.Session(profile_name=profile), f"https://bedrock-mantle.{region}.api.aws/v1/chat/completions"

    def send(body: dict) -> dict:
        data = json.dumps(body).encode()
        request = AWSRequest("POST", url, data=data, headers={"Content-Type": "application/json"})
        SigV4Auth(session.get_credentials().get_frozen_credentials(), "bedrock-mantle", region).add_auth(request)
        # The first call with a new schema can take 90 seconds.
        with urllib.request.urlopen(urllib.request.Request(url, data, dict(request.headers)), timeout=150) as reply:
            return json.load(reply)
    return send


def first_object(text: str):
    """The answer in the reply, or None. gpt-oss often writes a stray brace or
    quote before it, even when held to a schema."""
    try:
        return json.JSONDecoder().raw_decode(text, re.search(r'\{\s*"(category|language|duplicate_of|risk|flaggable|spec)"\s*:', text).start())[0]
    except (AttributeError, ValueError):
        return None  # check_triage turns it down


class MantleTriage:
    def __init__(self, send, name: str, effort: str = "medium"):
        self.send, self.effort = send, effort
        self.model, self.price_in, self.price_out = MODELS[name]

    def max_cost_micro(self, text: str) -> int:
        """Never less than the real cost: a token is at least one byte. The
        titles of open requests are allowed for in the 20,000."""
        tokens = len(json.dumps(SCHEMA)) + len((INSTRUCTIONS + text).encode()) + HIDDEN_TOKENS + 20_000
        return round(tokens * self.price_in + MAX_TOKENS * self.price_out) + 1

    def run(self, text: str, known: dict[str, str]) -> dict:
        request = {
            "model": self.model, "max_tokens": MAX_TOKENS, "temperature": 0,
            "messages": [{"role": "system", "content": INSTRUCTIONS}, {"role": "user", "content": user_turn(text, known)}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "triage", "strict": True, "schema": SCHEMA}},
        }
        if self.model.startswith("openai."):
            request["reasoning_effort"] = self.effort
        reply = self.send(request)
        choice, used, answer = reply["choices"][0], reply["usage"], None
        if choice["finish_reason"] == "stop":  # not refused, not cut off
            answer = plain(first_object(choice["message"]["content"] or ""))
        cost = used["prompt_tokens"] * self.price_in + used["completion_tokens"] * self.price_out
        return {"answer": answer, "tokens_in": used["prompt_tokens"], "tokens_out": used["completion_tokens"],
                "cost_micro": -int(-cost // 1), "stop": choice["finish_reason"]}
