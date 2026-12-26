"""Simulated services for the demo and the tests. No AI, network or cost.

Each keeps what it was asked to do, so a test can count it.
"""
import re

from ...core.models import BuildOrder, Message

START = 1_800_000_000.0  # simulated time: runs are repeatable


class SimClock:
    def __init__(self, now: float = START):
        self.time = now

    def now(self) -> float:
        return self.time

    def forward(self, seconds: float) -> None:
        self.time += seconds


def answer(title: str, problem: str, change: str, passes: list[str], fails: list[str], areas: list[str], **over) -> dict:
    spec = {"title": title, "problem": problem, "change": change, "pass_criteria": passes, "fail_criteria": fails, "areas": areas}
    return {"category": "feature", "language": "en", "duplicate_of": None, "risk": "low", "flaggable": True, "spec": spec, **over}


class ScriptedTriage:
    """Returns the answer written for the first pattern that matches."""

    def __init__(self, script: list[tuple[str, dict]], cost_micro: int = 0):
        self.script, self.cost_micro, self.calls = script, cost_micro, 0

    def max_cost_micro(self, text: str) -> int:
        return self.cost_micro

    def run(self, text: str, known: dict[str, str]) -> dict:
        self.calls += 1
        for pattern, reply in self.script:
            if re.search(pattern, text, re.I):
                twin = next((i for i, title in known.items() if reply["spec"] and title == reply["spec"]["title"]), None)
                return self._out({**reply, "duplicate_of": reply["duplicate_of"] or twin})
        return self._out({"category": "other", "language": "en", "duplicate_of": None, "risk": "low", "flaggable": True, "spec": None})

    def _out(self, reply: dict) -> dict:
        return {"answer": reply, "tokens_in": 0, "tokens_out": 0, "cost_micro": self.cost_micro}


class SimMessenger:
    def __init__(self):
        self.sent: list[tuple[str, Message]] = []

    def send(self, key: str, message: Message) -> None:
        self.sent.append((key, message))

    def button(self, label: str) -> str:
        """The code behind the newest button whose label starts like this."""
        for _, message in reversed(self.sent):
            for text, code in message.buttons:
                if text.startswith(label):
                    return code
        raise LookupError(label)


class SimBuilder:
    def __init__(self):
        self.runs: dict[str, BuildOrder] = {}
        self.starts: list[str] = []
        self.cancelled: set[str] = set()

    def start(self, key: str, order: BuildOrder) -> str:
        self.starts.append(key)
        self.runs[key] = order
        return f"run-{len(self.starts)}"

    def find(self, key: str) -> str | None:
        return f"run-{self.starts.index(key) + 1}" if key in self.runs else None

    def cancel(self, key: str) -> None:
        self.cancelled.add(key)


class SimFlags:
    """Stands for flags.json."""

    def __init__(self):
        self.file: dict[str, dict] = {}
        self.history: list[int] = []

    def set(self, flag: str, requester: str, percent: int) -> None:
        self.file[flag] = {"requester": requester, "percent": percent}
        self.history.append(percent)

    def off(self, flag: str) -> None:
        self.file.pop(flag, None)

    def all_off(self) -> None:
        self.file.clear()


class SimHealth:
    def __init__(self):
        self.ok = True

    def healthy(self, flag: str, since: float) -> bool:
        return self.ok


class SimPublisher:
    def __init__(self):
        self.notes: dict[str, dict] = {}
        self.replies: dict[str, tuple[str, str]] = {}

    def draft(self, spec: dict, language: str) -> dict:
        return {"notes": {x: f"[simulated {x} text] {spec['title']}" for x in ("en", "es", "pt", "fr", "de", "ar")},
                "reply": f"[simulated {language} text] Your idea is in the game: {spec['title']}"}

    def publish_notes(self, key: str, notes: dict) -> str:
        self.notes[key] = notes
        return "https://example.invalid/notes"

    def reply(self, key: str, player_id: str, text: str) -> None:
        self.replies[key] = (player_id, text)
