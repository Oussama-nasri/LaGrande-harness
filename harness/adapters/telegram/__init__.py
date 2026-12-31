"""Messages to the owner's phone, through a Telegram bot.

Text goes out plain, never as Markdown or HTML, so nothing a player or a model
wrote can turn into formatting or a hidden link.
"""
import json
import urllib.error
import urllib.request

from ...core.models import Message

LONGEST = 4096  # Telegram's limit for one message


class TelegramError(Exception):
    """Says what failed. Never the address, which holds the bot's token."""


class Telegram:
    def __init__(self, token: str, open_url=urllib.request.urlopen):
        self._base, self._open = f"https://api.telegram.org/bot{token}/", open_url

    def call(self, method: str, **fields):
        request = urllib.request.Request(self._base + method, json.dumps(fields).encode(), {"Content-Type": "application/json"})
        try:
            with self._open(request, timeout=15) as reply:
                answer = json.load(reply)
        except urllib.error.HTTPError as e:
            e.close()
            raise TelegramError(f"{method}: status {e.code}") from None
        except (OSError, ValueError) as e:
            raise TelegramError(f"{method}: {type(e).__name__}") from None
        if not answer.get("ok"):
            raise TelegramError(f"{method}: not ok")
        return answer["result"]


def _size(text: str) -> int:
    """Counted the longest way, where an emoji is two."""
    return len(text.encode("utf-16-le")) // 2


def pages(text: str, longest: int = LONGEST) -> list[str]:
    """Cuts a long text into messages, at line ends where it can. Nothing is
    left out: the owner must see all of what they decide on."""
    out, page = [], ""
    for line in text.splitlines(keepends=True):
        while _size(page + line) > longest:
            if page:
                out.append(page)
                page = ""
                continue
            cut = longest // 2  # safe even if every character counts twice
            out.append(line[:cut])
            line = line[cut:]
        page += line
    return [p for p in (*out, page) if p.strip()]


class TelegramMessenger:
    def __init__(self, bot: Telegram, chat: str):
        self.bot, self.chat = bot, chat

    def send(self, key: str, message: Message) -> None:
        """Telegram has no way to ask "did you get this already?", so a crash
        at the wrong moment can show a message twice. Its buttons still work
        once."""
        rows = [[{"text": label, "callback_data": code}] for label, code in message.buttons]
        if message.link:
            rows.insert(0, [{"text": "Open", "url": message.link}])
        parts = pages(f"{message.title}\n\n{message.body}")
        for n, text in enumerate(parts, 1):
            last = {"reply_markup": {"inline_keyboard": rows}} if rows and n == len(parts) else {}
            self.bot.call("sendMessage", chat_id=self.chat, text=text, link_preview_options={"is_disabled": True}, **last)
