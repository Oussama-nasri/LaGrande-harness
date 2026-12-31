"""The owner's commands, run from their own computer with their own AWS login:

    python -m harness.cloud --profile NAME setup     before the first deployment
    python -m harness.cloud --profile NAME connect   after it
    python -m harness.cloud --profile NAME status | stop | restart

`restart` exists only here: the phone can stop the harness, not start it.
"""
import argparse
import getpass
import json
import secrets
import sys
import time

from ..adapters.telegram import Telegram

STACK, SETTINGS = "LaGrande-harness", "/lagrande-harness/"


def find_owner(bot: Telegram, code: str, seconds: float = 180) -> str | None:
    """The number of whoever sends the code to the bot in a private chat. The
    code is on this screen only, so a stranger who found the bot cannot become
    its owner."""
    end, after = time.monotonic() + seconds, 0
    while time.monotonic() < end:
        for update in bot.call("getUpdates", offset=after, timeout=10, allowed_updates=["message"]):
            after, message = update["update_id"] + 1, update.get("message", {})
            if message.get("text", "").strip() == code and message["chat"]["type"] == "private":
                return str(message["from"]["id"])
    return None


def setup(aws) -> int:
    print("Create a bot with @BotFather in Telegram first. Nothing you type here is shown or saved on this computer.")
    token = getpass.getpass("The bot's token: ").strip()
    bot = Telegram(token)
    name = bot.call("getMe")["username"]
    bot.call("deleteWebhook")  # Telegram gives messages to a webhook or to this program, not both
    code = f"{secrets.randbelow(10**8):08d}"
    print(f"Send this number to @{name} in Telegram: {code}")
    owner = find_owner(bot, code)
    if not owner:
        print("No message came. Nothing was saved.")
        return 1
    ssm = aws.client("ssm")
    for key, value, kind in (("telegram-token", token, "SecureString"), ("webhook-secret", secrets.token_urlsafe(48), "SecureString"),
                             ("owner", owner, "String")):
        ssm.put_parameter(Name=SETTINGS + key, Value=value, Type=kind, Overwrite=True)
    print("Saved in this AWS account. The harness will listen to that Telegram account only.")
    return 0


def outputs(aws) -> dict[str, str]:
    stack, = aws.client("cloudformation").describe_stacks(StackName=STACK)["Stacks"]
    return {o["OutputKey"]: o["OutputValue"] for o in stack["Outputs"]}


def ask_worker(aws, command: str):
    from botocore.config import Config
    # One try only: the worker may run for minutes, and "stop" need not run twice.
    client = aws.client("lambda", config=Config(read_timeout=310, retries={"total_max_attempts": 1}))
    reply = client.invoke(FunctionName=outputs(aws)["WorkerName"], Payload=json.dumps({"command": command}))
    if "FunctionError" in reply:
        raise SystemExit("The worker failed. Its log says which error.")
    return json.load(reply["Payload"])


def connect(aws) -> int:
    ssm = aws.client("ssm")

    def read(key):
        return ssm.get_parameter(Name=SETTINGS + key, WithDecryption=True)["Parameter"]["Value"]
    found = outputs(aws)
    Telegram(read("telegram-token")).call("setWebhook", url=found["TelegramUrl"], secret_token=read("webhook-secret"),
                                          allowed_updates=["message", "callback_query"], drop_pending_updates=True, max_connections=2)
    print(ask_worker(aws, "tell"))
    print(f"\nThe game sends feedback to: {found['FeedbackUrl']}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m harness.cloud", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--profile", required=True, help="the AWS profile of the harness's own account, not the game's")
    parser.add_argument("command", choices=("setup", "connect", "status", "stop", "restart"))
    args = parser.parse_args()
    import boto3
    aws = boto3.Session(profile_name=args.profile, region_name="us-east-2")
    if args.command == "setup":
        stacks = aws.client("cloudformation").get_paginator("list_stacks").paginate()
        if any(s["StackName"].startswith("LaGrande-") and s["StackName"] != STACK and s["StackStatus"] != "DELETE_COMPLETE"
               for page in stacks for s in page["StackSummaries"]):
            print("This AWS account holds the game. Use the harness's own account.")
            return 1
        return setup(aws)
    if args.command == "connect":
        return connect(aws)
    answer = ask_worker(aws, args.command)
    print("\n".join(answer) or "Stopped." if args.command == "stop" else answer)
    return 0


if __name__ == "__main__":
    sys.exit(main())
