"""Triage by Claude on Amazon Bedrock. Every call costs money.

Needs `pip install "lagrande-harness[aws]"` and AWS credentials that may call
one model and nothing else.
"""
import json

from ...triage import INSTRUCTIONS, SCHEMA, plain, user_turn

#: The US profile: Ohio does not serve this model itself, so AWS picks a region
#: in the US. The global profile is 10% cheaper, but sends feedback anywhere.
MODEL = "us.anthropic.claude-haiku-5-5"
#: Millionths of a dollar per token, which is dollars per million tokens.
#: From the AWS price list for us-east-2, published 22 December 2026, for
#: prompts up to 100,000 tokens. Longer ones cost five times as much, but
#: feedback is cut at 2,000 characters.
PRICE_IN, PRICE_OUT = 0.11, 0.55
#: Room for thinking and the longest spec.
MAX_TOKENS = 8000
#: The API turns the schema into extra input tokens. A generous guess.
HIDDEN_TOKENS = 3000


def connect(profile: str, region: str = "us-east-2"):
    """The profile is always named, so that the game's AWS account is never
    used because it happened to be the default."""
    from anthropic import AnthropicBedrock
    # No silent retries: each try may be billed, and the orchestrator counts
    # them. The first call with a new schema can take 90 seconds.
    return AnthropicBedrock(aws_profile=profile, aws_region=region, max_retries=0, timeout=150)


class BedrockTriage:
    def __init__(self, client, model: str = MODEL, effort: str = "medium"):
        self.client, self.model, self.effort = client, model, effort

    def max_cost_micro(self, text: str) -> int:
        """Never less than the real cost: a token is at least one byte. The
        titles of open requests are allowed for in the 20,000."""
        tokens = len(json.dumps(SCHEMA)) + len((INSTRUCTIONS + text).encode()) + HIDDEN_TOKENS + 20_000
        return round(tokens * PRICE_IN + MAX_TOKENS * PRICE_OUT) + 1

    def run(self, text: str, known: dict[str, str]) -> dict:
        reply = self.client.messages.create(
            model=self.model, max_tokens=MAX_TOKENS, system=INSTRUCTIONS,
            messages=[{"role": "user", "content": user_turn(text, known)}],
            output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": SCHEMA}},
        )
        answer = None  # refused, cut off or unreadable: check_triage turns it down
        if reply.stop_reason == "end_turn":
            try:
                answer = plain(json.loads("".join(b.text for b in reply.content if b.type == "text")))
            except ValueError:
                pass
        used = reply.usage
        cost = used.input_tokens * PRICE_IN + used.output_tokens * PRICE_OUT
        return {"answer": answer, "tokens_in": used.input_tokens, "tokens_out": used.output_tokens,
                "cost_micro": -int(-cost // 1), "stop": reply.stop_reason}
